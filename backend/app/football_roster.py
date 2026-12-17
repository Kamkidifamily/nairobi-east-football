"""Safe season-roster enrollment for the existing Nairobi East database.

Only pre-existing, uniquely named clubs can be enrolled.  No zones or groups are
inferred; administrator-verified club/group assignments are stored separately.
"""
import csv
import hashlib
import io
import json
import os
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
from collections import Counter

import httpx
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from . import models
from .database import Base, SessionLocal


class VerifiedRosterGroup(Base):
    __tablename__ = 'football_verified_roster_groups'
    __table_args__ = (UniqueConstraint('competition_id', 'club_id', name='uq_football_verified_group_club'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey('competitions.id', ondelete='CASCADE'))
    club_id: Mapped[int] = mapped_column(ForeignKey('clubs.id', ondelete='CASCADE'))
    group_id: Mapped[int] = mapped_column(ForeignKey('competition_groups.id', ondelete='CASCADE'))
    source: Mapped[str] = mapped_column(String(300), nullable=False)


class GroupChoice(BaseModel):
    club_id: int = Field(gt=0)
    group_id: int = Field(gt=0)


class VerifiedGroups(BaseModel):
    competition_id: int = Field(gt=0)
    source: str = Field(min_length=6, max_length=300)
    assignments: list[GroupChoice] = Field(min_length=1, max_length=500)


class ApplyRoster(BaseModel):
    competition_id: int = Field(gt=0)
    preview_hash: str = Field(pattern=r'^[a-f0-9]{64}$')


class OfficialRoster(BaseModel):
    competition_id: int = Field(gt=0)
    source: str = Field(min_length=6, max_length=300)
    csv_text: str = Field(min_length=10, max_length=200000)
    official_roster_confirmed: bool
    preview_hash: str | None = None


def readonly_competition_ids():
    """Explicit operator policy; default retains the Zone B pilot lock.

    The empty value deliberately disables the ID lock, not the write/evidence gates.
    Invalid policy fails closed instead of silently permitting enrollment.
    """
    raw = os.getenv('NEF_ROSTER_READONLY_COMPETITION_IDS', '2').strip()
    if not raw:
        return set()
    values = [token.strip() for token in raw.split(',')]
    if any(not token.isdecimal() or int(token) <= 0 for token in values):
        raise HTTPException(503, 'Invalid NEF_ROSTER_READONLY_COMPETITION_IDS setting')
    return {int(token) for token in values}


def roster_readonly(competition_id):
    return competition_id in readonly_competition_ids()


def writes_enabled():
    return os.getenv('API_FOOTBALL_ROSTER_WRITE_ENABLED', 'false').lower() == 'true'


def normal(name):
    from .football_live import normalized
    return normalized(name)


def _competition(db, competition_id):
    competition = db.get(models.Competition, competition_id)
    if not competition:
        raise HTTPException(404, 'Competition not found')
    return competition


def _mapping(db, competition_id):
    from .football_live import FootballCompetitionLink
    link = db.query(FootballCompetitionLink).filter_by(competition_id=competition_id).first()
    if not link:
        raise HTTPException(400, 'Competition has no verified provider league/season link')
    return link


def official_rows(csv_text):
    """Accept only a named official CSV roster; never infer competition/group."""
    try:
        reader = csv.DictReader(io.StringIO(csv_text, newline=''))
        if reader.fieldnames != ['team_name']:
            raise ValueError('Expected one CSV column: team_name')
        rows = []
        for entry in reader:
            if None in entry or not isinstance(entry.get('team_name'), str):
                raise ValueError('Invalid CSV row')
            rows.append({'id': None, 'name': entry['team_name'].strip()})
            if len(rows) > 500:
                raise ValueError('Roster exceeds 500 teams')
        if not rows:
            raise ValueError('Empty roster')
        return rows
    except (csv.Error, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


async def provider_rows(client, league_id, season):
    """GET /teams?league=&season=; fail closed on errors, partial pages, empty rosters."""
    key = os.getenv('API_FOOTBALL_KEY', '')
    if not key:
        raise HTTPException(503, 'Provider key is not configured')
    result = []
    for page in range(1, 21):
        response = await client.get('/teams', params={'league': league_id, 'season': season, 'page': page},
                                    headers={'x-apisports-key': key})
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get('errors') or not isinstance(data.get('response'), list):
            raise HTTPException(502, 'Invalid provider roster response')
        for item in data['response']:
            if not isinstance(item, dict) or not isinstance(item.get('team'), dict):
                raise HTTPException(502, 'Malformed provider roster row')
            result.append({'id': item['team'].get('id'), 'name': item['team'].get('name')})
        if len(result) > 500:
            raise HTTPException(502, 'Provider roster exceeds safety limit')
        paging = data.get('paging') or {}
        try:
            total = int(paging.get('total') or 1)
        except (TypeError, ValueError):
            raise HTTPException(502, 'Invalid provider paging')
        if total < 1 or total > 20:
            raise HTTPException(502, 'Provider roster pagination exceeds limit')
        if page >= total:
            if not result:
                raise HTTPException(409, 'Provider roster is empty; use an official bulk roster instead')
            return result
    raise HTTPException(502, 'Provider roster truncated')


def make_plan(db, competition_id, rows, provider=True):
    """Read-only deterministic classification; does not flush or mutate the session."""
    from .football_live import FootballTeamLink
    with db.no_autoflush:
        competition = _competition(db, competition_id)
        clubs = db.query(models.Club).all()
        enrolled = {e.club_id: e for e in db.query(models.CompetitionEntry).filter_by(competition_id=competition_id).all()}
        other_entries = db.query(models.CompetitionEntry, models.Competition).join(
            models.Competition, models.Competition.id == models.CompetitionEntry.competition_id
        ).filter(models.CompetitionEntry.competition_id != competition_id).all()
        cross_competition = {e.club_id for e, c in other_entries if c.season == competition.season}
        groups = db.query(models.CompetitionGroup).filter_by(competition_id=competition_id).all()
        verified = {x.club_id: x.group_id for x in db.query(VerifiedRosterGroup).filter_by(competition_id=competition_id).all()}
        allowed_groups = {g.id for g in groups}
        links = db.query(FootballTeamLink).filter_by(competition_id=competition_id).all()
        by_provider = {x.provider_team_id: x.club_id for x in links}
        by_club = {x.club_id: x.provider_team_id for x in links}
        index = {}
        for club in clubs:
            index.setdefault(normal(club.name), []).append(club)
        name_counts = Counter(normal(str(row.get('name') or '')) for row in rows)
        id_counts = Counter(row.get('id') for row in rows) if provider else Counter()
        result = []
        for row in rows:
            name = str(row.get('name') or '').strip()
            team_id = row.get('id')
            record = {'provider_team_id': team_id if provider else None, 'name': name,
                      'action': 'review', 'reason': None, 'club_id': None, 'group_id': None}
            hits = index.get(normal(name), [])
            reason = None
            if not name or not normal(name) or len(name) > 250 or (provider and (type(team_id) is not int or team_id <= 0)):
                reason = 'invalid_roster_row'
            elif name_counts[normal(name)] > 1 or (provider and id_counts[team_id] > 1):
                reason = 'duplicate_roster_team'
            elif not hits:
                reason = 'club_not_found'
            elif len(hits) != 1:
                reason = 'ambiguous_club_name'
            else:
                club = hits[0]
                record['club_id'] = club.id
                group_id = verified.get(club.id)
                record['group_id'] = group_id if group_id in allowed_groups else None
                if provider and ((team_id in by_provider and by_provider[team_id] != club.id) or
                                 (club.id in by_club and by_club[club.id] != team_id)):
                    reason = 'conflicting_provider_link'
                elif club.id in enrolled:
                    old = enrolled[club.id]
                    if allowed_groups and old.group_id not in allowed_groups:
                        reason = 'existing_group_needs_review'
                    elif provider and old.group_id is not None and group_id is not None and old.group_id != group_id:
                        reason = 'existing_group_conflict'
                    else:
                        record['action'] = 'skip'
                        record['reason'] = 'already_enrolled'
                elif club.id in cross_competition:
                    reason = 'assigned_to_another_competition_in_season'
                elif allowed_groups and group_id not in allowed_groups:
                    reason = 'verified_group_required'
                else:
                    record['action'] = 'add'
                    record['reason'] = 'unique_exact_name'
            if reason:
                record['reason'] = reason
            result.append(record)
        # A target club may never be enrolled twice in the same input batch.
        counted = Counter(x['club_id'] for x in result if x['club_id'] is not None)
        for record in result:
            if record['club_id'] is not None and counted[record['club_id']] > 1:
                record['action'], record['reason'] = 'review', 'multiple_roster_matches'
        return result


def preview(db, competition_id, rows, provider=True):
    plan = make_plan(db, competition_id, rows, provider)
    summary = {action: sum(x['action'] == action for x in plan) for action in ('add', 'skip', 'review')}
    payload = {'competition_id': competition_id, 'source': 'api-football' if provider else 'official-csv',
               'summary': summary, 'teams': plan}
    payload['preview_hash'] = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return payload


def apply_plan(db, competition_id, rows, provider, expected_hash=None):
    """Caller commits or rolls back once; re-check all decisions inside transaction."""
    from .football_live import FootballTeamLink
    if roster_readonly(competition_id):
        raise HTTPException(403, 'Competition is read-only for roster operations')
    # Serialize competing enrollment transactions for this local competition on PostgreSQL.
    if db.query(models.Competition).filter_by(id=competition_id).with_for_update().first() is None:
        raise HTTPException(404, 'Competition not found')
    plan = preview(db, competition_id, rows, provider)
    if expected_hash is not None and plan['preview_hash'] != expected_hash:
        raise HTTPException(409, 'Preview changed; preview again before applying')
    for item in plan['teams']:
        if item['action'] == 'add':
            db.add(models.CompetitionEntry(competition_id=competition_id, club_id=item['club_id'], group_id=item['group_id']))
        if provider and item['action'] in ('add', 'skip'):
            existing = db.query(FootballTeamLink).filter_by(competition_id=competition_id,
                        provider_team_id=item['provider_team_id']).first()
            if not existing:
                db.add(FootballTeamLink(competition_id=competition_id,
                           provider_team_id=item['provider_team_id'], club_id=item['club_id']))
    db.flush()
    return plan


def commit_plan(db, competition_id, rows, provider, expected_hash=None):
    try:
        plan = apply_plan(db, competition_id, rows, provider, expected_hash)
        db.commit()
        return plan
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, 'Concurrent enrollment or mapping conflict; preview again') from exc
    except Exception:
        db.rollback()
        raise


def verified_evidence(rows, competition_id, league_id, season):
    """Fail closed unless a *pinned*, operator-reviewed official registration artifact
    independently enumerates the EXACT provider roster for this competition/season.
    No downloads or standing-table claims are accepted as evidence.
    """
    evidence_path = os.getenv('NEF_ROSTER_VERIFIED_EVIDENCE_PATH', '')
    pinned_digest = os.getenv('NEF_ROSTER_VERIFIED_EVIDENCE_SHA256', '')
    if not evidence_path or len(pinned_digest) != 64 or any(c not in '0123456789abcdef' for c in pinned_digest):
        raise HTTPException(403, 'Pinned verified registration evidence is required; roster enrollment disabled')
    try:
        path = Path(evidence_path).resolve(strict=True)
        if not path.is_file() or path.stat().st_size > 128_000:
            raise ValueError('Evidence is missing or too large')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != pinned_digest:
            raise ValueError('Evidence digest changed')
        evidence = json.loads(raw)
        source = evidence['source_url']
        parsed = urlparse(source)
        if (parsed.scheme != 'https' or parsed.hostname != 'fkfnairobieast.co.ke'
                or parsed.username or parsed.password or parsed.port
                or not parsed.path.startswith(('/registrations/', '/rosters/'))):
            raise ValueError('Source must be an explicit branch registration roster URL')
        if (evidence['evidence_type'] != 'official_registration_roster'
                or evidence['season'] != '2026/27'
                or evidence['competition_id'] != competition_id
                or evidence['provider_league_id'] != league_id
                or evidence['provider_season'] != season
                or evidence['season_verified'] is not True
                or evidence['registration_roster_verified'] is not True
                or evidence['complete_roster_verified'] is not True
                or not isinstance(evidence['verified_by'], str)
                or len(evidence['verified_by'].strip()) < 3
                or date.fromisoformat(evidence['verified_on']) > date.today()):
            raise ValueError('Registration review is incomplete or scope mismatched')
        official = evidence['registered_teams']
        if (not isinstance(official, list) or not official or len(official) > 500
                or any(not isinstance(n, str) or not normal(n) for n in official)):
            raise ValueError('Invalid official registration list')
        official_names = [normal(name) for name in official]
        provider_names = [normal(str(row.get('name') or '')) for row in rows]
        if (len(set(official_names)) != len(official_names)
                or len(set(provider_names)) != len(provider_names)
                or Counter(official_names) != Counter(provider_names)):
            raise ValueError('Provider roster differs from verified official registration roster')
        return {'source_url': source, 'evidence_sha256': pinned_digest,
                'verified_by': evidence['verified_by'], 'verified_on': evidence['verified_on']}
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(403, 'Verified registration evidence invalid or mismatched; no enrollment') from exc


async def auto_enroll(client, competition_id, league_id, season):
    """Invoked before fixture sync only when operator opts into automatic writes."""
    if roster_readonly(competition_id):
        return None  # Read-only policy wins even with both write flags enabled.
    if not writes_enabled() or os.getenv('API_FOOTBALL_AUTO_ENROLL', 'false').lower() != 'true':
        return None
    rows = await provider_rows(client, league_id, season)
    verified_evidence(rows, competition_id, league_id, season)
    db = SessionLocal()
    try:
        link = _mapping(db, competition_id)
        if (link.provider_league_id, link.provider_season) != (league_id, season):
            raise HTTPException(409, 'Competition provider mapping changed')
        return commit_plan(db, competition_id, rows, True)['summary']
    finally:
        db.close()


def install(router, current_admin):
    from .football_live import API_URL, require_enabled

    @router.get('/roster/preview', dependencies=[Depends(current_admin)])
    async def roster_preview(competition_id: int, season: int):
        require_enabled()
        db = SessionLocal()
        try:
            link = _mapping(db, competition_id)
            if link.provider_season != season:
                raise HTTPException(409, 'Season does not match existing competition link')
            async with httpx.AsyncClient(base_url=API_URL, timeout=20.0) as client:
                rows = await provider_rows(client, link.provider_league_id, season)
            return preview(db, competition_id, rows)
        finally:
            db.rollback()  # preview never commits or flushes
            db.close()

    @router.post('/roster/apply', dependencies=[Depends(current_admin)])
    async def roster_apply(body: ApplyRoster):
        require_enabled()
        if not writes_enabled():
            raise HTTPException(403, 'Roster writes are disabled')
        db = SessionLocal()
        try:
            link = _mapping(db, body.competition_id)
            async with httpx.AsyncClient(base_url=API_URL, timeout=20.0) as client:
                rows = await provider_rows(client, link.provider_league_id, link.provider_season)
            verified_evidence(rows, body.competition_id, link.provider_league_id, link.provider_season)
            return commit_plan(db, body.competition_id, rows, True, body.preview_hash)
        finally:
            db.close()

    @router.post('/roster/groups/verify', dependencies=[Depends(current_admin)])
    def verify_groups(body: VerifiedGroups):
        require_enabled()
        if not writes_enabled():
            raise HTTPException(403, 'Roster writes are disabled')
        db = SessionLocal()
        try:
            _competition(db, body.competition_id)
            if roster_readonly(body.competition_id):
                raise HTTPException(403, 'Competition is read-only for roster operations')
            if len({x.club_id for x in body.assignments}) != len(body.assignments):
                raise HTTPException(422, 'Duplicate club in verified groups')
            for item in body.assignments:
                if not db.get(models.Club, item.club_id):
                    raise HTTPException(422, 'Unknown club')
                group = db.get(models.CompetitionGroup, item.group_id)
                if not group or group.competition_id != body.competition_id:
                    raise HTTPException(422, 'Group does not belong to this competition')
                entry = db.query(models.CompetitionEntry).filter_by(competition_id=body.competition_id,
                                                                    club_id=item.club_id).first()
                if entry and entry.group_id is not None and entry.group_id != item.group_id:
                    raise HTTPException(409, 'Existing group assignment would conflict')
                existing = db.query(VerifiedRosterGroup).filter_by(competition_id=body.competition_id,
                                                                    club_id=item.club_id).first()
                if existing and existing.group_id != item.group_id:
                    raise HTTPException(409, 'Verified group change needs separate review')
                if not existing:
                    db.add(VerifiedRosterGroup(competition_id=body.competition_id,
                                               club_id=item.club_id, group_id=item.group_id, source=body.source))
            db.commit()
            return {'verified': len(body.assignments)}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @router.post('/roster/official/preview', dependencies=[Depends(current_admin)])
    def official_preview(body: OfficialRoster):
        require_enabled()
        if not body.official_roster_confirmed:
            raise HTTPException(422, 'Official roster provenance must be confirmed')
        rows = official_rows(body.csv_text)
        db = SessionLocal()
        try:
            return preview(db, body.competition_id, rows, provider=False)
        finally:
            db.rollback()
            db.close()

    @router.post('/roster/official/apply', dependencies=[Depends(current_admin)])
    def official_apply(body: OfficialRoster):
        require_enabled()
        if not writes_enabled():
            raise HTTPException(403, 'Roster writes are disabled')
        if not body.official_roster_confirmed or not body.preview_hash:
            raise HTTPException(422, 'Official roster confirmation and preview_hash required')
        rows = official_rows(body.csv_text)
        db = SessionLocal()
        try:
            return commit_plan(db, body.competition_id, rows, False, body.preview_hash)
        finally:
            db.close()
