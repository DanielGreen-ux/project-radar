"""Apply the in-place edits for the in-app notifications build.

Run from the repository root AFTER copying the new files from this folder
into the repo (see README_NOTIFICATIONS.md):

    & "C:\\Users\\USER\\radar-win\\.venv312\\Scripts\\python.exe" apply_notifications_build.py

What it edits (all backed up next to the original with .pre-notifications.bak):

    app/models/__init__.py        import + export Notification
    app/templates_config.py       expose unread_notifications to templates
    app/main.py                   middleware badge count + router registration
    app/routes/admin.py           fan-out at publication; await report transitions;
                                  community alert for the reporter
    app/routes/admin_intake.py    fan-out after intake approval (same transaction)
    app/templates/base.html       bell on mobile + desktop, panel include

Idempotent where practical; restores backups automatically on any failure.
"""
from pathlib import Path
import py_compile
import shutil
import sys

ROOT = Path(".")
FAILED = []

def dominant_newline(text: str) -> str:
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "\r\n" if crlf >= lf else "\n"

def to_newlines(block: str, nl: str) -> str:
    return block.replace("\r\n", "\n").replace("\r", "\n").replace("\n", nl)

def read(p: Path) -> str:
    # Keep raw newlines exactly as they are on disk; do not let Python
    # translate CRLF -> LF. Only the edit blocks are normalized.
    with open(p, "r", encoding="utf-8", newline="") as f:
        return f.read()

def write(p: Path, text: str) -> None:
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(text)

def backup(p: Path) -> Path:
    bak = p.with_suffix(p.suffix + ".pre-notifications.bak")
    if not bak.exists():
        shutil.copy2(p, bak)
    return bak

def patch_python(path_str: str, edits: list, required=True) -> bool:
    p = ROOT / path_str
    if not p.exists():
        print(f"MISSING: {path_str}")
        if required:
            FAILED.append(path_str)
        return False
    original = read(p)
    nl = dominant_newline(original)
    text = original
    for label, old, new, count in edits:
        old = to_newlines(old, nl)
        new = to_newlines(new, nl)
        if new in text:
            print(f"  already applied: {label}")
            continue
        found = text.count(old)
        if found != count:
            print(f"  ANCHOR MISMATCH ({label}): expected {count}, found {found} in {path_str}")
            FAILED.append(f"{path_str}: {label}")
            return False
        text = text.replace(old, new)
        print(f"  patched: {label}")
    if text == original:
        return True
    backup(p)
    write(p, text)
    try:
        py_compile.compile(str(p), doraise=True)
    except py_compile.PyCompileError as exc:
        shutil.copy2(p.with_suffix(p.suffix + ".pre-notifications.bak"), p)
        print(f"  SYNTAX FAIL, restored backup: {path_str}: {exc}")
        FAILED.append(f"{path_str}: syntax")
        return False
    return True

def patch_text(path_str: str, edits: list, required=True) -> bool:
    p = ROOT / path_str
    if not p.exists():
        print(f"MISSING: {path_str}")
        if required:
            FAILED.append(path_str)
        return False
    original = read(p)
    nl = dominant_newline(original)
    text = original
    for label, old, new, count in edits:
        old = to_newlines(old, nl)
        new = to_newlines(new, nl)
        if new in text:
            print(f"  already applied: {label}")
            continue
        found = text.count(old)
        if found != count:
            print(f"  ANCHOR MISMATCH ({label}): expected {count}, found {found} in {path_str}")
            FAILED.append(f"{path_str}: {label}")
            return False
        text = text.replace(old, new)
        print(f"  patched: {label}")
    if text == original:
        return True
    backup(p)
    write(p, text)
    return True

print("== app/models/__init__.py")
p = ROOT / "app/models/__init__.py"
if p.exists():
    t = read(p)
    if "from app.models.notification import Notification" in t:
        print("  already applied: import")
    else:
        anchor = "from app.models.notification_alert import NotificationAlert"
        if anchor in t:
            nl = dominant_newline(t)
            t = t.replace(anchor + nl, anchor + nl + "from app.models.notification import Notification" + nl, 1)
            print("  patched: import")
        else:
            anchor2 = "from app.models.user import User"
            if anchor2 in t:
                t = t.replace(anchor2, anchor2 + "\r\nfrom app.models.notification import Notification", 1)
                print("  patched: import (fallback anchor user import)")
            else:
                print("  IMPORT ANCHOR NOT FOUND - add manually: from app.models.notification import Notification")
                FAILED.append("app/models/__init__.py: import")
        # __all__: add Notification after NotificationAlert if present
        if '"NotificationAlert",' in t:
            t = t.replace('"NotificationAlert",', '"NotificationAlert",\r\n    "Notification",', 1) if '"NotificationAlert",\r\n' in t else t.replace('"NotificationAlert",', '"NotificationAlert",\n    "Notification",', 1)
            print("  patched: __all__")
        backup(p)
        write(p, t)
        try:
            py_compile.compile(str(p), doraise=True)
        except py_compile.PyCompileError as exc:
            shutil.copy2(p.with_suffix(p.suffix + ".pre-notifications.bak"), p)
            print(f"  SYNTAX FAIL, restored: {exc}")
            FAILED.append("app/models/__init__.py: syntax")
