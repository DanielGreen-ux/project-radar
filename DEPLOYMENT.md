# Deployment readiness

Radar's application code is prepared for production, but a hosting provider, domain, and production database still need to be configured. Do not treat this checklist as confirmation that a live deployment has happened.

## Build the production stylesheet

Node 20 (see `.nvmrc`; Node 18+ is supported) is a build-time dependency only. The Python app serves the committed CSS file and does not need Node at runtime.

```sh
npm ci
npm run build:css
```

This writes `app/static/css/app.css`. Commit that generated file along with changes to templates, JavaScript, `tailwind.config.js`, or `app/static/css/input.css` so the deployed app serves the same stylesheet that was tested. There is no Tailwind CDN/runtime script.

The Inter typeface is still requested from Google Fonts; that remaining external request is disclosed in the Privacy page.

## Production configuration

1. Choose the host and domain. Configure HTTPS there.
2. Set `APP_ENV=production`.
3. Set a unique `SECRET_KEY` of at least 32 characters. Rotate the development key before launch; existing signed admin sessions and CSRF tokens will then expire.
4. Set `DATABASE_URL` to the provider's PostgreSQL connection string. The app accepts `postgres://` and `postgresql://` and normalizes them to asyncpg.
5. Set `ADMIN_URL_PREFIX` and `SESSION_LIFETIME_HOURS` as needed; keep `.env` and secrets out of Git.
6. Install Python dependencies and apply the schema before starting the app:

```sh
python -m pip install -r requirements.txt
alembic upgrade head
```

Production refuses SQLite and refuses to serve a database without an Alembic revision.

## Proxy and rate-limit caution

The Checker, admin login, reports, and public submissions use in-memory per-process rate limits. Run a single app worker initially. Add Redis before using multiple workers or horizontal scaling.

Only enable proxy-header handling with the trusted proxy addresses documented by the selected host. Do not trust arbitrary `X-Forwarded-For` values; otherwise client IP logging and IP-based limits can be spoofed.

## Go-live verification

- Confirm the production database is backed up and a restore has been tested.
- Check the current Alembic revision and confirm the app starts in production mode.
- Verify public pages, `/feedback` for all three kinds, admin login/CSRF, the inbox, and the manual suggestion-to-draft handoff.
- Repeat the SSRF checks against the deployed environment.
- Confirm HTTPS, custom error handling, logs, and monitoring.
- Keep seed and test data during development and pre-deployment validation. Any agreed removal or relabelling of demonstration data is a deployment-cutover task only; back it up first. Do not clean it up early.

Public submissions are stored for manual review. They do not trigger email notifications or automatic publication.
