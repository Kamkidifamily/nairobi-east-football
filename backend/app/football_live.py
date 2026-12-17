"""Opt-in API-Football v3 integration for the EXISTING Nairobi East SQLAlchemy DB.

No separate DB/service; automatic matching is exact and restricted to registered clubs.
Imported matches alone are writable by the provider. Admin changes lock them permanently.
"""
import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import models
from . import football_roster
from .database import Base, SessionLocal, engine

log = logging.getLogger(__name__)
API_URL = "https://v3.football.api-sports.io"
LIVE = {"1H", "HT", "2H", "ET", "BT", "P", "INT", "LIVE"}
FINISHED = {"FT", "AET", "PEN"}
UPCOMING = {"NS", "TBD"}
OTHER = {"PST": "Postponed", "CANC": "Cancelled", "ABD": "Abandoned", "SUSP": "Suspended", "AWD": "Awarded", "WO": "Walkover"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # existing Match.kickoff is naive


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def status_for(code: str) -> str | None:
    if code in LIVE:
        return "Live"
    if code in FINISHED:
        return os.getenv("API_FOOTBALL_FINISHED_STATUS", "Completed")
    if code in UPCOMING:
        return "Scheduled"
    return OTHER.get(code)


class FootballCompetitionLink(Base):
    __tablename__ = "football_competition_links"
    __table_args__ = (UniqueConstraint("provider_league_id", "provider_season", name="uq_football_league_season"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id", ondelete="CASCADE"), unique=True)
    provider_league_id: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_season: Mapped[int] = mapped_column(Integer, nullable=False)


class FootballTeamLink(Base):
    __tablename__ = "football_team_links"
    __table_args__ = (UniqueConstraint("competition_id", "provider_team_id", name="uq_football_competition_team"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id", ondelete="CASCADE"))
    provider_team_id: Mapped[int] = mapped_column(Integer, nullable=False)
    club_id: Mapped[int] = mapped_column(ForeignKey("clubs.id", ondelete="CASCADE"))


class FootballFixtureLink(Base):
    __tablename__ = "football_fixture_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_fixture_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True, index=True)
    match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), unique=True, nullable=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"))
    provider_status: Mapped[str] = mapped_column(String(20), default="NS")
    manual_lock: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FootballSyncState(Base):
    __tablename__ = "football_sync_state"
    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(80), unique=True)
    last_attempt: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(String(500), default="")


TABLES = [FootballCompetitionLink.__table__, FootballTeamLink.__table__, FootballFixtureLink.__table__, FootballSyncState.__table__, football_roster.VerifiedRosterGroup.__table__]


def enabled() -> bool:
    return os.getenv("API_FOOTBALL_ENABLED", "false").lower() == "true"


def require_enabled():
    if not enabled():
        raise HTTPException(503, "Football integration is disabled")


def initialize_tables():
    # Additive only; NEVER drop or alter any existing application table.
    Base.metadata.create_all(bind=engine, tables=TABLES, checkfirst=True)


def approved_club(db: Session, competition_id: int, club_id: int) -> bool:
    return bool(db.query(models.CompetitionEntry).filter_by(competition_id=competition_id, club_id=club_id).first())


def resolve_team(db: Session, competition_id: int, provider_team: dict[str, Any]) -> int | None:
    provider_id = provider_team.get("id")
    name = str(provider_team.get("name") or "")
    if type(provider_id) is not int or provider_id <= 0 or not name:
        return None
    link = db.query(FootballTeamLink).filter_by(competition_id=competition_id, provider_team_id=provider_id).first()
    if link:
        return link.club_id if db.get(models.Club, link.club_id) and approved_club(db, competition_id, link.club_id) else None
    # Only an unambiguous exact normalized name; never fuzzy-match or create clubs.
    candidates = db.query(models.Club).join(models.CompetitionEntry, models.CompetitionEntry.club_id == models.Club.id).filter(models.CompetitionEntry.competition_id == competition_id).all()
    matches = [c for c in candidates if normalized(c.name) == normalized(name)]
    if len(matches) != 1:
        return None
    # Persist unique provider-team mapping in same application DB.
    db.add(FootballTeamLink(competition_id=competition_id, provider_team_id=provider_id, club_id=matches[0].id))
    db.flush()
    return matches[0].id


def eligible_pair(db: Session, competition_id: int, home: int, away: int) -> bool:
    if home == away or not (approved_club(db, competition_id, home) and approved_club(db, competition_id, away)):
        return False
    groups = db.query(models.CompetitionGroup).filter_by(competition_id=competition_id).first()
    if groups:
        a = db.query(models.CompetitionEntry).filter_by(competition_id=competition_id, club_id=home).first()
        b = db.query(models.CompetitionEntry).filter_by(competition_id=competition_id, club_id=away).first()
        return a.group_id is not None and a.group_id == b.group_id
    return True


def parse_fixture(raw: dict[str, Any]) -> tuple[int, datetime, str, int | None, int | None] | None:
    try:
        fixture = raw["fixture"]
        fid = fixture["id"]
        code = fixture["status"]["short"]
        stamp = datetime.fromisoformat(fixture["date"].replace("Z", "+00:00"))
        if stamp.tzinfo is None or type(fid) is not int or fid <= 0 or not status_for(code):
            return None
        goals = raw.get("goals") or {}
        home, away = goals.get("home"), goals.get("away")
        if home is not None and (type(home) is not int or home < 0):
            return None
        if away is not None and (type(away) is not int or away < 0):
            return None
        if (home is None) != (away is None):
            return None
        if code in (LIVE | FINISHED) and home is None:
            return None  # never mark as completed/live without a valid score
        return fid, stamp.astimezone(timezone.utc).replace(tzinfo=None), code, home, away
    except (KeyError, ValueError, TypeError, AttributeError):
        return None


def sync_fixture(db: Session, raw: dict[str, Any], competition_id: int) -> tuple[str, int | None]:
    """One transaction owned by caller. Skip collisions; do not rewrite manual records."""
    parsed = parse_fixture(raw)
    if parsed is None:
        return "invalid", None
    fid, kickoff, code, home_score, away_score = parsed
    link = db.query(FootballFixtureLink).filter_by(provider_fixture_id=fid).first()
    if link and link.competition_id != competition_id:
        return "conflict", None
    if link and (link.manual_lock or link.match_id is None):
        return "protected", None
    try:
        home = resolve_team(db, competition_id, raw["teams"]["home"])
        away = resolve_team(db, competition_id, raw["teams"]["away"])
    except (KeyError, TypeError):
        return "invalid", None
    if not home or not away or not eligible_pair(db, competition_id, home, away):
        return "unmapped", None
    # Unknown identity is not a reason to overwrite an existing manual fixture.
    status = status_for(code)
    if not status:
        return "invalid", None
    if link:
        match = db.get(models.Match, link.match_id)
        if not match:
            link.manual_lock = True  # deleted manual fixture must not reappear
            return "protected", None
        if (match.competition_id, match.home_club_id, match.away_club_id) != (competition_id, home, away):
            return "conflict", None
        if (link.provider_status in FINISHED and code not in FINISHED) or (link.provider_status in LIVE and code in UPCOMING):
            return "protected", None
        changes = (match.kickoff != kickoff or match.status != status or (home_score is not None and (match.home_score != home_score or match.away_score != away_score)))
        if not changes:
            link.provider_status = code
            return "unchanged", match.id
        match.kickoff, match.status = kickoff, status
        # Do not overwrite known scores with null values from incomplete provider payloads.
        if home_score is not None:
            match.home_score, match.away_score = home_score, away_score
        link.provider_status, link.updated_at = code, utcnow()
        return "updated", match.id
    # Never claim or overwrite pre-existing fixtures, regardless of their scores.
    collisions = db.query(models.Match).filter(models.Match.competition_id == competition_id, models.Match.home_club_id == home, models.Match.away_club_id == away, models.Match.kickoff >= kickoff - timedelta(hours=3), models.Match.kickoff <= kickoff + timedelta(hours=3)).first()
    if collisions:
        return "conflict", None
    fixture = raw.get("fixture") or {}
    venue = (fixture.get("venue") or {}).get("name") or "Venue to be confirmed"
    league = raw.get("league") or {}
    round_name = league.get("round") or "Matchday"
    match = models.Match(competition_id=competition_id, home_club_id=home, away_club_id=away, kickoff=kickoff, status=status, home_score=home_score, away_score=away_score, venue=str(venue)[:160], round_name=str(round_name)[:80], notes="")
    db.add(match)
    db.flush()
    db.add(FootballFixtureLink(provider_fixture_id=fid, match_id=match.id, competition_id=competition_id, provider_status=code))
    return "created", match.id


def protect_manual_edit(db: Session, match_id: int, deleting: bool = False):
    """Must be called before the existing manual update/delete transaction commits."""
    # Manual edits must remain protected even while upstream sync is disabled.
    # On a first install where no provider tables exist, keep manual CRUD intact.
    if not inspect(engine).has_table("football_fixture_links"):
        return
    link = db.query(FootballFixtureLink).filter_by(match_id=match_id).first()
    if link:
        link.manual_lock = True
        if deleting:
            link.match_id = None


async def fetch_fixtures(client: httpx.AsyncClient, league_id: int, season: int) -> list[dict]:
    key = os.getenv("API_FOOTBALL_KEY", "")
    if not key:
        raise RuntimeError("API_FOOTBALL_KEY is missing")
    result = []
    # API-Football fixtures responses are normally unpaginated; honor paging if provided.
    for page in range(1, 21):
        response = await client.get("/fixtures", params={"league": league_id, "season": season, "page": page}, headers={"x-apisports-key": key})
        response.raise_for_status()
        data = response.json()
        if data.get("errors"):
            raise RuntimeError("API-Football rejected the fixture query")
        items = data.get("response")
        if not isinstance(items, list):
            raise RuntimeError("Invalid API-Football response")
        result.extend(items)
        paging = data.get("paging") or {}
        if page >= int(paging.get("total") or 1):
            return result
    raise RuntimeError("API-Football pagination exceeds safety limit")


async def run_sync(broadcast) -> dict:
    require_enabled()
    if not os.getenv("API_FOOTBALL_KEY"):
        raise HTTPException(503, "Provider key is not configured")
    counts = {name: 0 for name in ("created", "updated", "unchanged", "unmapped", "conflict", "protected", "invalid")}
    db = SessionLocal()
    try:
        links = [(x.competition_id, x.provider_league_id, x.provider_season) for x in db.query(FootballCompetitionLink).all()]
    finally:
        db.close()
    async with httpx.AsyncClient(base_url=API_URL, timeout=20.0) as client:
        for competition_id, league_id, season in links:
            scope = f"{league_id}:{season}"
            db = SessionLocal()
            try:
                state = db.query(FootballSyncState).filter_by(scope=scope).first()
                if not state:
                    state = FootballSyncState(scope=scope)
                    db.add(state)
                state.last_attempt = utcnow()
                db.commit()
                # Opt-in: enroll safe exact matches before fixture sync; failure cannot rewrite manual data.
                try:
                    roster_summary = await football_roster.auto_enroll(client, competition_id, league_id, season)
                    if roster_summary:
                        for action, amount in roster_summary.items():
                            counts['roster_' + action] = counts.get('roster_' + action, 0) + amount
                except Exception as roster_error:
                    log.warning('Roster enrollment skipped for %s: %s', scope, roster_error)
                    counts['roster_errors'] = counts.get('roster_errors', 0) + 1
                fixtures = await fetch_fixtures(client, league_id, season)
                for item in fixtures:
                    # Refuse cross-league data accidentally returned upstream.
                    if (item.get("league") or {}).get("id") != league_id or (item.get("league") or {}).get("season") != season:
                        counts["invalid"] += 1
                        continue
                    try:
                        outcome, match_id = sync_fixture(db, item, competition_id)
                        db.commit()
                    except IntegrityError:
                        db.rollback()  # race/duplicate: safe to skip, never overwrite
                        outcome, match_id = "conflict", None
                    except Exception:
                        db.rollback()
                        log.exception("Provider fixture rejected")
                        outcome, match_id = "invalid", None
                    counts[outcome] += 1
                    if outcome in ("created", "updated"):
                        await broadcast({"type": "match_updated" if outcome == "updated" else "match_created", "match_id": match_id})
                state = db.query(FootballSyncState).filter_by(scope=scope).first()
                state.last_success, state.last_error = utcnow(), ""
                db.commit()
            except Exception as exc:
                db.rollback()
                state = db.query(FootballSyncState).filter_by(scope=scope).first()
                if state:
                    state.last_error = str(exc)[:500]
                    db.commit()
                log.warning("Football sync failed for scope %s: %s", scope, exc)
                counts.setdefault("errors", 0)
                counts["errors"] += 1
            finally:
                db.close()
    return counts


class CompetitionMapping(BaseModel):
    competition_id: int = Field(gt=0)
    provider_league_id: int = Field(gt=0)
    provider_season: int = Field(ge=2000, le=2100)


class TeamMapping(BaseModel):
    competition_id: int = Field(gt=0)
    provider_team_id: int = Field(gt=0)
    club_id: int = Field(gt=0)


def install(app, current_admin, broadcast):
    """Register additive API routes on the existing app and reuse existing admin auth/ws."""
    router = APIRouter(prefix="/api/football", tags=["API-Football"])
    lock = asyncio.Lock()
    task: asyncio.Task | None = None

    @router.get("/scores")
    def scores():
        # Use own existing SessionLocal rather than a second database.
        require_enabled()
        local = SessionLocal()
        try:
            now = utcnow()
            rows = (local.query(models.Match, FootballFixtureLink)
                    .join(FootballFixtureLink, FootballFixtureLink.match_id == models.Match.id)
                    .filter(models.Match.kickoff >= now - timedelta(days=2), models.Match.kickoff <= now + timedelta(days=2))
                    .order_by(models.Match.kickoff.desc()).limit(100).all())
            clubs = {c.id: c.name for c in local.query(models.Club).all()}
            return [{"id": m.id, "competition_id": m.competition_id, "home": clubs.get(m.home_club_id, ""), "away": clubs.get(m.away_club_id, ""), "home_score": m.home_score, "away_score": m.away_score, "status": m.status, "provider_status": x.provider_status, "kickoff": m.kickoff.isoformat() + "Z", "source": "api-football", "manual_lock": x.manual_lock} for m, x in rows]
        finally:
            local.close()

    @router.get("/sync-status", dependencies=[Depends(current_admin)])
    def status():
        require_enabled()
        db = SessionLocal()
        try:
            return [{"scope": r.scope, "last_attempt": r.last_attempt, "last_success": r.last_success, "last_error": r.last_error} for r in db.query(FootballSyncState).all()]
        finally:
            db.close()

    @router.post("/competitions/link", dependencies=[Depends(current_admin)])
    def link_competition(data: CompetitionMapping):
        require_enabled()
        db = SessionLocal()
        try:
            if not db.get(models.Competition, data.competition_id):
                raise HTTPException(404, "Competition not found")
            link = db.query(FootballCompetitionLink).filter_by(competition_id=data.competition_id).first()
            if link:
                if (link.provider_league_id, link.provider_season) != (data.provider_league_id, data.provider_season):
                    raise HTTPException(409, "Competition mapping already exists; changing it requires an audited migration")
                return {"linked": True}
            db.add(FootballCompetitionLink(**data.model_dump()))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                raise HTTPException(409, "League/season already mapped")
            return {"linked": True}
        finally:
            db.close()

    @router.post("/teams/link", dependencies=[Depends(current_admin)])
    def link_team(data: TeamMapping):
        require_enabled()
        db = SessionLocal()
        try:
            if not db.query(FootballCompetitionLink).filter_by(competition_id=data.competition_id).first():
                raise HTTPException(400, "Map competition first")
            if not db.get(models.Club, data.club_id) or not approved_club(db, data.competition_id, data.club_id):
                raise HTTPException(400, "Club is not registered in the competition")
            old = db.query(FootballTeamLink).filter_by(competition_id=data.competition_id, provider_team_id=data.provider_team_id).first()
            if old:
                if old.club_id != data.club_id:
                    raise HTTPException(409, "Provider team is already mapped to another club")
                return {"linked": True}
            db.add(FootballTeamLink(**data.model_dump()))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                raise HTTPException(409, "Conflicting mapping")
            return {"linked": True}
        finally:
            db.close()

    async def sync_locked():
        if lock.locked():
            return {"busy": True}
        async with lock:
            return await run_sync(broadcast)

    @router.post("/sync", dependencies=[Depends(current_admin)])
    async def sync_now():
        return await sync_locked()

    async def scheduler():
        while True:
            await asyncio.sleep(max(15, int(os.getenv("API_FOOTBALL_SYNC_MINUTES", "30"))) * 60)
            try:
                await sync_locked()
            except Exception:
                log.exception("Scheduled API-Football sync failed")

    @app.on_event("startup")
    async def start_football():
        nonlocal task
        if enabled():
            if not os.getenv("API_FOOTBALL_KEY"):
                raise RuntimeError("API_FOOTBALL_ENABLED requires API_FOOTBALL_KEY")
            initialize_tables()
            if os.getenv("API_FOOTBALL_SCHEDULER", "false").lower() == "true":
                task = asyncio.create_task(scheduler())

    @app.on_event("shutdown")
    async def stop_football():
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    football_roster.install(router, current_admin)
    app.include_router(router)
    from . import football_sources
    football_sources.install(app, current_admin)
