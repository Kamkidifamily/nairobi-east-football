# Nairobi East Football — API-Football v3 integration

A deployable, **standalone** live-football service and dashboard using the API-SPORTS **API-Football v3** data provider. This is a companion package, **not a commit to or migration of** `Kamkidifamily/nairobi-east-football`: the linked repository was not available to inspect. Until the original app's code and data schema are available, integrate via HTTP or host the dashboard separately. No existing database or data has been modified.

## Included

- Versioned REST endpoints under `/api/v1` (OpenAPI at `/docs`)
- API-Football v3 fixtures, live scores, league tables, identity mapping and provider IDs
- SQLite persistence, idempotent provider-fixture upserts, timestamps and synchronization status
- Manual Nairobi grassroots competitions, fixtures, final scores and calculated standings
- Duplicate guard for exact manual/provider fixtures and an admin-visible conflict list
- Deterministic match-name suggestions; optional OpenAI-backed candidate suggestions (not automatic mappings/results)
- Browser dashboard (fixtures, live score cards, tables, admin controls) at `/`
- Protected writes, server-side API keys, provider error tracking, per-process synchronization lock, configurable periodic jobs

## Quick start

Requirements: Python 3.11+ and an [API-Football](https://dashboard.api-football.com/) v3 key. Register and verify that your league is actually covered by the provider. Some Kenyan/community competitions will not appear in API-Football; create them locally without a provider league ID.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env: set API_FOOTBALL_KEY, ADMIN_TOKEN and CORS_ORIGINS
set -a; . ./.env; set +a
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Open `http://127.0.0.1:8000/` (app) or `/docs` (API). Credentials are read from the server environment; **do not put the API-Football key or OpenAI key in frontend JavaScript**. Change `CORS_ORIGINS` for your actual existing frontend. `.env` is ignored by Git and must not be committed. The example values are placeholders, not active credentials.

### Docker

```sh
docker build -t nairobi-football-v3 .
docker run --rm -p 8000:8000 --env-file .env -v football-data:/app/data nairobi-football-v3
```

For production, use HTTPS, limit CORS, rotate the admin token, back up the SQLite file, and keep `--workers 1` when `ENABLE_SCHEDULER=true`. Alternatively set `ENABLE_SCHEDULER=false` and invoke `/api/v1/sync/run` from **one** scheduled job. No provider request happens until the scheduler or a protected sync call runs. Initial sync may consume one or more API calls per league; `/fixtures` may paginate.

## Configure competitions and import

Add your API-Football league ID and its season **start year**. For example, use IDs listed by your API-Football account; do not guess the IDs of local Kenyan leagues. When a league is absent from the provider, omit `provider_league_id` and use the local match admin screen.

```sh
curl -X POST http://127.0.0.1:8000/api/v1/competitions \
  -H "x-admin-token: $ADMIN_TOKEN" -H 'content-type: application/json' \
  -d '{"name":"Your Verified League","season":2026,"provider_league_id":1234}'

# Import the registered season's fixtures and standings
curl -X POST 'http://127.0.0.1:8000/api/v1/sync/run?mode=season' \
  -H "x-admin-token: $ADMIN_TOKEN"

# Update in-progress fixtures
curl -X POST 'http://127.0.0.1:8000/api/v1/sync/run?mode=live' \
  -H "x-admin-token: $ADMIN_TOKEN"

# Public read endpoints
curl http://127.0.0.1:8000/api/v1/competitions
curl 'http://127.0.0.1:8000/api/v1/competitions/1/fixtures?status=scheduled'
curl http://127.0.0.1:8000/api/v1/competitions/1/standings
curl http://127.0.0.1:8000/api/v1/live
curl http://127.0.0.1:8000/api/v1/sync/status
```

OpenAPI at `/docs` lists all routes. The `x-admin-token` header is required for additions, changes, mappings and synchronization. Public responses contain neither provider credentials nor the admin token.

To discover whether API-Football covers a Kenyan competition, open **Find provider league ID** in administrator tools, or request `GET /api/v1/provider/leagues?country=Kenya&season=2026` with the `x-admin-token` header. This makes a provider API call and consumes quota.

### Existing teams and histories

This package **does not** import or replace data from the original project. For a migration, inspect the original schema, back it up, map existing team/match/competition IDs into this package, and reconcile manually entered fixtures before enabling provider synchronization. The package only auto-links teams when names normalize to an exact, unique match **within the same competition**. Similar-looking names are only suggestions; an administrator must approve a mapping using `POST /api/v1/mappings`. If a provider fixture exactly matches a manually entered fixture, the provider fixture is skipped and a conflict is shown at `GET /api/v1/sync/status` (field `conflicts`). This prevents accidental overwrite, but exact kickoff/team checks cannot detect every duplicate. No automatic merge is performed.

## Sync and data-source rules

- `ENABLE_SCHEDULER=true` triggers a season import on launch and every `SEASON_SYNC_HOURS` thereafter. A global live sync occurs on launch and every `LIVE_SYNC_MINUTES` thereafter. Default = once/day per configured league plus one global live request every 30 minutes (48/day), before pagination and optional retries. Check your account's quota and adjust by number of leagues. Live scores shown in the dashboard update every minute **from the local database**, not directly from the sports provider.
- The upstream API is `https://v3.football.api-sports.io/`; authentication is `x-apisports-key`. Provider status and scoring are copied verbatim; no scores are generated by AI. Final-score statuses are FT/AET/PEN. Provider data and local manual data remain distinguished by `source`.
- Provider standings, when present, take priority for provider-mapped competitions. They include official rankings and rules; manual games in those competitions **do not change** the provider's table. For competitions without provider standings, local standings use 3 points/win, 1/draw, goal difference then goals scored. Local ranking **does not** implement special tie-breakers, point deductions or abandoned-match adjudication.
- Errors are retained at `/api/v1/sync/status`; records already imported remain available during provider outages. Upstream data requires both active API coverage and a valid API key. An external league not covered by your subscription can still be managed manually.
- Optional OpenAI: set `OPENAI_API_KEY`, then call `POST /api/v1/mappings/ai-suggest` with `{ "external_team_name": "...", "competition_id": 1 }`. This **only suggests** a registered local team. No AI output automatically approves identities or changes scores.
- Secrets and server state should only be accessible to operators. Status metadata (`/sync/status`) is currently public for dashboard operation; protect it behind your app's authentication proxy if it is sensitive.

## Existing app integration

Host the service on a stable HTTPS URL, e.g. `https://football-api.example.com`. In an existing React/Vue/Next.js app, request these routes from your **server** or permitted browser origin:

```js
const API = 'https://football-api.example.com/api/v1';
const fixtures = await fetch(`${API}/competitions/1/fixtures?status=all`).then(r => r.json());
const standings = await fetch(`${API}/competitions/1/standings`).then(r => r.json());
const live = await fetch(`${API}/live`).then(r => r.json());
```

Poll `/live` at an appropriate interval (the provided browser UI polls every 60 seconds); it returns previously synchronized provider data. You can reuse `static/index.html` as the separate dashboard, or port its rendering functions into the existing application's components. Do not expose the admin token from public frontend build variables; use an authenticated backend administration route/proxy in production. This sample dashboard contains a manual admin token field and should be access-controlled in a production app.

## Tests

```sh
pip install pytest
pytest -q
```

The tests mock provider responses (no real API key or paid calls required), verify secure writes, manual results, idempotent provider imports, provider rankings, live data, error handling and candidate suggestions. Passing tests **do not** demonstrate live coverage, network connectivity, or integration into the unavailable original repository.
