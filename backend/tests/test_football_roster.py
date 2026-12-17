"""Run in actual repo: cd backend; python -m pytest -q tests/test_football_roster.py"""
import asyncio
import copy
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models
from app.database import Base
from app.football_live import FootballCompetitionLink, FootballTeamLink
from app.football_roster import (VerifiedRosterGroup, apply_plan, commit_plan,
                                 make_plan, official_rows, preview, provider_rows)


@pytest.fixture
def db(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'enrollment.sqlite'))
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def setup(db, *, group=False):
    league = models.Competition(name='Senior League', season='2026/27')
    clubs = [models.Club(name=n) for n in ['City FC', 'Rivals United', 'Other Club']]
    db.add_all([league] + clubs)
    db.flush()
    db.add(FootballCompetitionLink(competition_id=league.id, provider_league_id=178, provider_season=2026))
    group_id = None
    if group:
        g = models.CompetitionGroup(competition_id=league.id, name='Group A')
        db.add(g)
        db.flush()
        group_id = g.id
    db.commit()
    return league.id, [c.id for c in clubs], group_id


ROSTER = [{'id': 10, 'name': 'City F.C.'}, {'id': 20, 'name': 'Rivals United'}, {'id': 30, 'name': 'Unlisted'}]


def test_preview_is_read_only_and_flags_unknown(db):
    league_id, ids, _ = setup(db)
    db.add(models.CompetitionEntry(competition_id=league_id, club_id=ids[1]))
    db.commit()
    result = preview(db, league_id, ROSTER)
    assert [x['action'] for x in result['teams']] == ['add', 'skip', 'review']
    assert [x['reason'] for x in result['teams']] == ['unique_exact_name', 'already_enrolled', 'club_not_found']
    assert result['summary'] == {'add': 1, 'skip': 1, 'review': 1}
    assert result['preview_hash'] == preview(db, league_id, ROSTER)['preview_hash']
    assert db.query(models.CompetitionEntry).count() == 1
    assert db.query(FootballTeamLink).count() == 0


def test_commit_enrolls_and_links_without_duplicates(db):
    league_id, ids, _ = setup(db)
    expected = preview(db, league_id, ROSTER)['preview_hash']
    commit_plan(db, league_id, ROSTER, True, expected)
    assert db.query(models.CompetitionEntry).filter_by(competition_id=league_id).count() == 2
    assert db.query(FootballTeamLink).filter_by(competition_id=league_id).count() == 2
    assert {x.club_id for x in db.query(FootballTeamLink)} == set(ids[:2])
    commit_plan(db, league_id, ROSTER, True)  # second run is idempotent
    assert db.query(models.CompetitionEntry).count() == 2
    assert db.query(FootballTeamLink).count() == 2


def test_hash_mismatch_writes_nothing(db):
    league_id, _, _ = setup(db)
    with pytest.raises(HTTPException) as err:
        commit_plan(db, league_id, ROSTER, True, '0' * 64)
    assert err.value.status_code == 409
    assert db.query(models.CompetitionEntry).count() == 0
    assert db.query(FootballTeamLink).count() == 0


def test_ambiguous_and_conflicting_provider_link(db):
    league_id, ids, _ = setup(db)
    db.add(models.Club(name='City-FC'))
    db.add(FootballTeamLink(competition_id=league_id, provider_team_id=20, club_id=ids[0]))
    db.commit()
    result = make_plan(db, league_id, ROSTER)
    assert result[0]['reason'] == 'ambiguous_club_name'
    assert result[1]['reason'] == 'conflicting_provider_link'
    assert result[0]['action'] == result[1]['action'] == 'review'


def test_group_requires_verified_mapping_and_keeps_existing_assignment(db):
    league_id, ids, group_id = setup(db, group=True)
    result = make_plan(db, league_id, ROSTER)
    assert [x['reason'] for x in result[:2]] == ['verified_group_required'] * 2
    db.add(VerifiedRosterGroup(competition_id=league_id, club_id=ids[0], group_id=group_id, source='Verified official group sheet'))
    db.commit()
    assert make_plan(db, league_id, ROSTER)[0]['action'] == 'add'
    commit_plan(db, league_id, ROSTER, True)
    entry = db.query(models.CompetitionEntry).filter_by(competition_id=league_id, club_id=ids[0]).one()
    assert entry.group_id == group_id
    assert db.query(models.CompetitionEntry).count() == 1


def test_existing_group_and_season_enrollment_preserved(db):
    league_id, ids, group_id = setup(db, group=True)
    db.add(models.CompetitionEntry(competition_id=league_id, club_id=ids[0], group_id=group_id))
    other_league = models.Competition(name='Zone B', season='2026/27')
    db.add(other_league)
    db.flush()
    db.add(models.CompetitionEntry(competition_id=other_league.id, club_id=ids[1]))
    db.commit()
    actions = make_plan(db, league_id, ROSTER)
    assert actions[0]['action'] == 'skip'
    assert actions[1]['reason'] == 'assigned_to_another_competition_in_season'
    commit_plan(db, league_id, ROSTER, True)
    assert db.query(models.CompetitionEntry).filter_by(competition_id=league_id).count() == 1
    assert db.query(models.CompetitionEntry).filter_by(competition_id=league_id, club_id=ids[0]).one().group_id == group_id


def test_official_bulk_roster_and_duplicate_rows(db):
    league_id, ids, _ = setup(db)
    rows = official_rows('team_name\nCity FC\nRivals United\n')
    expected = preview(db, league_id, rows, provider=False)['preview_hash']
    commit_plan(db, league_id, rows, False, expected)
    assert db.query(models.CompetitionEntry).count() == 2
    assert db.query(FootballTeamLink).count() == 0
    duplicate = [{'id': 10, 'name': 'City FC'}, {'id': 11, 'name': 'City F.C.'}]
    assert all(x['reason'] == 'duplicate_roster_team' for x in make_plan(db, league_id, duplicate))
    with pytest.raises(HTTPException):
        official_rows('team_name,group\nCity FC,Zone 1\n')


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def raise_for_status(self):
        pass
    def json(self):
        return self.payload


def test_provider_pages_and_api_errors(monkeypatch):
    monkeypatch.setenv('API_FOOTBALL_KEY', 'isolated-test-key')
    client = AsyncMock()
    client.get.side_effect = [FakeResponse({'response': [{'team': {'id': 10, 'name': 'City FC'}}],
                                            'paging': {'total': 2}}),
                              FakeResponse({'response': [{'team': {'id': 20, 'name': 'Rivals United'}}],
                                            'paging': {'total': 2}})]
    assert len(asyncio.run(provider_rows(client, 178, 2026))) == 2
    assert client.get.call_count == 2
    client.get.side_effect = [FakeResponse({'errors': {'token': 'bad key'}, 'response': []})]
    with pytest.raises(HTTPException) as err:
        asyncio.run(provider_rows(client, 178, 2026))
    assert err.value.status_code == 502
    client.get.side_effect = [FakeResponse({'response': [], 'paging': {'total': 1}})]
    with pytest.raises(HTTPException) as err:
        asyncio.run(provider_rows(client, 178, 2026))
    assert err.value.status_code == 409
