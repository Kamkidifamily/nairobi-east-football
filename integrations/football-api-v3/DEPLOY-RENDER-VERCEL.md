# Additive Nairobi East Football v3 integration — deployment and safety

This bundle is **additive**, not a modification of the existing project's code. It was built without access to the repository's actual source code, database schema, or Vercel/Render accounts. Do not interpret it as a completed migration or integrated production deployment.

## Repository paths

- `integrations/football-api-v3/`: independent Python/FastAPI service using API-SPORTS API-Football v3, with own SQLite database, tests, and read/write API.
- `frontend/public/nef-live.html`: independent **read-only** live football page, expected to become `/nef-live.html` when a Vercel deployment serves the `public/` directory.
- `frontend/public/nef-config.js`: public URL configuration loaded by the live page. Replace the placeholder with your actual Render service URL, e.g. `https://YOUR-SERVICE.onrender.com/api/v1`. This file must contain NO secrets.

All files are new; the patch does not edit existing app routes, schema, standings, fixtures or results, or npm manifests. Installation must abort rather than overwrite a path that already exists. There is no direct link to an unknown application's database, and the existing app's historical data is not imported or overwritten. The new service begins with an empty database and imports configured provider competitions or new manual records.

## Render (new service, not a replacement for an existing one)

Create a separate **Web Service** from the same repository with:

- Root directory: `integrations/football-api-v3`
- Runtime: Docker
- Dockerfile path: `./Dockerfile` relative to that root
- Instance count: 1, worker count: 1
- Health check: `/api/v1/health`
- Persistent disk: mount `/var/data` (if the Render plan supports it). Set `DATABASE_PATH=/var/data/football.db`. On a service without persistent disk, SQLite data can disappear when the instance restarts or redeploys. Do not rely on the ephemeral filesystem for important historical data.

Required Render environment variables:

- `API_FOOTBALL_KEY`: secret API-SPORTS API-Football v3 key (server-side only).
- `ADMIN_TOKEN`: long, random secret; required for writes and sync requests. NEVER set it in Vercel client-side environment variables.
- `DATABASE_PATH`: `/var/data/football.db` when `/var/data` is a persistent disk; alternatively an explicitly managed persistent path.
- `ENABLE_SCHEDULER`: `true` for one always-on service instance and one scheduler; use `false` if orchestrating synchronization externally.
- `LIVE_SYNC_MINUTES`: `30` (adjust to provider quota).
- `SEASON_SYNC_HOURS`: `24` (adjust to provider quota).
- `CORS_ORIGINS`: the exact HTTPS origin of the Vercel frontend (e.g., `https://your-site.vercel.app`); optionally comma-separate custom domain and preview origins.

Optional: `OPENAI_API_KEY` (AI matching suggestions only), `OPENAI_MODEL` (default `gpt-4.1-mini`). Never commit any key or token. Do not set a second `PORT` manually unless required by Render; the Docker startup honors `$PORT` and defaults to `10000`.

`ENABLE_SCHEDULER=true` performs a sync on launch and at the configured intervals, while the service runs. Sleeping free instances won't update scores while asleep. One live sync every 30 minutes is ~48 upstream calls/day, in addition to season imports, paging, retries, and league discovery, so assess provider quota before enabling many leagues. Check `/api/v1/sync/status` (non-secret status metadata, currently public) and the documented `/docs` routes for results. For supported leagues an administrator must register a valid provider league ID and season (year in which the season starts), otherwise no upstream records are imported. Use the authenticated `/api/v1/provider/leagues` endpoint to discover coverage; this consumes quota. Local competitions without coverage remain manually managed in the companion service.

## Vercel

If the existing Vercel project serves files from `frontend/public/`, the page is at `/nef-live.html`; this link is **not** automatically added to the existing navigation, and other root-directory/static conventions may need a framework-specific adjustment.

To connect it, edit only `frontend/public/nef-config.js` with the live Render URL ending in `/api/v1` (no trailing slash). This static standalone page does **not** read a Vercel environment variable at runtime, so none is required for this packaged page. For a later framework-native integration, set a public URL variable in Vercel (for instance `NEXT_PUBLIC_NEF_FOOTBALL_API_BASE_URL` in Next.js or `VITE_NEF_FOOTBALL_API_BASE_URL` in Vite) **and change the consuming app code to read it**; merely setting such a variable does nothing with this patch. The API key and admin token must remain on Render, never in browser bundles.

## Verification

Backend local tests: run `python -m pip install -r requirements-dev.txt` and `python -m pytest -q` from `integrations/football-api-v3`. Tests use a fake provider; live upstream requests require real credentials and coverage. Verify `https://YOUR-RENDER-SERVICE/api/v1/health`, `.../competitions`, and `/nef-live.html` separately after deploying. Confirm Vercel is serving the correct `frontend/public/` path and that CORS includes its origin.

## Data protection

Before installing, back up the entire local clone, inspect `git status`, refuse any path collisions, and stage only this patch. Never delete/migrate existing app database tables. For production use a persistent database and backups. Imported provider fixtures are upserted using unique provider IDs; manual matches are not overwritten by provider updates, and exact manual/provider collisions are recorded for admin review. Approximate matches are not automatically merged. Tests do not prove compatibility with an unseen existing schema or deployment.