else:
    print("MISSING: app/models/__init__.py")
    FAILED.append("app/models/__init__.py")

print("== app/templates_config.py")
patch_python("app/templates_config.py", [
    ("unread count in account context",
     'def _account_context(request):\r\n    return {"current_user": getattr(request.state, "current_user", None)}',
     'def _account_context(request):\r\n    return {\r\n        "current_user": getattr(request.state, "current_user", None),\r\n        "unread_notifications": getattr(request.state, "unread_notifications", 0),\r\n    }',
     1),
])

print("== app/main.py")
patch_python("app/main.py", [
    ("import notifications router",
     "from app.routes.discussions import router as discussions_router\r\n",
     "from app.routes.discussions import router as discussions_router\r\nfrom app.routes import notifications as notifications_routes\r\n",
     1),
    ("register notifications router",
     "app.include_router(discussions_router)\r\n",
     "app.include_router(discussions_router)\r\napp.include_router(notifications_routes.router)\r\n",
     1),
    ("middleware badge count",
     "    response = await call_next(request)",
     "    request.state.unread_notifications = 0\r\n"
     "    if request.state.current_user is not None and not request.url.path.startswith(\"/static/\"):\r\n"
     "        try:\r\n"
     "            from app.services.notification_inbox import unread_count\r\n"
     "            async with async_session() as _nsession:\r\n"
     "                request.state.unread_notifications = await unread_count(\r\n"
     "                    _nsession, request.state.current_user.id\r\n"
     "                )\r\n"
     "        except Exception:\r\n"
     "            # A badge that fails to load must not take the page down.\r\n"
     "            logger.exception(\"Could not count notifications for the header badge\")\r\n"
     "    response = await call_next(request)",
     1),
])

print("== app/routes/admin.py")
patch_python("app/routes/admin.py", [
    ("import fan_out_publication_alerts",
     "from app.services.slugs import slugify\r\n",
     "from app.services.slugs import slugify\r\nfrom app.services.notification_inbox import fan_out_publication_alerts, create_community_alert\r\n",
     1),
    ("fan-out at publication (opportunity edit/approve)",
     "            record_human_publication(session, opp, discovery_candidate, admin)\r\n\r\n    session.add(opp)\r\n    await session.commit()",
     "            record_human_publication(session, opp, discovery_candidate, admin)\r\n\r\n"
     "    if status_enum == OpportunityStatus.ACTIVE and previous_opportunity_status != OpportunityStatus.ACTIVE:\r\n"
     "        # The listing just became (or stayed) public through an explicit human action.\r\n"
     "        # Fan out in the same transaction as the status flip.\r\n"
     "        await fan_out_publication_alerts(session, opp)\r\n\r\n"
     "    session.add(opp)\r\n    await session.commit()",
     1),
    ("capture previous status + fan out (status change route)",
     "    opp.status = next_status\r\n    opp.updated_at = datetime.now(timezone.utc)",
     "    _previous_status_for_alerts = opp.status\r\n"
     "    opp.status = next_status\r\n"
     "    if next_status == OpportunityStatus.ACTIVE and _previous_status_for_alerts != OpportunityStatus.ACTIVE:\r\n"
     "        await fan_out_publication_alerts(session, opp)\r\n"
     "    opp.updated_at = datetime.now(timezone.utc)",
     1),
    ("make report transition helper async",
     "def _record_admin_report_transition(",
     "async def _record_admin_report_transition(",
     1),
    ("community alert for the reporter",
     "        record_community_report_status_change(\r\n            session,\r\n            report,\r\n            new_status,\r\n            actor=f\"admin:{admin.username}\",\r\n            reason=reason,\r\n        )",
     "        record_community_report_status_change(\r\n            session,\r\n            report,\r\n            new_status,\r\n            actor=f\"admin:{admin.username}\",\r\n            reason=reason,\r\n        )\r\n"
     "        try:\r\n"
     "            await create_community_alert(session, reporter_id=report.user_id, report_id=report.id)\r\n"
     "        except Exception:\r\n"
     "            import logging as _logging\r\n"
     "            _logging.getLogger(__name__).exception(\"Could not create the community notification\")",
     1),
    ("await transition helper (approve)",
     "    _record_admin_report_transition(\r\n        session, report, ReportModeration.APPROVED, admin, reason\r\n    )",
     "    await _record_admin_report_transition(\r\n        session, report, ReportModeration.APPROVED, admin, reason\r\n    )",
     1),
    ("await transition helper (reject)",
     "    _record_admin_report_transition(\r\n        session, report, ReportModeration.REJECTED, admin, reason\r\n    )",
     "    await _record_admin_report_transition(\r\n        session, report, ReportModeration.REJECTED, admin, reason\r\n    )",
     1),
    ("await transition helper (remove)",
     "    _record_admin_report_transition(\r\n        session, report, ReportModeration.REMOVED, admin, reason\r\n    )",
     "    await _record_admin_report_transition(\r\n        session, report, ReportModeration.REMOVED, admin, reason\r\n    )",
     1),
])

