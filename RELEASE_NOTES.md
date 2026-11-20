# Release 2.0.0 — Development update

## Added
- Admin edit/delete workflows for competitions, clubs, squads/players, fixtures and news.
- Club badge uploads with file type and size checks.
- Competition entry management (assign/remove clubs from a league).
- Player registration with shirt number, position, season and registration status.
- Match event recording and score/status updates.
- WebSocket event broadcasting and 15-second public data refresh fallback.
- Public squad display and player statistics table.
- Men's County and Men's Sub-County Zone A–D setup for new and existing databases.
- Production startup guard against the development JWT secret and default admin password.

## Verified in the development workspace
- Python backend files pass `py_compile`.
- SQLAlchemy creates all eight expected tables, including `players` and `match_events`.
- FastAPI route smoke tests passed for health, competition seeding, login flow, club/player creation, match event score updates, full-time status, player statistics and standings. The offline test harness used test-only stubs for missing `passlib` and `python-jose`; it did not validate the actual installed cryptography packages.
- Frontend JSX transpilation reported zero syntax diagnostics using the installed TypeScript transpiler.

## Not verified
- Full Vite production build: npm dependency installation could not complete in the offline development workspace.
- End-to-end browser behaviour on the user's Windows laptop.
- Production deployment, PostgreSQL migration/restore, external data provider integration or FKF authorisation.
