"""Evidence gate tests: standalone local synthetic evidence, NO live roster/API writes."""
import asyncio
import hashlib
import json
from datetime import date

import pytest
from fastapi import HTTPException

from app.football_roster import (verified_evidence, apply_plan, auto_enroll,
                                 readonly_competition_ids, roster_readonly)
from scripts.build_nef_evidence import build_evidence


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


def test_readonly_policy_defaults_and_operator_override(monkeypatch):
    monkeypatch.delenv('NEF_ROSTER_READONLY_COMPETITION_IDS', raising=False)
    assert readonly_competition_ids() == {2}
    assert roster_readonly(2) and not roster_readonly(3)
    monkeypatch.setenv('NEF_ROSTER_READONLY_COMPETITION_IDS', '3, 7')
    assert readonly_competition_ids() == {3, 7}
    assert not roster_readonly(2)
    with pytest.raises(HTTPException) as err:
        apply_plan(None, 3, [], True)
    assert err.value.status_code == 403
    monkeypatch.setenv('NEF_ROSTER_READONLY_COMPETITION_IDS', '')
    assert readonly_competition_ids() == set()
    monkeypatch.setenv('NEF_ROSTER_READONLY_COMPETITION_IDS', '2,bad')
    with pytest.raises(HTTPException) as err:
        readonly_competition_ids()
    assert err.value.status_code == 503


def test_evidence_builder_validates_with_existing_gate(tmp_path, monkeypatch):
    csv_path = tmp_path / 'official.csv'
    csv_path.write_text('team_name\nTest City FC\nRivals United\n', encoding='utf-8')
    output = tmp_path / 'pin.json'
    digest = build_evidence(csv_path, output,
        'https://fkfnairobieast.co.ke/registrations/2026-27/test-city',
        'Independent Reviewer', date.today().isoformat(), 3, 178, 2026, True)
    assert hashlib.sha256(output.read_bytes()).hexdigest() == digest
    _pin(tmp_path, monkeypatch, json.loads(output.read_text()))
    assert verified_evidence(ROWS, 3, 178, 2026)['evidence_sha256']
    with pytest.raises(HTTPException):
        verified_evidence([{'id': 1, 'name': 'Other Club'}], 3, 178, 2026)
    with pytest.raises(ValueError):
        build_evidence(csv_path, tmp_path / 'wrong.json',
            'https://fkfnairobieast.co.ke/leagues/men-regional',
            'Independent Reviewer', date.today().isoformat(), 3, 178, 2026, True)
    with pytest.raises(ValueError):
        build_evidence(csv_path, tmp_path / 'no-attest.json',
            'https://fkfnairobieast.co.ke/registrations/2026-27/test-city',
            'Independent Reviewer', date.today().isoformat(), 3, 178, 2026, False)


def test_zone_b_apply_blocked_before_touching_db():
    with pytest.raises(HTTPException) as err:
        apply_plan(None, 2, [], True)
    assert err.value.status_code == 403


def test_unlocked_auto_enrollment_still_requires_pinned_evidence(monkeypatch):
    import app.football_roster as roster
    monkeypatch.setenv('NEF_ROSTER_READONLY_COMPETITION_IDS', '')
    monkeypatch.setenv('API_FOOTBALL_AUTO_ENROLL', 'true')
    monkeypatch.setenv('API_FOOTBALL_ROSTER_WRITE_ENABLED', 'true')
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', raising=False)
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', raising=False)
    async def fake_rows(client, league_id, season):
        return ROWS
    monkeypatch.setattr(roster, 'provider_rows', fake_rows)
    with pytest.raises(HTTPException) as err:
        asyncio.run(auto_enroll(None, 2, 178, 2026))
    assert err.value.status_code == 403


def test_zone_b_auto_enrollment_is_inert(monkeypatch):
    monkeypatch.setenv('API_FOOTBALL_AUTO_ENROLL', 'true')
    monkeypatch.setenv('API_FOOTBALL_ROSTER_WRITE_ENABLED', 'true')
    assert asyncio.run(auto_enroll(None, 2, 178, 2026)) is None