print("== app/routes/admin_intake.py")
patch_python("app/routes/admin_intake.py", [
    ("import fan_out_publication_alerts",
     "from app.services.moderation_audit import MAX_MODERATION_REASON_LENGTH\r\n",
     "from app.services.moderation_audit import MAX_MODERATION_REASON_LENGTH\r\nfrom app.services.notification_inbox import fan_out_publication_alerts\r\n",
     1),
    ("fan out after intake approval, same transaction",
     "        await approve_candidate_for_listing(\r\n"
     "            session,\r\n"
     "            candidate,\r\n"
     "            admin=admin,\r\n"
     "            checked_at=checked_at,\r\n"
     "            confirm_source_current=True,\r\n"
     "            confirm_draft_reviewed=True,\r\n"
     "            category_id=chosen_category_id,\r\n"
     "            how_it_works=how_it_works,\r\n"
     "            requirements=requirements,\r\n"
     "        )\r\n"
     "        await session.commit()",
     "        opportunity = await approve_candidate_for_listing(\r\n"
     "            session,\r\n"
     "            candidate,\r\n"
     "            admin=admin,\r\n"
     "            checked_at=checked_at,\r\n"
     "            confirm_source_current=True,\r\n"
     "            confirm_draft_reviewed=True,\r\n"
     "            category_id=chosen_category_id,\r\n"
     "            how_it_works=how_it_works,\r\n"
     "            requirements=requirements,\r\n"
     "        )\r\n"
     "        if opportunity is None and getattr(candidate, 'linked_opportunity_id', None) is not None:\r\n"
     "            opportunity = await session.get(Opportunity, candidate.linked_opportunity_id)\r\n"
     "        if opportunity is not None:\r\n"
     "            await fan_out_publication_alerts(session, opportunity)\r\n"
     "        await session.commit()",
     1),
])

BELL_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"\r\n'
    '                             stroke-linecap="round" stroke-linejoin="round" class="w-6 h-6" aria-hidden="true">\r\n'
    '                            <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>\r\n'
    '                            <path d="M13.7 21a2 2 0 0 1-3.4 0"/>\r\n'
    '                        </svg>\r\n'
    '                        <span class="radar-notif-badge" data-unread-badge{% if not unread_notifications %} style="display:none"{% endif %}>{{ unread_notifications or 0 }}</span>'
)

desktop_bell = (
    '                    {# Bell: opens the notifications panel. The badge is a fact, never a ranking. #}\r\n'
    '                    <button type="button" class="radar-notif-bell hidden md:inline-flex" data-notif-bell\r\n'
    '                            aria-label="Notifications{% if unread_notifications %}, {{ unread_notifications }} unread{% endif %}"\r\n'
    '                            aria-controls="notif-panel" aria-expanded="false">\r\n'
    '                        ' + BELL_SVG + '\r\n'
    '                    </button>\r\n'
)
mobile_bell = (
    '            {% if current_user %}\r\n'
    '            {# Bell beside the mark on small screens (option A). #}\r\n'
    '            <button type="button" class="radar-notif-bell md:hidden" data-notif-bell\r\n'
    '                    aria-label="Notifications{% if unread_notifications %}, {{ unread_notifications }} unread{% endif %}"\r\n'
    '                    aria-controls="notif-panel" aria-expanded="false" style="margin-left:.25rem;">\r\n'
    '                ' + BELL_SVG + '\r\n'
    '            </button>\r\n'
    '            {% endif %}\r\n'
)

print("== app/templates/base.html")
patch_text("app/templates/base.html", [
    ("desktop bell before the avatar button",
     '                    <button id="account-menu-toggle" type="button" data-open="false"',
     desktop_bell + '                    <button id="account-menu-toggle" type="button" data-open="false"',
     1),
    ("mobile bell beside the logo",
     '                <span class="font-semibold tracking-tight text-radar-text">{{ app_name }}</span>\r\n            </a>\r\n',
     '                <span class="font-semibold tracking-tight text-radar-text">{{ app_name }}</span>\r\n            </a>\r\n' + mobile_bell,
     1),
    ("panel include before the bottom tab nav",
     '    {# ------------------------------------------------------------------\r\n       Mobile bottom navigation.',
     '    {% include "_notifications_panel.html" %}\r\n\r\n    {# ------------------------------------------------------------------\r\n       Mobile bottom navigation.',
     1),
])

print()
if FAILED:
    print("INCOMPLETE - resolve these before committing:")
    for item in FAILED:
        print("  -", item)
    sys.exit(1)
print("Patch applied. Next: copy the new files, run alembic upgrade head, commit, push (Railway redeploys).")
sys.exit(0)
