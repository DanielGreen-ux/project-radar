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

## Railway first deployment

Use the Railway dashboard to connect the private GitHub repository on `main`, add a PostgreSQL service in the same project, and reference that service's private `DATABASE_URL` from the app service. Do not expose the database publicly for the app to connect.

Set these app-service deployment values:

- **Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Pre-deploy command:** `alembic upgrade head`
- **Healthcheck path:** `/health`
- **Serverless/sleep:** off, so the web service remains warm between visits.
- **Workers/replicas:** one initially; the current in-memory rate limiters are per process. Add Redis before scaling horizontally.

Set `APP_ENV=production`, a unique `SECRET_KEY` of at least 32 characters, and `DATABASE_URL` using Railway's variable reference to the Postgres service. Keep secrets in Railway Variables, never in Git. The production client-IP helper reads Railway's `X-Real-IP` header and does not trust arbitrary `X-Forwarded-For` values. Use the generated Railway domain for the first smoke tests; attach a custom domain after the app and database pass validation.

Railway's default PostgreSQL service is a single node. Configure automated backups and perform a restore check before treating it as production-ready; high availability is a separate option.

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
