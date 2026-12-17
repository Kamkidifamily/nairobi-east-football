"""Read-only discovery and 13-competition catalog regression tests."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models
from app.database import Base
from app.football_sources import (candidate_matches, discover, expected_competitions,
                                  validated_catalog, roster_status, PILOT_ID)
from app.football_live import FootballCompetitionLink


@pytest.fixture
def db(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'source.sqlite'))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for index, (category, level, zone) in enumerate(expected_competitions(), 1):
            session.add(models.Competition(id=index,
                name=f'{category} {level}', category=category, level=level, zone=zone,
                season='2026/27', status='Setup'))
        session.add(models.Club(name='New Njiru FC'))
        session.commit()
        yield session
    engine.dispose()


def test_status_covers_all_13_without_writes(db, monkeypatch):
    import asyncio
    monkeypatch.delenv('API_FOOTBALL_KEY', raising=False)
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', raising=False)
    monkeypatch.delenv('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', raising=False)
    db.add(FootballCompetitionLink(competition_id=1, provider_league_id=178, provider_season=2026))
    club = db.query(models.Club).one()
    db.add(models.CompetitionEntry(competition_id=1, club_id=club.id))
    db.commit()
    before = db.query(models.CompetitionEntry).count()
    report = asyncio.run(roster_status(db))
    assert len(report['competitions']) == 13
    linked = next(x for x in report['competitions'] if x['competition_id'] == 1)
    assert linked['provider']['league_id'] == 178
    assert linked['enrollment']['enrolled_clubs'] == 1
    assert linked['preview'] is None and linked['preview_status'] == 'key_not_configured'
    assert linked['evidence_gate'] == 'not_configured'
    assert next(x for x in report['competitions'] if x['competition_id'] == 2)['read_only']
    assert db.query(models.CompetitionEntry).count() == before
    assert not db.new and not db.dirty


def test_status_provider_preview_never_authorizes_enrollment(db, monkeypatch):
    import asyncio
    import app.football_roster as roster
    monkeypatch.setenv('API_FOOTBALL_KEY', 'fake-key')
    db.add(FootballCompetitionLink(competition_id=1, provider_league_id=178, provider_season=2026))
    db.commit()
    async def fake_provider(client, league_id, season):
        return [{'id': 98, 'name': 'New Njiru FC'}, {'id': 99, 'name': 'Unknown Club'}]
    monkeypatch.setattr(roster, 'provider_rows', fake_provider)
    report = asyncio.run(roster_status(db, client=object()))
    item = next(x for x in report['competitions'] if x['competition_id'] == 1)
    assert item['preview_status'] == 'ok'
    assert item['preview']['summary'] == {'add': 1, 'skip': 0, 'review': 1}
    assert item['evidence_gate'] == 'missing_invalid_or_mismatched'
    assert not report['ai_authorizes_enrollment']
    assert db.query(models.CompetitionEntry).count() == 0
    assert not db.new and not db.dirty


def test_status_endpoint_requires_admin(db, monkeypatch):
    from fastapi import FastAPI, HTTPException
    from fastapi.testclient import TestClient
    import app.football_sources as source_module
    monkeypatch.delenv('API_FOOTBALL_KEY', raising=False)
    monkeypatch.setattr(source_module, 'SessionLocal', lambda: db)
    app = FastAPI()
    def admin():
        raise HTTPException(401, 'Admin only')
    source_module.install(app, admin)
    with TestClient(app) as client:
        denied = client.get('/api/football/sources/status')
        assert denied.status_code == 401


def test_complete_catalog_is_read_only_and_structurally_correct(db):
    before = db.query(models.Competition).count()
    rows = validated_catalog(db)
    assert len(rows) == 13
    assert all(not row['registration_roster_verified'] for row in rows)
    assert db.query(models.Competition).count() == before
    assert not db.dirty and not db.new


def test_catalog_rejects_unknown_or_missing_zone(db):
    db.query(models.Competition).filter_by(id=3).one().zone = 'Unapproved'
    with pytest.raises(HTTPException) as exc:
        validated_catalog(db)
    assert exc.value.status_code == 409


def test_pilot_discovery_requires_verified_id_and_is_read_only(db):
    # Base ID 2 must really represent Regional Zone B.
    data = discover(db, PILOT_ID)
    assert data['published_count'] == 8 and data['standings_total'] == 20
    assert not data['registration_roster_verified'] and not data['auto_enrollment_authorized']
    assert data['teams'][0]['exact_club_id'] is not None
    assert data['teams'][0]['review_required']
    assert not db.new and not db.dirty
    with pytest.raises(HTTPException):
        discover(db, 1)


def test_pilot_refuses_wrong_identity(db):
    db.query(models.Competition).filter_by(id=2).one().zone = 'Zone A'
    with pytest.raises(HTTPException):
        discover(db, PILOT_ID)


def test_ambiguous_matching_cannot_auto_enroll(db):
    a, b = models.Club(id=21, name='Test FC'), models.Club(id=22, name='Test-F.C.')
    match = candidate_matches('test fc', [a, b])
    assert match['exact_club_id'] is None
    assert match['ambiguous_exact'] and match['review_required']
