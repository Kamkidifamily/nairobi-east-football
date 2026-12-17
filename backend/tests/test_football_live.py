"""Run: from backend directory, python -m pytest -q tests/test_football_live.py"""
from datetime import datetime, timezone, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models
from app.database import Base
from app.football_live import (
    FootballFixtureLink, normalized, status_for, parse_fixture,
    sync_fixture, protect_manual_edit, eligible_pair,
)


@pytest.fixture
def db(tmp_path, monkeypatch):
    import app.football_live as football
    engine = create_engine('sqlite:///' + str(tmp_path / 'test.db'))
    Base.metadata.create_all(engine)
    monkeypatch.setattr(football, 'engine', engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def setup_competition(db):
    competition = models.Competition(name='Test League', season='2026/27')
    a, b = models.Club(name='Nairobi East FC'), models.Club(name='Rivals United')
    db.add_all([competition, a, b]); db.flush()
    db.add_all([models.CompetitionEntry(competition_id=competition.id, club_id=a.id), models.CompetitionEntry(competition_id=competition.id, club_id=b.id)])
    db.commit()
    return competition.id, a.id, b.id


def fixture(fid=101, home='Nairobi East FC', away='Rivals United', score=(0, 0), code='NS'):
    kickoff = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0)
    return {'fixture': {'id': fid, 'date': kickoff.isoformat(), 'status': {'short': code}, 'venue': {'name': 'Local ground'}}, 'league': {'id': 1234, 'season': 2026, 'round': 'Round 1'}, 'teams': {'home': {'id': 17, 'name': home}, 'away': {'id': 19, 'name': away}}, 'goals': {'home': score[0], 'away': score[1]}}


def test_finished_status_counts_in_standings(monkeypatch):
    monkeypatch.delenv('API_FOOTBALL_FINISHED_STATUS', raising=False)
    assert status_for('FT') == status_for('AET') == status_for('PEN') == 'Played'
    monkeypatch.setenv('API_FOOTBALL_FINISHED_STATUS', 'Played')
    assert status_for('FT') == 'Played'


def test_normalize_status_and_invalid_payload():
    assert normalized('Nairobi East F.C.') == 'nairobieastfc'
    assert status_for('NS') == 'Scheduled'
    assert status_for('1H') == 'Live'
    assert parse_fixture(fixture(score=(-1, 0))) is None
    assert parse_fixture(fixture(score=(None, 0))) is None
    assert parse_fixture(fixture(score=(None, None), code='FT')) is None
    assert parse_fixture(fixture(code='INVALID')) is None


def test_create_idempotent_score_and_manual_lock(db):
    competition_id, a, b = setup_competition(db)
    item = fixture(score=(None, None))
    assert sync_fixture(db, item, competition_id)[0] == 'created'
    db.commit()
    assert sync_fixture(db, item, competition_id)[0] == 'unchanged'
    db.commit()
    item['fixture']['status']['short'] = '1H'
    item['goals'] = {'home': 2, 'away': 1}
    assert sync_fixture(db, item, competition_id)[0] == 'updated'
    db.commit()
    link = db.query(FootballFixtureLink).one()
    match = db.get(models.Match, link.match_id)
    assert (match.home_score, match.away_score, match.status) == (2, 1, 'Live')
    protect_manual_edit(db, match.id)
    match.home_score = 7
    db.commit()
    item['goals']['home'] = 3
    assert sync_fixture(db, item, competition_id)[0] == 'protected'
    assert db.get(models.Match, match.id).home_score == 7
    assert db.query(models.Match).count() == 1


def test_manual_fixture_not_overwritten_or_duplicated(db):
    competition_id, a, b = setup_competition(db)
    item = fixture()
    kickoff = datetime.fromisoformat(item['fixture']['date']).replace(tzinfo=None)
    manual = models.Match(competition_id=competition_id, home_club_id=a, away_club_id=b, kickoff=kickoff, home_score=4, away_score=0, status='Completed')
    db.add(manual); db.commit()
    assert sync_fixture(db, item, competition_id)[0] == 'conflict'
    db.commit()
    assert db.get(models.Match, manual.id).home_score == 4
    assert db.query(models.Match).count() == 1


def test_unmapped_team_and_unregistered_pair(db):
    competition_id, a, b = setup_competition(db)
    assert sync_fixture(db, fixture(home='Unknown FC'), competition_id)[0] == 'unmapped'
    assert db.query(models.Match).count() == 0
    group = models.CompetitionGroup(competition_id=competition_id, name='Group A')
    db.add(group); db.flush()
    assert not eligible_pair(db, competition_id, a, b)


def test_provider_does_not_downgrade_final_score(db):
    competition_id, _, _ = setup_competition(db)
    item = fixture(code='FT', score=(2, 1))
    assert sync_fixture(db, item, competition_id)[0] == 'created'
    db.commit()
    item['fixture']['status']['short'] = 'NS'
    item['goals'] = {'home': None, 'away': None}
    assert sync_fixture(db, item, competition_id)[0] == 'protected'
    link = db.query(FootballFixtureLink).one()
    match = db.get(models.Match, link.match_id)
    assert (match.home_score, match.away_score) == (2, 1)


def test_manual_deletion_tombstone(db):
    competition_id, a, b = setup_competition(db)
    item = fixture()
    assert sync_fixture(db, item, competition_id)[0] == 'created'; db.commit()
    link = db.query(FootballFixtureLink).one()
    match = db.get(models.Match, link.match_id)
    protect_manual_edit(db, match.id, deleting=True)
    db.delete(match); db.commit()
    assert link.manual_lock and link.match_id is None
    assert sync_fixture(db, item, competition_id)[0] == 'protected'
    assert db.query(models.Match).count() == 0
