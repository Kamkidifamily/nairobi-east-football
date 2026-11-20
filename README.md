# Nairobi East Football — Development Release

A React/Vite public football portal and FastAPI management API. This release expands the original starter with editable admin records, club badge uploads, player/squad registration, match events, automatic goal score updates, player rankings and WebSocket notifications.

## Current functionality

### Public website
- Home, fixtures, results, competition directory, standings, club directory, player statistics, news and grounds information.
- Club badges and published squad names, shirt numbers and positions.
- Automatic league tables based on matches marked `Played` (3 points for a win, 1 for a draw).
- Public player statistics (goals, assists and cards) derived from recorded match events.
- Automatic refresh every 15 seconds plus WebSocket-triggered refresh when live match events are submitted.

### Administration
- JWT administrator login.
- Create, edit and delete competitions, clubs, players, matches and news.
- Upload club badges (PNG, JPG, WEBP or SVG, maximum 3 MB).
- Manage player names, clubs, shirt numbers, positions, seasons and registration status.
- Add match events: goals, own goals, cards, substitutions, penalty missed, half-time, full-time and notes.
- Goal events update the match score; half-time and full-time events update match status.
- Competition club entries can be managed through the API.

### API and storage
- FastAPI, SQLAlchemy and SQLite by default; PostgreSQL supported through `DATABASE_URL`.
- Uploaded badges are stored in `backend/uploads` and served at `/uploads/...`.
- WebSocket endpoint: `/ws/live`.
- New `players` and `match_events` tables are created automatically on startup. Existing tables are not destructively recreated.

## Local setup on Windows PowerShell

Use Python 3.13 as tested for this project dependency set. If PowerShell blocks npm.ps1, use `npm.cmd`.

### 1. Backend

```powershell
cd backend
Copy-Item .env.example .env
py -3.13 -m pip install --user -r requirements.txt
py -3.13 -m uvicorn app.main:app --reload
```

API: http://127.0.0.1:8000  
API documentation: http://127.0.0.1:8000/docs  
Health check: http://127.0.0.1:8000/api/health

Local development default administrator (change before deployment):
- Email: `admin@nairobieastfootball.local`
- Password: `ChangeMe123!`

### 2. Frontend (second terminal)

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open the Vite URL shown in the terminal, usually http://localhost:5173.

If the backend is hosted elsewhere, create `frontend/.env` with:

```text
VITE_API_URL=http://localhost:8000/api
```

## Competition structure

A fresh database seeds:
- Men's Regional: Zones A and B.
- Men's County: Zones A, B, C and D.
- Men's Sub-County: Zones A, B, C and D.
- Women's Regional and Women's County (branch-wide placeholders).
- Youth League (branch-wide placeholder).

For an existing database created by the earlier scaffold, startup safely adds missing County and Sub-County zone rows. An unused `To be confirmed` placeholder can be relabelled Zone A; a placeholder already connected to clubs or matches is retained to avoid silently moving existing records.

**These are configurable proposed placeholders, not verified official FKF Nairobi East boundaries or registrations.** Confirm the official zone names, geographical boundaries, clubs and competition arrangements with authorised branch officials before publication. No fixtures, scores or club affiliations are fabricated.

## Live match workflow

1. Create competitions and register clubs.
2. Add clubs to competitions using `POST /api/competitions/{competition_id}/clubs/{club_id}`.
3. Register players in the Squads tab.
4. Create fixtures and select the appropriate competition and teams.
5. Select a match in the Match Centre and record events as officials confirm them.
6. A Goal event increments the selected team's score. A Half-time event sets the status to `Half-time`; Full-time sets it to `Played`.
7. League tables recalculate from matches marked `Played`; player rankings use recorded match events.

If a goal event is deleted, the score is deliberately not decremented automatically. Review and correct the score using the fixture edit form to avoid accidentally changing a manually corrected score.

## Important limitations before a public/official launch

This is an enhanced development release, not a completed production football platform. The following still require implementation and/or verification:
- Multiple user roles and accounts (branch administrator, competition secretary, referee and club manager); this release currently has one administrator role.
- Full audit history, password change/reset flow, login rate limiting and account recovery.
- Player photo uploads, transfer workflow, registration approvals and detailed player appearances.
- Match-event editing/reversal, independent result verification and referee match-report submission.
- Expanded statistical capture (shots, possession, corners, saves, fouls and offsides) where reliable match officials' data is available.
- Notifications (email/SMS/push), venue map management, supporter features and historical season import.
- Database migrations for future schema changes, automated backups and restore testing.
- Production deployment, HTTPS, monitoring, secure object storage for media and load/security testing.
- External live-data feed integration, if an authorised reliable API is made available. The system's current live updates are driven by data entered into this platform.

Before production:
1. Back up `backend/nairobi_east.db` (or your configured database) and the `backend/uploads` directory.
2. Set a unique long `SECRET_KEY`, unique `ADMIN_PASSWORD`, `APP_ENV=production`, PostgreSQL `DATABASE_URL`, and a strict `CORS_ORIGINS` allowlist.
3. The application refuses production startup if the development secret or default password is still configured.
4. Obtain written permission before using FKF branding or representing the website as an official branch publication.
5. Verify competition rules, promotion/relegation, zone boundaries, registered clubs, fixtures and results with authorised officials.

## API overview

- `GET /api/health`
- `POST /api/auth/login`
- `GET/POST /api/competitions`; `PUT/DELETE /api/competitions/{id}`
- `GET/POST /api/clubs`; `PUT/DELETE /api/clubs/{id}`; `POST /api/clubs/{id}/badge`
- `POST/DELETE /api/competitions/{competition_id}/clubs/{club_id}`
- `GET/POST/PUT/DELETE /api/players`
- `GET/POST /api/matches`; `PUT/DELETE /api/matches/{id}`
- `GET/POST /api/matches/{id}/events`; `DELETE /api/matches/{id}/events/{event_id}`
- `GET /api/standings/{competition_id}`
- `GET /api/statistics/players`
- `GET/POST /api/news`; `PUT/DELETE /api/news/{id}`
- `GET /api/dashboard` (administrator)
- `WS /ws/live`
