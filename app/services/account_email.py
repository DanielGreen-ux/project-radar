"""Small provider-neutral SMTP mailer for account recovery and email changes."""
import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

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


async def send_account_email(to_address: str, subject: str, text_body: str) -> None:
    """Send email through configured SMTP, or log a local-only dev preview.

    The development preview deliberately includes action links so recovery can
    be tested without an external mail provider. Production startup refuses to
    run without SMTP and PUBLIC_BASE_URL configuration.
    """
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
