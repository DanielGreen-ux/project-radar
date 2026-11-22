"""Small provider-neutral SMTP mailer for account recovery and email changes."""
import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx
from app.config import settings

logger = logging.getLogger(__name__)


def _send_smtp(to_address: str, subject: str, text_body: str) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from
    message["To"] = to_address
    if settings.email_reply_to.strip():
        message["Reply-To"] = settings.email_reply_to.strip()
    message.set_content(text_body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
        server.ehlo()
        if settings.smtp_starttls:
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
        server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)


async def _send_brevo_api(to_address: str, subject: str, text_body: str) -> None:
    """Send one transactional message over Brevo's HTTPS API (port 443).

    Same inputs as the SMTP path: the caller has already built the subject and
    body. Raises on any non-2xx so the route handlers keep showing their
    "we could not send that right now" message rather than a stack trace.
    """
    payload = {
        "sender": _parse_sender(settings.email_from),
        "to": [{"email": to_address}],
        "subject": subject,
        "textContent": text_body,
    }
    # getattr: this file must not hard-depend on the separate EMAIL_REPLY_TO
    # patch having been applied first.
    reply_to = getattr(settings, "email_reply_to", "").strip()
    if reply_to:
        payload["replyTo"] = {"email": reply_to}
    headers = {
        "api-key": settings.brevo_api_key.strip(),
        "content-type": "application/json",
        "accept": "application/json",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            "https://api.brevo.com/v3/smtp/email", json=payload, headers=headers
        )
    if response.status_code >= 400:
        # Truncate: the body can echo the recipient address.
        raise RuntimeError(
            f"Brevo API rejected the message ({response.status_code}): "
            f"{response.text[:300]}"
        )


def _parse_sender(value: str) -> dict:
    """Turn 'Radar <no-reply@example.com>' into Brevo's sender object."""
    from email.utils import parseaddr

    name, address = parseaddr(value)
    sender = {"email": address or value.strip()}
    if name:
        sender["name"] = name
    return sender


async def send_account_email(to_address: str, subject: str, text_body: str) -> None:
    """Send email through configured SMTP, or log a local-only dev preview.

    The development preview deliberately includes action links so recovery can
    be tested without an external mail provider. Production startup refuses to
    run without SMTP and PUBLIC_BASE_URL configuration.
    """
    if settings.email_provider.strip().lower() == "brevo":
        if not settings.brevo_api_key.strip():
            raise RuntimeError(
                "EMAIL_PROVIDER=brevo requires BREVO_API_KEY to be set."
            )
        await _send_brevo_api(to_address, subject, text_body)
        return

    if not settings.smtp_host:
        if settings.is_production:
            raise RuntimeError("SMTP is not configured for account email.")
        logger.warning(
            "DEVELOPMENT ONLY — no email was sent. Account email to %s\nSubject: %s\n\n%s",
            to_address,
            subject,
            text_body,
        )
        return

    await asyncio.to_thread(_send_smtp, to_address, subject, text_body)
