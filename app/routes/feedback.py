"""The public feedback form.

One form, three intents (feedback / correction or dispute / opportunity
suggestion) chosen by a `kind` query parameter so the links elsewhere on the
site can land on the right wording. Nothing submitted here is published: it
all goes to the admin console.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.templates_config import templates
from app.config import settings
from app.database import get_session
from app.models import Submission, SubmissionKind, Opportunity
from app.services.user_auth import get_request_user
from app.services.account_dependencies import ACCOUNTS_DISABLED_DETAIL
from app.services.csrf import validate_csrf_token, CSRF_FORM_FIELD
from app.services.reports import hash_ip, client_ip
from app.services.submissions import (
    SubmissionError,
    clean_text,
    clean_url,
    validate_email,
    check_rate_limit,
    check_duplicate,
    find_listing_by_url,
    describe_kind,
    MIN_BODY,
    MAX_BODY,
)

router = APIRouter()

VALID_KINDS = {k.value for k in SubmissionKind}


def _coerce_kind(raw: str | None) -> SubmissionKind:
    value = (raw or "").strip().lower()
    if value in VALID_KINDS:
        return SubmissionKind(value)
    return SubmissionKind.FEEDBACK


def _render(request: Request, kind: SubmissionKind, status_code: int = 200, **extra):
    return templates.TemplateResponse(
        "feedback.html",
        {
            "request": request,
            "kind": kind,
            "kind_label": describe_kind(kind),
            "min_body": MIN_BODY,
            "max_body": MAX_BODY,
            "auth_required": get_request_user(request) is None,
            "auth_next": request.url.path + ("?" + request.url.query if request.url.query else ""),
            **extra,
        },
        status_code=status_code,
    )


@router.get("/feedback", response_class=HTMLResponse)
async def feedback_form(
    request: Request,
    kind: str | None = None,
    report: int | None = None,
    opportunity: str | None = None,
):
    submission_kind = _coerce_kind(kind)

    # Pre-fill what we already know, so the sender does not retype it.
    related_report_id = report
    opportunity_url = (opportunity or "").strip()

    prefill_subject = ""
    if related_report_id:
        prefill_subject = f"Dispute about report #{related_report_id}"
    elif opportunity_url:
        prefill_subject = f"Correction for {opportunity_url}"

    return _render(
        request,
        submission_kind,
        related_report_id=related_report_id,
        opportunity_url=opportunity_url,
        values={"subject": prefill_subject},
        error=None,
        sent=False,
    )


@router.post("/feedback", response_class=HTMLResponse)
async def feedback_submit(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    if not settings.accounts_enabled:
        raise HTTPException(status_code=503, detail=ACCOUNTS_DISABLED_DETAIL)

    form = await request.form()
    user = get_request_user(request)
    submission_kind = _coerce_kind(form.get("kind"))

    # Every field is echoed back on error: retyping a long message because of a
    # typo in the email address is the fastest way to lose a submission.
    values = {
        "subject": (form.get("subject") or "").strip(),
        "body": (form.get("body") or "").strip(),
        "contact_email": (form.get("contact_email") or "").strip(),
        "opportunity_url": (form.get("opportunity_url") or "").strip(),
        "proposed_name": (form.get("proposed_name") or "").strip(),
        "proposed_url": (form.get("proposed_url") or "").strip(),
    }

    def fail(message: str, status_code: int = 400):
        return _render(
            request,
            submission_kind,
            related_report_id=form.get("related_report_id") or None,
            opportunity_url=values["opportunity_url"],
            values=values,
            error=message,
            sent=False,
            status_code=status_code,
        )

    if not user:
        return fail("Sign in or create an account before sending a contribution.", status_code=401)

    token = form.get(CSRF_FORM_FIELD) or ""
    if not validate_csrf_token(token, request.state.csrf_nonce):
        return fail("Your session expired. Please try again.", status_code=403)

    # Honeypot: a field no human sees and no human fills. Bots fill everything.
    if (form.get("website") or "").strip():
        return fail("Something went wrong with that submission.", status_code=400)

    try:
        body = clean_text(values["body"])
        if len(body) < MIN_BODY:
            raise SubmissionError(
                f"Please give us a little more detail — at least {MIN_BODY} characters."
            )
        email = validate_email(values["contact_email"])
        subject = clean_text(values["subject"], limit=200) or None

        proposed_url = ""
        if submission_kind is SubmissionKind.OPPORTUNITY:
            proposed_url = clean_url(values["proposed_url"])
            if not values["proposed_name"]:
                raise SubmissionError("What is the opportunity called?")
            if not proposed_url:
                raise SubmissionError("Where does this opportunity live? A link is required.")
        elif submission_kind is SubmissionKind.DISPUTE:
            opportunity_url = clean_url(values["opportunity_url"])
            if not opportunity_url and not form.get("related_report_id"):
                raise SubmissionError(
                    "Which listing or report is this about? A link helps us find it."
                )

        ip_hash = hash_ip(client_ip(request))
        # Duplicate first: "you already sent this" is more useful than "slow down".
        await check_duplicate(session, ip_hash, body)
        await check_rate_limit(session, ip_hash, user.id)

        # Suggesting something already listed is the commonest wasted message.
        if submission_kind is SubmissionKind.OPPORTUNITY:
            existing = await find_listing_by_url(session, proposed_url)
            if existing is not None:
                raise SubmissionError(
                    f"Radar already lists this as “{existing.name}”. "
                    "If something about that listing is wrong, send a correction instead."
                )

        submission = Submission(
            user_id=user.id,
            kind=submission_kind,
            subject=subject,
            body=body,
            contact_email=email or None,
            opportunity_url=(clean_url(values["opportunity_url"]) or None)
            if submission_kind is SubmissionKind.DISPUTE
            else None,
            related_report_id=int(form["related_report_id"])
            if (form.get("related_report_id") or "").isdigit()
            else None,
            proposed_name=values["proposed_name"] or None
            if submission_kind is SubmissionKind.OPPORTUNITY
            else None,
            proposed_url=proposed_url or None,
            ip_hash=ip_hash,
            user_agent=(request.headers.get("user-agent", "") or "")[:500],
        )
        session.add(submission)
        await session.commit()
        await session.refresh(submission)

    except SubmissionError as exc:
        return fail(str(exc))
    except Exception:
        await session.rollback()
        return fail(
            "Something went wrong on our side and your message was not saved. "
            "Please try again, or email us directly.",
            status_code=500,
        )

    return _render(
        request,
        submission_kind,
        related_report_id=None,
        opportunity_url="",
        values={},
        error=None,
        sent=True,
        reference=submission.id,
    )


@router.get("/feedback/sent", response_class=HTMLResponse)
async def feedback_sent(request: Request):
    if not settings.accounts_enabled:
        raise HTTPException(status_code=503, detail=ACCOUNTS_DISABLED_DETAIL)
    return _render(
        request,
        SubmissionKind.FEEDBACK,
        related_report_id=None,
        opportunity_url="",
        values={},
        error=None,
        sent=True,
    )
