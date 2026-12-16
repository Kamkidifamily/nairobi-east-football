"""Nairobi East Football: versioned, persistent API-Football v3 integration."""
import asyncio
import hmac
import json
import os
import re
import sqlite3
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

API_BASE = "https://v3.football.api-sports.io"
FINISHED = {"FT", "AET", "PEN"}
LIVE = {"1H", "HT", "2H", "ET", "BT", "P", "INT", "LIVE"}
ALL_STATUSES = FINISHED | LIVE | {"NS", "TBD", "PST", "CANC", "ABD", "AWD", "WO", "SUSP"}
DB_PATH = Path(os.getenv("DATABASE_PATH", "./data/football.db"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
PROVIDER_KEY = os.getenv("API_FOOTBALL_KEY", "")
OPENAI_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
LIVE_MINUTES = max(1, int(os.getenv("LIVE_SYNC_MINUTES", "30")))
SEASON_HOURS = max(1, int(os.getenv("SEASON_SYNC_HOURS", "24")))
SCHEDULER = os.getenv("ENABLE_SCHEDULER", "false").lower() == "true"
LOCK = asyncio.Lock()


def now():
    return datetime.now(timezone.utc).isoformat()


def normalized(name: str):
    return re.sub(r"[^a-z0-9]+", "", name.casefold())


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(DB_PATH), timeout=30)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        with db:
            yield db
    finally:
        db.close()


def initialize():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS competitions (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, season INTEGER NOT NULL,
                provider_league_id INTEGER, created_at TEXT NOT NULL,
                UNIQUE(provider_league_id, season));
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, provider_id INTEGER UNIQUE,
                created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS competition_teams (
                competition_id INTEGER NOT NULL REFERENCES competitions(id),
                team_id INTEGER NOT NULL REFERENCES teams(id),
                PRIMARY KEY(competition_id,team_id));
            CREATE TABLE IF NOT EXISTS matches (
                id INTEGER PRIMARY KEY, competition_id INTEGER NOT NULL REFERENCES competitions(id),
                provider_id INTEGER UNIQUE, home_team_id INTEGER NOT NULL REFERENCES teams(id),
                away_team_id INTEGER NOT NULL REFERENCES teams(id), kickoff TEXT NOT NULL,
                venue TEXT, status TEXT NOT NULL, home_goals INTEGER, away_goals INTEGER,
                source TEXT NOT NULL CHECK(source IN ('provider','manual')),
                updated_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_matches_competition ON matches(competition_id, kickoff);
            CREATE TABLE IF NOT EXISTS fixture_conflicts (
                provider_id INTEGER PRIMARY KEY, competition_id INTEGER NOT NULL,
                manual_match_id INTEGER NOT NULL, reason TEXT NOT NULL, detected_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS standings (
                competition_id INTEGER PRIMARY KEY REFERENCES competitions(id),
                rows_json TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sync_state (
                scope TEXT PRIMARY KEY, last_attempt TEXT, last_success TEXT,
                last_error TEXT, requests_remaining TEXT);
        """)


def rows(sql, args=()):
    with connect() as db:
        return [dict(row) for row in db.execute(sql, args)]


def authorized(x_admin_token: str | None = Header(default=None)):
    if not ADMIN_TOKEN or not x_admin_token or not hmac.compare_digest(ADMIN_TOKEN, x_admin_token):
        raise HTTPException(401, "Valid x-admin-token required; set ADMIN_TOKEN on the server")


def to_utc(value: str):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError("timezone missing")
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        raise HTTPException(422, "kickoff must be an ISO-8601 datetime with timezone")


class CompetitionIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    season: int = Field(ge=2000, le=2100)
    provider_league_id: int | None = Field(default=None, gt=0)


class MatchIn(BaseModel):
    competition_id: int
    home_team: str = Field(min_length=2)
    away_team: str = Field(min_length=2)
    kickoff: str
    venue: str | None = None
    status: str = "NS"
    home_goals: int | None = Field(default=None, ge=0)
    away_goals: int | None = Field(default=None, ge=0)

    @field_validator("status")
    @classmethod
    def status_valid(cls, value):
        if value not in ALL_STATUSES:
            raise ValueError("Unknown match status")
        return value


class MatchPatch(BaseModel):
    status: str
    home_goals: int | None = Field(default=None, ge=0)
    away_goals: int | None = Field(default=None, ge=0)

    @field_validator("status")
    @classmethod
    def status_valid(cls, value):
        if value not in ALL_STATUSES:
            raise ValueError("Unknown match status")
        return value


class MappingIn(BaseModel):
    provider_team_id: int = Field(gt=0)
    local_team_id: int = Field(gt=0)


def check_score(status, home, away):
    if status in FINISHED and (home is None or away is None):
        raise HTTPException(422, "Final results require two scores")
    if (home is None) != (away is None):
        raise HTTPException(422, "Supply both scores or neither")


def ensure_team(db, name, competition_id):
    # Exact unique name matching within a competition; never guess team identities.
    candidates = db.execute("""SELECT t.id,t.name FROM teams t JOIN competition_teams ct
        ON ct.team_id=t.id WHERE ct.competition_id=?""", (competition_id,)).fetchall()
    exact = [t for t in candidates if normalized(t["name"]) == normalized(name)]
    if len(exact) == 1:
        return exact[0]["id"]
    cur = db.execute("INSERT INTO teams(name,created_at) VALUES (?,?)", (name, now()))
    team_id = cur.lastrowid
    db.execute("INSERT INTO competition_teams VALUES (?,?)", (competition_id, team_id))
    return team_id


def provider_team(db, raw, competition_id):
    ext = raw["id"]
    match = db.execute("SELECT id FROM teams WHERE provider_id=?", (ext,)).fetchone()
    if match:
        team_id = match["id"]
    else:
        # Only auto-link exact UNIQUE names already registered to this competition.
        candidates = db.execute("""SELECT t.id,t.name FROM teams t JOIN competition_teams ct
            ON ct.team_id=t.id WHERE ct.competition_id=? AND t.provider_id IS NULL""", (competition_id,)).fetchall()
        matches = [t for t in candidates if normalized(t["name"]) == normalized(raw["name"])]
        if len(matches) == 1:
            team_id = matches[0]["id"]
            db.execute("UPDATE teams SET provider_id=? WHERE id=?", (ext, team_id))
        else:
            team_id = db.execute("INSERT INTO teams(name,provider_id,created_at) VALUES (?,?,?)",
                                 (raw["name"], ext, now())).lastrowid
    db.execute("INSERT OR IGNORE INTO competition_teams VALUES (?,?)", (competition_id, team_id))
    return team_id


def upsert_fixture(db, item, competition_id):
    fix, rawteams, goals = item["fixture"], item["teams"], item.get("goals") or {}
    status = (fix.get("status") or {}).get("short", "TBD")
    if status not in ALL_STATUSES:
        status = "TBD"
    home, away = provider_team(db, rawteams["home"], competition_id), provider_team(db, rawteams["away"], competition_id)
    if home == away:
        raise ValueError("Fixture home and away teams resolved to the same ID")
    # A previously entered local fixture may refer to this provider fixture.
    # Do not silently replace a manual score or display an exact duplicate.
    exact = db.execute("""SELECT id FROM matches
       WHERE source='manual' AND competition_id=? AND home_team_id=? AND away_team_id=?
         AND kickoff=?""", (competition_id, home, away, to_utc(fix["date"]))).fetchone()
    if exact:
        db.execute("""INSERT INTO fixture_conflicts(provider_id,competition_id,manual_match_id,reason,detected_at)
             VALUES(?,?,?,?,?) ON CONFLICT(provider_id) DO UPDATE SET
             reason=excluded.reason,detected_at=excluded.detected_at""",
             (fix["id"], competition_id, exact["id"], "Exact kickoff and team match with manually entered fixture: review before linking", now()))
        return
    hg, ag = goals.get("home"), goals.get("away")
    if hg is None or ag is None:
        hg = ag = None
    db.execute("""INSERT INTO matches
        (competition_id,provider_id,home_team_id,away_team_id,kickoff,venue,status,home_goals,away_goals,source,updated_at)
        VALUES (?,?,?,?,?,?,?,?,?,'provider',?)
        ON CONFLICT(provider_id) DO UPDATE SET
          home_team_id=excluded.home_team_id,away_team_id=excluded.away_team_id,
          kickoff=excluded.kickoff,venue=excluded.venue,status=excluded.status,
          home_goals=excluded.home_goals,away_goals=excluded.away_goals,updated_at=excluded.updated_at
        WHERE matches.competition_id=excluded.competition_id AND matches.source='provider'""",
        (competition_id, fix["id"], home, away, to_utc(fix["date"]),
         (fix.get("venue") or {}).get("name"), status, hg, ag, now()))


async def upstream(client, endpoint, params):
    if not PROVIDER_KEY:
        raise RuntimeError("API_FOOTBALL_KEY is not configured")
    try:
        result = await client.get(f"{API_BASE}/{endpoint}", params=params,
                                  headers={"x-apisports-key": PROVIDER_KEY})
        result.raise_for_status()
        data = result.json()
        if data.get("errors"):
            raise RuntimeError(f"Provider error: {json.dumps(data['errors'])[:300]}")
        if not isinstance(data.get("response"), list):
            raise RuntimeError("Provider returned an invalid response")
        return data["response"], data.get("paging") or {}, result.headers.get("x-ratelimit-requests-remaining")
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(f"Provider request failed: {type(exc).__name__}") from exc


async def paged(client, endpoint, params):
    # API-Football supplies paging metadata; honor it rather than silently truncating.
    result = []
    page = 1
    remaining = None
    while True:
        data, paging, remaining = await upstream(client, endpoint, {**params, "page": page} if page > 1 else params)
        result.extend(data)
        if page >= int(paging.get("total") or 1):
            return result, remaining
        page += 1


def record_sync(scope, error=None, remaining=None):
    with connect() as db:
        previous = db.execute("SELECT last_success FROM sync_state WHERE scope=?", (scope,)).fetchone()
        db.execute("""INSERT INTO sync_state(scope,last_attempt,last_success,last_error,requests_remaining)
           VALUES(?,?,?,?,?) ON CONFLICT(scope) DO UPDATE SET
           last_attempt=excluded.last_attempt,last_success=excluded.last_success,
           last_error=excluded.last_error,requests_remaining=excluded.requests_remaining""",
           (scope, now(), previous["last_success"] if error and previous else (None if error else now()),
            str(error)[:350] if error else None, remaining))


async def sync_seasons(client):
    results = []
    for competition in rows("SELECT * FROM competitions WHERE provider_league_id IS NOT NULL ORDER BY id"):
        scope = f"season:{competition['id']}"
        try:
            params = {"league": competition["provider_league_id"], "season": competition["season"]}
            fixtures, remaining = await paged(client, "fixtures", params)
            # Reject mismatched upstream league metadata before writing.
            fixtures = [f for f in fixtures if f.get("league", {}).get("id") == competition["provider_league_id"]
                        and f.get("league", {}).get("season") == competition["season"]]
            with connect() as db:
                for fixture in fixtures:
                    upsert_fixture(db, fixture, competition["id"])
            # Official standings take precedence over calculated standings; a failure
            # in this optional request must not discard already-imported fixtures.
            standings_error = None
            try:
                data, _, remaining2 = await upstream(client, "standings", params)
                remaining = remaining2 or remaining
                league_rows = []
                for block in data:
                    league_rows += (block.get("league") or {}).get("standings") or []
                if league_rows:
                    with connect() as db:
                        db.execute("""INSERT INTO standings VALUES(?,?,?) ON CONFLICT(competition_id)
                          DO UPDATE SET rows_json=excluded.rows_json,updated_at=excluded.updated_at""",
                          (competition["id"], json.dumps(league_rows), now()))
            except Exception as exc:
                standings_error = str(exc)
            record_sync(scope, remaining=remaining)
            results.append({"scope": scope, "fixtures": len(fixtures), "standings_warning": standings_error})
        except Exception as exc:
            record_sync(scope, error=exc)
            results.append({"scope": scope, "error": str(exc)})
    return results


async def sync_live(client):
    scope = "live"
    try:
        # A fixture disappears from the provider's `live=all` response at full
        # time. Recheck previously live fixture IDs to capture final results
        # without waiting for the daily season import.
        previous = rows("""SELECT provider_id,competition_id FROM matches
            WHERE source='provider' AND provider_id IS NOT NULL AND status IN
            (""" + ",".join("?" for _ in LIVE) + ")", tuple(sorted(LIVE)))
        data, remaining = await paged(client, "fixtures", {"live": "all"})
        active_ids = {item.get("fixture", {}).get("id") for item in data}
        updated = 0
        with connect() as db:
            for item in data:
                league = item.get("league") or {}
                comp = db.execute("SELECT id FROM competitions WHERE provider_league_id=? AND season=?",
                                  (league.get("id"), league.get("season"))).fetchone()
                if comp:
                    upsert_fixture(db, item, comp["id"])
                    updated += 1
        vanished = [item for item in previous if item["provider_id"] not in active_ids]
        # API-Football accepts at most twenty IDs per fixtures?ids request.
        finalized = 0
        for start in range(0, len(vanished), 20):
            chunk = vanished[start:start + 20]
            entries, _, left = await upstream(client, "fixtures", {
                "ids": "-".join(str(item["provider_id"]) for item in chunk)
            })
            remaining = left or remaining
            target = {item["provider_id"]: item["competition_id"] for item in chunk}
            with connect() as db:
                for entry in entries:
                    fid = (entry.get("fixture") or {}).get("id")
                    if fid not in target:
                        continue
                    competition = db.execute(
                        "SELECT provider_league_id,season FROM competitions WHERE id=?",
                        (target[fid],)).fetchone()
                    league = entry.get("league") or {}
                    if not competition or (league.get("id"), league.get("season")) != (
                        competition["provider_league_id"], competition["season"]
                    ):
                        continue
                    upsert_fixture(db, entry, target[fid])
                    finalized += 1
        record_sync(scope, remaining=remaining)
        return {"scope": scope, "updated": updated, "rechecked": finalized}
    except Exception as exc:
        record_sync(scope, error=exc)
        return {"scope": scope, "error": str(exc)}


async def run_sync(mode):
    if not PROVIDER_KEY:
        raise HTTPException(503, "API_FOOTBALL_KEY not configured")
    if LOCK.locked():
        raise HTTPException(409, "Synchronization already running")
    async with LOCK:
        async with httpx.AsyncClient(timeout=25.0) as client:
            result = []
            if mode in ("season", "all"):
                result += await sync_seasons(client)
            if mode in ("live", "all"):
                result.append(await sync_live(client))
            return result


async def scheduler_loop():
    # One-process scheduler only. For multi-worker deployments disable this and
    # trigger the protected sync endpoint from a single cron/worker process.
    last_season = 0.0
    last_live = 0.0
    loop = asyncio.get_running_loop()
    while True:
        current = loop.time()
        try:
            if PROVIDER_KEY and current - last_season >= SEASON_HOURS * 3600:
                last_season = current
                await run_sync("season")
            if PROVIDER_KEY and current - last_live >= LIVE_MINUTES * 60:
                last_live = current
                await run_sync("live")
        except Exception as exc:
            record_sync("scheduler", error=exc)
        await asyncio.sleep(20)


@asynccontextmanager
async def lifespan(app):
    initialize()
    task = asyncio.create_task(scheduler_loop()) if SCHEDULER else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Nairobi East Football", version="1.0.0", lifespan=lifespan,
              description="Local football data and API-Football v3 integration. API prefix is /api/v1.")
origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["content-type", "x-admin-token"])


@app.get("/api/v1/health")
def health():
    return {"ok": True, "api_version": "v1", "provider": "API-Football v3", "configured": bool(PROVIDER_KEY)}


@app.get("/api/v1/competitions")
def competitions():
    return rows("SELECT * FROM competitions ORDER BY name,season DESC")


@app.post("/api/v1/competitions", dependencies=[Depends(authorized)], status_code=201)
def add_competition(payload: CompetitionIn):
    try:
        with connect() as db:
            cid = db.execute("INSERT INTO competitions(name,season,provider_league_id,created_at) VALUES(?,?,?,?)",
                             (payload.name, payload.season, payload.provider_league_id, now())).lastrowid
        return {"id": cid, **payload.model_dump()}
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Competition provider league and season already configured")


MATCH_SELECT = """SELECT m.id,m.competition_id,m.provider_id,m.kickoff,m.venue,m.status,
    m.home_goals,m.away_goals,m.source,m.updated_at,
    h.id AS home_team_id,h.name AS home_team,a.id AS away_team_id,a.name AS away_team
    FROM matches m JOIN teams h ON m.home_team_id=h.id JOIN teams a ON m.away_team_id=a.id"""


@app.get("/api/v1/competitions/{competition_id}/fixtures")
def fixtures(competition_id: int, status: Literal["all", "live", "scheduled", "finished"] = "all",
             limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    if not rows("SELECT id FROM competitions WHERE id=?", (competition_id,)):
        raise HTTPException(404, "Competition not found")
    extra, params = "", [competition_id]
    if status == "live":
        extra = f" AND m.status IN ({','.join('?' for _ in LIVE)})"
        params.extend(sorted(LIVE))
    elif status == "finished":
        extra = f" AND m.status IN ({','.join('?' for _ in FINISHED)})"
        params.extend(sorted(FINISHED))
    elif status == "scheduled":
        extra = " AND m.status IN ('NS','TBD','PST')"
    return rows(MATCH_SELECT + " WHERE m.competition_id=?" + extra + " ORDER BY m.kickoff LIMIT ? OFFSET ?",
                (*params, limit, offset))


@app.get("/api/v1/live")
def live():
    matches = rows(MATCH_SELECT + f" WHERE m.status IN ({','.join('?' for _ in LIVE)}) ORDER BY m.kickoff",
                   tuple(sorted(LIVE)))
    sync = rows("SELECT last_success,last_error FROM sync_state WHERE scope='live'")
    return {"matches": matches, "last_synced_at": sync[0]["last_success"] if sync else None,
            "last_error": sync[0]["last_error"] if sync else None}


def calculated_standings(competition_id):
    matches = rows(MATCH_SELECT + f" WHERE m.competition_id=? AND m.status IN ({','.join('?' for _ in FINISHED)})"
                   " AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL", (competition_id, *sorted(FINISHED)))
    allteams = rows("""SELECT t.id,t.name FROM teams t JOIN competition_teams ct ON t.id=ct.team_id
                    WHERE ct.competition_id=?""", (competition_id,))
    table = {t["id"]: {"team_id": t["id"], "team": t["name"], "played": 0, "won": 0,
                       "drawn": 0, "lost": 0, "gf": 0, "ga": 0, "gd": 0, "points": 0} for t in allteams}
    for match in matches:
        home, away = table[match["home_team_id"]], table[match["away_team_id"]]
        hg, ag = match["home_goals"], match["away_goals"]
        for entry, scored, conceded in ((home, hg, ag), (away, ag, hg)):
            entry["played"] += 1
            entry["gf"] += scored
            entry["ga"] += conceded
            entry["gd"] += scored - conceded
        if hg == ag:
            home["drawn"] += 1
            away["drawn"] += 1
            home["points"] += 1
            away["points"] += 1
        else:
            winner, loser = (home, away) if hg > ag else (away, home)
            winner["won"] += 1
            loser["lost"] += 1
            winner["points"] += 3
    result = sorted(table.values(), key=lambda r: (-r["points"], -r["gd"], -r["gf"], r["team"]))
    for index, item in enumerate(result, 1):
        item["rank"] = index
    return result


@app.get("/api/v1/competitions/{competition_id}/standings")
def get_standings(competition_id: int):
    comp = rows("SELECT * FROM competitions WHERE id=?", (competition_id,))
    if not comp:
        raise HTTPException(404, "Competition not found")
    official = rows("SELECT * FROM standings WHERE competition_id=?", (competition_id,))
    if official:
        return {"source": "provider", "updated_at": official[0]["updated_at"],
                "groups": json.loads(official[0]["rows_json"])}
    return {"source": "calculated", "notice": "3/1/0 scoring; no disciplinary deductions or league-specific tie breakers",
            "groups": [calculated_standings(competition_id)]}


@app.post("/api/v1/matches", dependencies=[Depends(authorized)], status_code=201)
def create_match(payload: MatchIn):
    check_score(payload.status, payload.home_goals, payload.away_goals)
    if normalized(payload.home_team) == normalized(payload.away_team):
        raise HTTPException(422, "Home and away teams must differ")
    kickoff = to_utc(payload.kickoff)
    with connect() as db:
        competition = db.execute("SELECT id FROM competitions WHERE id=?", (payload.competition_id,)).fetchone()
        if not competition:
            raise HTTPException(404, "Competition not found")
        home = ensure_team(db, payload.home_team, payload.competition_id)
        away = ensure_team(db, payload.away_team, payload.competition_id)
        mid = db.execute("""INSERT INTO matches(competition_id,home_team_id,away_team_id,kickoff,venue,status,
              home_goals,away_goals,source,updated_at) VALUES(?,?,?,?,?,?,?,?, 'manual',?)""",
              (payload.competition_id, home, away, kickoff, payload.venue, payload.status,
               payload.home_goals, payload.away_goals, now())).lastrowid
    return {"id": mid, "source": "manual"}


@app.patch("/api/v1/matches/{match_id}", dependencies=[Depends(authorized)])
def update_match(match_id: int, payload: MatchPatch):
    check_score(payload.status, payload.home_goals, payload.away_goals)
    with connect() as db:
        match = db.execute("SELECT source FROM matches WHERE id=?", (match_id,)).fetchone()
        if not match:
            raise HTTPException(404, "Match not found")
        if match["source"] != "manual":
            raise HTTPException(409, "Provider-sourced fixtures cannot be manually overwritten")
        db.execute("UPDATE matches SET status=?,home_goals=?,away_goals=?,updated_at=? WHERE id=?",
                   (payload.status, payload.home_goals, payload.away_goals, now(), match_id))
    return {"id": match_id, "updated": True}


@app.post("/api/v1/mappings", dependencies=[Depends(authorized)])
def link_team(payload: MappingIn):
    with connect() as db:
        team = db.execute("SELECT id,provider_id FROM teams WHERE id=?", (payload.local_team_id,)).fetchone()
        other = db.execute("SELECT id FROM teams WHERE provider_id=?", (payload.provider_team_id,)).fetchone()
        if not team:
            raise HTTPException(404, "Local team not found")
        if (other and other["id"] != team["id"]) or (team["provider_id"] not in (None, payload.provider_team_id)):
            raise HTTPException(409, "Provider team ID already linked or team already has a different provider ID")
        db.execute("UPDATE teams SET provider_id=? WHERE id=?", (payload.provider_team_id, payload.local_team_id))
    return {"linked": True}


@app.get("/api/v1/provider/leagues", dependencies=[Depends(authorized)])
async def provider_leagues(country: str = Query("Kenya", min_length=2, max_length=80),
                           season: int = Query(2026, ge=2000, le=2100)):
    """Discover supported competition IDs before configuring provider imports."""
    async with httpx.AsyncClient(timeout=25) as client:
        try:
            data, remaining = await paged(client, "leagues", {"country": country, "season": season})
            return {"country": country, "season": season, "remaining_requests": remaining,
                    "leagues": [{"id": entry["league"]["id"], "name": entry["league"]["name"],
                                 "type": entry["league"].get("type")}
                                for entry in data if entry.get("league") and entry["league"].get("id") is not None]}
        except RuntimeError as exc:
            raise HTTPException(502, str(exc))


@app.get("/api/v1/teams")
def teams(competition_id: int | None = None):
    if competition_id:
        return rows("""SELECT t.* FROM teams t JOIN competition_teams ct ON ct.team_id=t.id
                     WHERE ct.competition_id=? ORDER BY t.name""", (competition_id,))
    return rows("SELECT * FROM teams ORDER BY name")


@app.get("/api/v1/mappings/suggestions", dependencies=[Depends(authorized)])
def mapping_suggestions(name: str = Query(min_length=2), competition_id: int | None = None):
    candidates = teams(competition_id)
    suggestions = sorted(({"team_id": t["id"], "name": t["name"],
                            "similarity": round(SequenceMatcher(None, normalized(name), normalized(t["name"])).ratio(), 3)}
                           for t in candidates), key=lambda t: -t["similarity"])
    return {"query": name, "suggestions": suggestions[:5], "auto_linked": False}


class AISuggestionIn(BaseModel):
    external_team_name: str = Field(min_length=2, max_length=120)
    competition_id: int


@app.post("/api/v1/mappings/ai-suggest", dependencies=[Depends(authorized)])
async def ai_suggest(payload: AISuggestionIn):
    """Optional AI identity suggestion only; never writes mappings or scores."""
    if not OPENAI_KEY:
        raise HTTPException(503, "OPENAI_API_KEY not configured; use deterministic suggestions")
    candidates = teams(payload.competition_id)
    if not candidates:
        return {"suggested_team_id": None, "reason": "No local teams", "auto_linked": False}
    prompt = {"external_name": payload.external_team_name,
              "choices": [{"id": t["id"], "name": t["name"]} for t in candidates[:100]]}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post("https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENAI_KEY}"},
                json={"model": OPENAI_MODEL, "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": "Suggest only an unequivocal same football club from choices. Return JSON {\"team_id\": integer|null, \"reason\": string}. Never invent an ID or result. When uncertain, return null. This is a suggestion, not verification."},
                                   {"role": "user", "content": json.dumps(prompt)}]})
            response.raise_for_status()
            proposal = json.loads(response.json()["choices"][0]["message"]["content"])
            proposed_id = proposal.get("team_id")
            valid = {t["id"] for t in candidates[:100]}
            proposed_id = proposed_id if type(proposed_id) is int and proposed_id in valid else None
            return {"suggested_team_id": proposed_id, "reason": str(proposal.get("reason", ""))[:300],
                    "auto_linked": False, "requires_admin_approval": True}
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(502, f"AI suggestion unavailable: {type(exc).__name__}")


@app.get("/api/v1/sync/status")
def sync_status():
    return {"provider_configured": bool(PROVIDER_KEY), "scheduler_enabled": SCHEDULER,
            "live_sync_minutes": LIVE_MINUTES, "season_sync_hours": SEASON_HOURS,
            "status": rows("SELECT * FROM sync_state ORDER BY scope"),
            "conflicts": rows("SELECT * FROM fixture_conflicts ORDER BY detected_at DESC")}


@app.post("/api/v1/sync/run", dependencies=[Depends(authorized)])
async def sync_now(mode: Literal["all", "live", "season"] = "all"):
    return {"results": await run_sync(mode)}


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).resolve().parent.parent / "static" / "index.html")
