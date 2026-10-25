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

## Existing local database after a schema update

Development startup applies the Alembic migrations. Before the first restart after pulling a schema-changing update, stop the app, make a backup copy of the local database, and confirm `.env` points to that database. You can apply the migration manually from the repository root, or restart the development app to apply it automatically:

```sh
python -m alembic upgrade head
```

The Phase 2 migrations tolerate compatible tables that an older development startup may already have created. They add missing account links without replacing contribution rows; legacy rows remain unclaimed. This is a schema migration, not a test-data cleanup.

## Railway first deployment

Use the Railway dashboard to connect the private GitHub repository on `main`, add a PostgreSQL service in the same project, and reference that service's private `DATABASE_URL` from the app service. Do not expose the database publicly for the app to connect.

Set these app-service deployment values:

- **Start command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-access-log`
- **Pre-deploy command:** `alembic upgrade head`
- **Healthcheck path:** `/health`
- **Serverless/sleep:** off, so the web service remains warm between visits.
- **Workers/replicas:** one initially; the current in-memory rate limiters are per process. Add Redis before scaling horizontally.

Set `APP_ENV=production`, a unique `SECRET_KEY` of at least 32 characters, and `DATABASE_URL` using Railway's variable reference to the Postgres service. Keep secrets in Railway Variables, never in Git. The production client-IP helper reads Railway's `X-Real-IP` header and does not trust arbitrary `X-Forwarded-For` values. Use the generated Railway domain for the first smoke tests; attach a custom domain after the app and database pass validation.

Phase 2 account recovery uses provider-neutral SMTP. Before production startup, select a transactional email provider and verify the sender domain, then configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS`, `EMAIL_FROM`, and `PUBLIC_BASE_URL` in Railway Variables. The current mailer uses authenticated SMTP with STARTTLS; select a provider/port that supports STARTTLS (implicit-TLS-only SMTP is not currently supported). SMTP delivers the message; `PUBLIC_BASE_URL` only sets the host used inside action links. The application refuses production startup if these account-email settings are incomplete. In development without SMTP, no message is sent; the action link is printed to the app server console.

Password-reset and email-action URLs contain short-lived bearer tokens in their query strings. The start command above disables Uvicorn access logs; also ensure any proxy or host logs do not retain the full query string for these account routes.

Railway's default PostgreSQL service is a single node. Configure automated backups and perform a restore check before treating it as production-ready; high availability is a separate option.

## Production configuration

1. Choose the host and domain. Configure HTTPS there.
2. Set `APP_ENV=production`.
3. Set a unique `SECRET_KEY` of at least 32 characters. Rotate the development key before launch; existing signed admin/user sessions and CSRF tokens will then expire.
4. Set `DATABASE_URL` to the provider's PostgreSQL connection string. The app accepts `postgres://` and `postgresql://` and normalizes them to asyncpg.
5. Set `ADMIN_URL_PREFIX`, `SESSION_LIFETIME_HOURS`, and `USER_SESSION_LIFETIME_HOURS` as needed; keep `.env` and secrets out of Git.
6. Configure SMTP settings, `EMAIL_FROM`, and the stable HTTPS `PUBLIC_BASE_URL` for recovery and email-change links. Never commit SMTP credentials.
7. Install Python dependencies and apply the schema before starting the app:

```sh
python -m pip install -r requirements.txt
alembic upgrade head
```

Production refuses SQLite and refuses to serve a database without an Alembic revision.

## Proxy and rate-limit caution

The Checker, admin login, ordinary-user login/registration/recovery, and request throttles use in-memory per-process rate limits. Contribution volume is additionally limited per account in the database. Run a single app worker initially; add Redis before relying on these in-memory limits across multiple workers or horizontal scaling.

Only enable proxy-header handling with the trusted proxy addresses documented by the selected host. Do not trust arbitrary `X-Forwarded-For` values; otherwise client IP logging and IP-based limits can be spoofed.

## Go-live verification

- Confirm the production database is backed up and a restore has been tested.
- Check the current Alembic revision and confirm the app starts in production mode.
- Verify public pages, `/feedback` for all three kinds, admin login/CSRF, the inbox, and the manual suggestion-to-draft handoff.
- Verify account registration, login/logout, password recovery, email change/verification, admin account disable/restore, and that all contribution endpoints reject signed-out requests but accept signed-in, unverified accounts.
- Repeat the SSRF checks against the deployed environment.
- Confirm HTTPS, custom error handling, logs, and monitoring.
- Keep seed and test data during development and pre-deployment validation. Any agreed removal or relabelling of demonstration data is a deployment-cutover task only; back it up first. Do not clean it up early.

Public submissions are stored for manual review. They do not trigger email notifications or automatic publication.
