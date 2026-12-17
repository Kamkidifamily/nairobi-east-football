"""Evidence gate tests: standalone local synthetic evidence, NO live roster/API writes."""
import asyncio
import hashlib
import json
from datetime import date

import pytest
from fastapi import HTTPException

from app.football_roster import verified_evidence, apply_plan, auto_enroll


ROWS = [{'id': 11, 'name': 'Test City FC'}, {'id': 12, 'name': 'Rivals United'}]


def _evidence():
    return {
        'source_url': 'https://fkfnairobieast.co.ke/registrations/2026-27/test-city',
        'evidence_type': 'official_registration_roster', 'season': '2026/27',
        'competition_id': 3, 'provider_league_id': 178, 'provider_season': 2026,
        'season_verified': True, 'registration_roster_verified': True,
        'complete_roster_verified': True, 'verified_by': 'Independent Reviewer',
        'verified_on': date.today().isoformat(),
        'registered_teams': ['Test City FC', 'Rivals United'],
    }


def _pin(tmp_path, monkeypatch, data):
    p = tmp_path / 'evidence.json'
    raw = json.dumps(data).encode()
    p.write_bytes(raw)
    monkeypatch.setenv('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', str(p))
    monkeypatch.setenv('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', hashlib.sha256(raw).hexdigest())
    return p


def test_no_evidence_denied(monkeypatch):
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', raising=False)
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', raising=False)
    with pytest.raises(HTTPException) as err:
        verified_evidence(ROWS, 3, 178, 2026)
    assert err.value.status_code == 403


def test_valid_scoped_pinned_evidence(tmp_path, monkeypatch):
    _pin(tmp_path, monkeypatch, _evidence())
    assert verified_evidence(ROWS, 3, 178, 2026)['verified_by'] == 'Independent Reviewer'


@pytest.mark.parametrize('change', [
    {'evidence_type': 'standings'}, {'season_verified': False},
    {'registration_roster_verified': False}, {'complete_roster_verified': False},
    {'competition_id': 2}, {'provider_season': 2025},
    {'source_url': 'https://unrelated.example/registrations/2026-27'},
    {'source_url': 'https://fkfnairobieast.co.ke/leagues/men-regional?zone=B'},
    {'registered_teams': ['Test City FC']},
    {'registered_teams': ['Test City FC', 'test-city-fc']},
])
def test_bad_or_partial_evidence_denied(tmp_path, monkeypatch, change):
    data = _evidence(); data.update(change)
    _pin(tmp_path, monkeypatch, data)
    with pytest.raises(HTTPException) as err:
        verified_evidence(ROWS, 3, 178, 2026)
    assert err.value.status_code == 403


def test_pinned_digest_blocks_modification(tmp_path, monkeypatch):
    p = _pin(tmp_path, monkeypatch, _evidence())
    p.write_text(p.read_text() + ' ')
    with pytest.raises(HTTPException):
        verified_evidence(ROWS, 3, 178, 2026)


def test_zone_b_apply_blocked_before_touching_db():
    with pytest.raises(HTTPException) as err:
        apply_plan(None, 2, [], True)
    assert err.value.status_code == 403


def test_zone_b_auto_enrollment_is_inert(monkeypatch):
    monkeypatch.setenv('API_FOOTBALL_AUTO_ENROLL', 'true')
    monkeypatch.setenv('API_FOOTBALL_ROSTER_WRITE_ENABLED', 'true')
    assert asyncio.run(auto_enroll(None, 2, 178, 2026)) is None
