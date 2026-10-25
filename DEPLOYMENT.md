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

Phase 2 account recovery uses provider-neutral SMTP. Before an account-enabled production startup, select a transactional email provider; verify the sender and authenticate Radar's sending domain with the provider-required SPF/DKIM records; and publish an appropriate DMARC policy. Then configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_STARTTLS`, `EMAIL_FROM`, and a stable HTTPS `PUBLIC_BASE_URL` in Railway Variables. The current mailer uses authenticated SMTP with STARTTLS; select a provider/port that supports STARTTLS (implicit-TLS-only SMTP is not currently supported). SMTP delivers the message; `PUBLIC_BASE_URL` only sets the host used inside action links. Test verification, recovery, and email-change messages at Gmail and Outlook, including inbox/spam placement and action-link completion on desktop and phone. The application refuses production startup if these account-email settings are incomplete. In development without SMTP, no message is sent; the action link is printed to the app server console. The local Gmail app password and Dev Tunnel URL are QA-only, not production settings.

If email deliverability is not ready, a public-only launch with sign-up/login switched off is a possible fallback, but it is **not supported by the current code**: there is no account-off feature flag and production startup still requires SMTP settings. Before using this path, implement and test an explicit mode that permits public browsing and the Checker while disabling registration, login, and every account-required contribution route. Do not bypass the production startup checks or expose contribution endpoints without account protection.

Password-reset and email-action URLs contain short-lived bearer tokens in their query strings. The start command above disables Uvicorn access logs; also ensure any proxy or host logs do not retain the full query string for these account routes.

Railway's default PostgreSQL service is a single node. Configure automated backups and perform a restore check before treating it as production-ready; high availability is a separate option.

## Production configuration

1. Choose the host and domain. Configure HTTPS there.
2. Set `APP_ENV=production`.
3. Set a unique `SECRET_KEY` of at least 32 characters. Rotate the development key before launch; existing signed admin/user sessions and CSRF tokens will then expire.
4. Set `DATABASE_URL` to the provider's PostgreSQL connection string. The app accepts `postgres://` and `postgresql://` and normalizes them to asyncpg.
5. Set `ADMIN_URL_PREFIX`, `SESSION_LIFETIME_HOURS`, and `USER_SESSION_LIFETIME_HOURS` as needed; keep `.env` and secrets out of Git.
6. **For an account-enabled launch:** authenticate the sending domain (SPF/DKIM and an appropriate DMARC policy), then configure SMTP settings, `EMAIL_FROM`, and the stable HTTPS `PUBLIC_BASE_URL` for recovery and email-change links. Never commit SMTP credentials. A public-only launch without email is not supported until the account-off feature flag described above is implemented and tested.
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
- Verify public pages, admin login/CSRF and the manual review inbox/handoff. Confirm admin hardening (secure session cookies, CSRF, login throttling, no public Admin link) and the mobile admin navigation on staging.
- Verify the Terms, Privacy and corrections/disputes pages, contact details, and the selected email-provider disclosure before enabling account email.
- **If launching with accounts enabled:** verify `/feedback` for all three kinds, registration, login/logout, password recovery, email change/verification, admin account disable/restore, and that all contribution endpoints reject signed-out requests but accept signed-in, unverified accounts. Verify sender-domain SPF/DKIM and the published DMARC policy. Send verification, recovery, and email-change messages to Gmail and Outlook; check inbox and spam placement and complete action links over HTTPS on desktop and phone.
- **If launching public-only because email is not ready:** use this path only after the account-off feature flag is implemented and tested. Confirm public browsing and the Checker work, registration/login and account-required contribution routes are disabled, no contribution endpoint accepts unauthenticated writes, admin protection remains intact, and production startup works without account-email settings in this explicit mode. Enable accounts only after the sender-domain and inbox-placement checks above pass.
- Repeat the SSRF checks against the deployed environment.
- Verify Railway's trusted proxy header/client IP behavior, HTTPS, custom error handling, logs, and monitoring.
- Keep seed/test data and accounts through development and pre-deployment validation. At deployment cutover only, after a backup and final checks, remove the agreed test/demo accounts and records from the production dataset. Do not delete local SQLite or QA/test data early.

Public submissions are stored for manual review. They do not trigger email notifications or automatic publication.
