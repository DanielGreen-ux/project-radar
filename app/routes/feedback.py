"""The public feedback form.

One form handles feedback, correction/dispute requests, and opportunity
suggestions. During public-only mode, opportunity suggestions and correction
requests are accepted anonymously and stored for human review. General feedback
remains account-dependent. Nothing submitted here is published or changes a
listing/report automatically.
"""

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.templates_config import templates
from app.services.opportunity_visibility import public_opportunity_clause
from app.config import settings
from app.database import get_session
from app.models import (
    CommunityReport,
    Opportunity,
    Submission,
    SubmissionAttachment,
    SubmissionKind,
)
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
from app.services.moderation_audit import record_initial_platform_correction_request
from app.services.image_pipeline import (
    MAX_INPUT_BYTES,
    ImageRejected,
    ProcessedImage,
    process_image,
)
from app.services.image_store import StorageError, delete_image, make_key, put_image

router = APIRouter()

VALID_KINDS = {k.value for k in SubmissionKind}


def _coerce_kind(raw: str | None) -> SubmissionKind:
    value = (raw or "").strip().lower()
    if value in VALID_KINDS:
        return SubmissionKind(value)
    return SubmissionKind.FEEDBACK


def _public_without_account(kind: SubmissionKind) -> bool:
    """Whether this kind may be submitted anonymously in the current mode.

    Disputes remain public in either account mode. Opportunity suggestions are
    public only in public-only mode; when accounts are enabled, their existing
    sign-in requirement remains in force.
    """
    return kind is SubmissionKind.DISPUTE or (
        kind is SubmissionKind.OPPORTUNITY and not settings.accounts_enabled
    )


def _positive_form_id(raw: str | None, label: str) -> int | None:
    candidate = (raw or "").strip()
    if not candidate:
        return None
    if not candidate.isdecimal() or int(candidate) <= 0:
        raise SubmissionError(f"Choose a valid {label}.")
    return int(candidate)


async def _read_optional_image(form) -> ProcessedImage | None:
    """Read and sanitise the optional preview image.

    The file part is optional, so an empty input is not an error. Everything the
    submitter sends is re-encoded by ``process_image`` before it goes anywhere
    near storage: that strips metadata and makes a disguised file useless.
    """
    upload = form.get("image")
    if upload is None or not getattr(upload, "filename", ""):
        return None

    try:
        # Read one byte past the ceiling so the pipeline can reject the size
        # rather than us buffering an arbitrarily large upload first.
        raw = await upload.read(MAX_INPUT_BYTES + 1)
    except Exception:
        raise SubmissionError(
            "That image could not be read. Try again, or send the suggestion without it."
        ) from None

    try:
        return process_image(raw)
    except ImageRejected as exc:
        raise SubmissionError(str(exc)) from None


async def _opportunity_choices(session: AsyncSession) -> list[Opportunity]:
    result = await session.execute(
        select(Opportunity)
        .where(public_opportunity_clause(Opportunity.id))
        .order_by(Opportunity.name)
    )
    return result.scalars().all()


async def _public_opportunity_by_id(session: AsyncSession, opportunity_id: int) -> Opportunity | None:
    result = await session.execute(
        select(Opportunity)
        .where(Opportunity.id == opportunity_id)
        .where(public_opportunity_clause(Opportunity.id))
    )
    return result.scalars().first()


