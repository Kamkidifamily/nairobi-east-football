"""Read-only discovery and 13-competition catalog regression tests."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import models
from app.database import Base
from app.football_sources import (candidate_matches, discover, expected_competitions,
                                  validated_catalog, PILOT_ID)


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