def _render(request: Request, kind: SubmissionKind, status_code: int = 200, **extra):
    return templates.TemplateResponse(
        "feedback.html",
        {
            "request": request,
            "kind": kind,
            "kind_label": describe_kind(kind),
            "min_body": MIN_BODY,
            "max_body": MAX_BODY,
            "auth_required": (
                get_request_user(request) is None
                and not _public_without_account(kind)
            ),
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
    opportunity_id: int | None = None,
    opportunity: str | None = None,
    session: AsyncSession = Depends(get_session),
):
    submission_kind = _coerce_kind(kind)
    related_report_id = None
    related_opportunity_id = None
    selected_opportunity = None
    opportunities: list[Opportunity] = []
    opportunity_url = (opportunity or "").strip()

    if submission_kind is SubmissionKind.DISPUTE:
        if report is not None:
            report_row = await session.get(CommunityReport, report)
            if report_row is None:
                raise HTTPException(status_code=404, detail="Community report not found")
            if opportunity_id is not None and opportunity_id != report_row.opportunity_id:
                raise HTTPException(
                    status_code=400,
                    detail="The selected report does not belong to that listing.",
                )
            related_report_id = report_row.id
            related_opportunity_id = report_row.opportunity_id
        else:
            related_opportunity_id = opportunity_id

        opportunities = await _opportunity_choices(session)
        if related_opportunity_id is not None:
            selected_opportunity = await _public_opportunity_by_id(session, related_opportunity_id)
            if selected_opportunity is None:
                raise HTTPException(status_code=404, detail="Opportunity not found")
            if not opportunity_url:
                opportunity_url = selected_opportunity.official_url or ""
        elif opportunity_url:
            # Keep old URL-prefilled links useful when the URL exactly identifies
            # one of Radar's stored listing URLs; the submitted ID is still checked
            # again on POST.
            try:
                normalized_url = clean_url(opportunity_url).rstrip("/").casefold()
            except SubmissionError:
                normalized_url = ""
            if normalized_url:
                selected_opportunity = next(
                    (
                        item
                        for item in opportunities
                        if (item.official_url or "").rstrip("/").casefold() == normalized_url
                    ),
                    None,
                )
                if selected_opportunity is not None:
                    related_opportunity_id = selected_opportunity.id

    if related_report_id is not None:
        prefill_subject = f"Review request about community report #{related_report_id}"
    elif selected_opportunity is not None:
        prefill_subject = f"Correction request for {selected_opportunity.name}"
    elif opportunity_url:
        prefill_subject = f"Correction request about {opportunity_url}"
    else:
        prefill_subject = ""

    return _render(
        request,
        submission_kind,
        related_report_id=related_report_id,
        related_opportunity_id=related_opportunity_id,
        selected_opportunity=selected_opportunity,
        opportunities=opportunities,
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
    form = await request.form()
    user = get_request_user(request)
    submission_kind = _coerce_kind(form.get("kind"))

    # Public-only mode permits anonymous opportunity suggestions and the
    # existing public correction/dispute intake. General feedback remains paused.
    if not settings.accounts_enabled and not _public_without_account(submission_kind):
        raise HTTPException(status_code=503, detail=ACCOUNTS_DISABLED_DETAIL)

    opportunities = (
        await _opportunity_choices(session)
        if submission_kind is SubmissionKind.DISPUTE
        else []
    )
    related_report_id = None
    related_opportunity_id = None
    selected_opportunity = None
    opportunity_url = (form.get("opportunity_url") or "").strip()

    # Every field is echoed back on error: retyping a long message because of a
    # typo in the email address is the fastest way to lose a submission.
    values = {
        "subject": (form.get("subject") or "").strip(),
        "body": (form.get("body") or "").strip(),
        "contact_email": (form.get("contact_email") or "").strip(),
        "opportunity_url": opportunity_url,
        "proposed_name": (form.get("proposed_name") or "").strip(),
        "proposed_url": (form.get("proposed_url") or "").strip(),
    }

    def fail(message: str, status_code: int = 400):
        return _render(
            request,
            submission_kind,
            related_report_id=related_report_id,
            related_opportunity_id=related_opportunity_id,
            selected_opportunity=selected_opportunity,
            opportunities=opportunities,
            opportunity_url=opportunity_url,
            values=values,
            error=message,
            sent=False,
            status_code=status_code,
        )

    if not user and not _public_without_account(submission_kind):
        return fail("Sign in or create an account before sending a contribution.", status_code=401)

    token = form.get(CSRF_FORM_FIELD) or ""
    if not validate_csrf_token(token, request.state.csrf_nonce):
        return fail("Your session expired. Please try again.", status_code=403)

    # Honeypot: a field no human sees and no human fills. Bots fill everything.
    if (form.get("website") or "").strip():
        return fail("Something went wrong with that submission.", status_code=400)

    # Set only when an image was accepted and stored, so a later failure can
    # remove the orphaned object instead of leaving it paid for and unused.
    stored_image_key: str | None = None
    processed_image: ProcessedImage | None = None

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
            # Suggestions may carry one preview image. It is sanitised here so a
            # bad file fails before anything is written to the database.
            processed_image = await _read_optional_image(form)
        elif submission_kind is SubmissionKind.DISPUTE:
            related_report_id = _positive_form_id(
                form.get("related_report_id"), "community report"
            )
            submitted_opportunity_id = _positive_form_id(
                form.get("related_opportunity_id"), "Radar listing"
            )
            if related_report_id is not None:
                report_row = await session.get(CommunityReport, related_report_id)
                if report_row is None:
                    raise SubmissionError("That community report could not be found.")
                related_opportunity_id = report_row.opportunity_id
                if (
                    submitted_opportunity_id is not None
                    and submitted_opportunity_id != related_opportunity_id
                ):
                    raise SubmissionError("The selected listing does not match that report.")
            else:
                related_opportunity_id = submitted_opportunity_id

            if related_opportunity_id is None and values["opportunity_url"]:
                candidate_url = clean_url(values["opportunity_url"])
                related_opportunity_id = next(
                    (
                        item.id
                        for item in opportunities
                        if (item.official_url or "").rstrip("/").casefold()
                        == candidate_url.rstrip("/").casefold()
                    ),
                    None,
                )

            if related_opportunity_id is None:
                raise SubmissionError("Choose the Radar listing this request is about.")
            selected_opportunity = await _public_opportunity_by_id(session, related_opportunity_id)
            if selected_opportunity is None:
                raise SubmissionError("That Radar listing could not be found. Please choose it again.")

            # A report request is always linked to the report's own listing,
            # regardless of the hidden form value supplied by the browser.
            if related_report_id is not None and selected_opportunity.id != related_opportunity_id:
                raise SubmissionError("The selected listing does not match that report.")

            opportunity_url = clean_url(values["opportunity_url"]) or ""

        ip_hash = hash_ip(client_ip(request))
        # Duplicate first: "you already sent this" is more useful than "slow down".
        await check_duplicate(session, ip_hash, body)
        await check_rate_limit(session, ip_hash, user.id if user else None)

        # Suggesting something already listed is the commonest wasted message.
        if submission_kind is SubmissionKind.OPPORTUNITY:
            existing = await find_listing_by_url(session, proposed_url)
            if existing is not None:
                raise SubmissionError(
                    f"Radar already lists this as “{existing.name}”. "
                    "If something about that listing is wrong, send a correction instead."
                )

        submission = Submission(
            user_id=user.id if user else None,
            kind=submission_kind,
            subject=subject,
            body=body,
            contact_email=email or None,
            opportunity_url=opportunity_url or None
            if submission_kind is SubmissionKind.DISPUTE
            else None,
            related_opportunity_id=related_opportunity_id
            if submission_kind is SubmissionKind.DISPUTE
            else None,
            related_report_id=related_report_id
            if submission_kind is SubmissionKind.DISPUTE
            else None,
            proposed_name=values["proposed_name"] or None
            if submission_kind is SubmissionKind.OPPORTUNITY
            else None,
            proposed_url=proposed_url or None,
            ip_hash=ip_hash,
            user_agent=(request.headers.get("user-agent", "") or "")[:500],
        )
        session.add(submission)
        await session.flush()
        if processed_image is not None:
            stored_image_key = make_key(uuid4().hex)
            await put_image(stored_image_key, processed_image.data)
            session.add(
                SubmissionAttachment(
                    submission_id=submission.id,
                    object_key=stored_image_key,
                    mime=processed_image.mime,
                    byte_size=len(processed_image.data),
                    width=processed_image.width,
                    height=processed_image.height,
                    sha256=processed_image.sha256,
                )
            )
        if submission_kind is SubmissionKind.DISPUTE:
            actor = f"public:account:{user.id}" if user else "public:anonymous"
            record_initial_platform_correction_request(session, submission, actor=actor)
        await session.commit()
        await session.refresh(submission)

    except SubmissionError as exc:
        return fail(str(exc))
    except StorageError:
        await session.rollback()
        return fail(
            "Your message was not saved because the image could not be stored. "
            "Send it again without the image, and mention that an image was attached.",
            status_code=500,
        )
    except Exception:
        await session.rollback()
        if stored_image_key is not None:
            try:
                await delete_image(stored_image_key)
            except StorageError:
                pass
        return fail(
            "Something went wrong on our side and your message was not saved. "
            "Please try again later; the request form does not rely on email.",
            status_code=500,
        )

    return _render(
        request,
        submission_kind,
        related_report_id=None,
        related_opportunity_id=None,
        selected_opportunity=None,
        opportunities=opportunities,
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
        related_opportunity_id=None,
        selected_opportunity=None,
        opportunities=[],
        opportunity_url="",
        values={},
        error=None,
        sent=True,
    )
