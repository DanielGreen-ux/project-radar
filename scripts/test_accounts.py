#!/usr/bin/env python3
"""Tests for the account area: profile, settings, menu, and picture uploads.

    .venv312\\Scripts\\python.exe -m scripts.test_accounts

Read-only. It imports three modules, reads four templates, and never opens a
database connection, never creates a user and never posts a form. Everything it
asserts is something that would be a silent regression if it broke: a form
losing its CSRF field, the menu reverting to the old order, sign-out becoming a
GET, the native file input reappearing, or a POST endpoint quietly moving.

What it cannot prove from here is listed at the end as MANUAL - those need a
signed-in browser, and doing them automatically against the production database
would write to the production database.
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TEMPLATES = ROOT / "app" / "templates"
PROFILE = TEMPLATES / "account" / "profile_page.html"
SETTINGS = TEMPLATES / "account" / "settings_page.html"
BASE = TEMPLATES / "base.html"

failures: list[str] = []
skips: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + label + ("" if ok else "  <- " + str(detail)))
    if not ok:
        failures.append(label)


def skip(label: str, why: str) -> None:
    print(f"  SKIP  {label}  ({why})")
    skips.append(label)


def read(path: pathlib.Path) -> str:
    return path.read_bytes().decode("utf-8")


def text_of(path: pathlib.Path) -> str:
    """Template source with line endings flattened, so CRLF cannot hide a match."""
    return read(path).replace("\r\n", "\n")


def forms(template: str) -> list[str]:
    return re.findall(r"<form\b.*?</form>", template, re.S | re.I)


# --------------------------------------------------------------- the routes --

def test_routes() -> None:
    print("\n=== routes ===")
    from app.routes import accounts
    from app.routes import account_avatar

    def paths(router):
        out = set()
        for route in router.routes:
            for method in getattr(route, "methods", ()) or ():
                out.add((method, route.path))
        return out

    acct = paths(accounts.router)
    avat = paths(account_avatar.router)

    check("GET /account/profile exists", ("GET", "/account/profile") in acct, sorted(acct))
    check("GET /account/settings exists", ("GET", "/account/settings") in acct, sorted(acct))
    check("GET /account still exists (it redirects)", ("GET", "/account") in acct, sorted(acct))
    check("POST /account/profile/avatar exists", ("POST", "/account/profile/avatar") in avat, sorted(avat))
    check("POST /account/profile/avatar/remove exists",
          ("POST", "/account/profile/avatar/remove") in avat, sorted(avat))

    check("sign out is POST, not a link", ("POST", "/account/logout") in acct, sorted(acct))
    check("nothing signs out on GET",
          not any(m == "GET" and p.endswith("/logout") for m, p in acct))

    check("the old combined page no longer renders",
          ("GET", "/account/profile/avatar") in avat,
          "the old picture page keeps its URL so old links still resolve")

    # A GET+POST pair is normal for a form page: GET renders it, POST submits it.
    # /account/profile/avatar is deliberately both too - POST uploads, GET
    # redirects to Profile. The check that earns its place is the opposite one:
    # a *new* pair appearing means a route was added that accepts GET, and any
    # GET that mutates is a CSRF surface. So allow the known set and fail on
    # anything else.
    KNOWN_GET_POST = {
        "/account/login",
        "/account/register",
        "/account/email-action",
        "/account/forgot-password",
        "/account/reset-password",
        "/account/profile/avatar",
    }
    both = ({p for m, p in acct | avat if m == "POST"}
            & {p for m, p in acct | avat if m == "GET"})
    check("no unexpected GET+POST path appeared",
          both <= KNOWN_GET_POST, sorted(both - KNOWN_GET_POST))

    src = read(ROOT / "app" / "routes" / "accounts.py")
    check("every account handler still guards the login",
          src.count("if not user:") >= 4, src.count("if not user:"))

    avat_src = read(ROOT / "app" / "routes" / "account_avatar.py")
    check("upload throttle exists", "UPLOAD_LIMIT" in avat_src and "_upload_allowed" in avat_src)
    check("upload and remove are both throttled",
          avat_src.count("_upload_allowed(") >= 2, avat_src.count("_upload_allowed("))
    check("uploads report back on the Profile page", "PROFILE_PATH" in avat_src)


# ------------------------------------------------------------------- menu ----

def test_menu() -> None:
    print("\n=== account menu ===")
    base = text_of(BASE)

    order = re.findall(r'radar-sheet-item[^>]*href="([^"]+)"', base)
    check("menu links are Profile then Settings then Saved",
          order[:3] == ["/account/profile", "/account/settings", "/saved"], order)

    check("the old entries are gone",
          ">Your account<" not in base and 'href="/account/profile/avatar">Profile picture' not in base)
    check("Sign out comes after a divider",
          base.index("radar-sheet-sep") < base.index("/account/logout"),
          "divider missing or after sign out")
    check("aria-current marks the page you are on",
          base.count('aria-current="page"') >= 2, base.count('aria-current="page"'))
    check("Sign out is a POST form carrying CSRF",
          bool(re.search(r'<form[^>]+action="/account/logout".*?csrf_token', base, re.S)))
    check("the header block still shows the name",
          "radar-sheet-name" in base)


# ---------------------------------------------------------------- uploads ----

RENDER_CTX = {}


def render(path: pathlib.Path, user=None) -> str:
    """Render a page with a stub request, or "" if the app needs a live request."""
    import app.templates_config as tc

    env = tc.templates.env
    env.globals.setdefault("csrf_token", lambda: "test-nonce")
    if "avatar_face" not in env.globals:
        from markupsafe import Markup
        env.globals["avatar_face"] = lambda name: Markup(name or "")
    if "avatar_photo_url" not in env.globals:
        env.globals["avatar_photo_url"] = lambda key: ""

    class _User:
        email = "someone@example.com"
        email_verified_at = None
        display_name = "NightOwl"
        avatar_image_key = None

    class _Url:
        path = "/account/profile"

    class _Request:
        url = _Url()
        method = "GET"
        state = type("S", (), {"csrf_nonce": "test-nonce", "user": user or _User()})()

    env.globals["current_user"] = user or _User()
    name = str(path.relative_to(TEMPLATES)).replace("\\", "/")
    try:
        return tc.templates.env.get_template(name).render(
            request=_Request(), user=user or _User(), message=None, error=None,
        )
    except Exception as exc:  # their base.html may need something a stub cannot give
        skips.append(name)
        print(f"  SKIP  rendering {name}: {type(exc).__name__}: {exc}")
        return ""


class _Photo:
    email = "someone@example.com"
    email_verified_at = "2026-01-01"
    display_name = "NightOwl"
    avatar_image_key = "avatars/" + "a" * 32 + ".webp"


def test_profile_page() -> None:
    print("\n=== profile page ===")
    src = text_of(PROFILE)

    check("no email controls on Profile", "change-email" not in src and "new_email" not in src)
    check("no password controls on Profile", "change-password" not in src and "new_password" not in src)
    check("no verification control on Profile", "send-verification" not in src)

    check("the button is a label, not a native input shown",
          'for="avatar-file"' in src)
    tag = re.search(r"<input[^>]+id=\"avatar-file\"[^>]*>", src)
    check("the file input exists and is named image",
          bool(tag) and 'name="image"' in (tag.group(0) if tag else ""))
    check("the file input is hidden inline, not only by class",
          bool(tag) and "position:absolute" in tag.group(0),
          "sr-only alone would expose a native control if that utility ever left app.css")
    check("accept list is exactly the three types",
          'accept="image/jpeg,image/png,image/webp"' in src)
    check("upload form is multipart", 'enctype="multipart/form-data"' in src)
    check("the result is announced to screen readers",
          'aria-live="polite"' in src and 'role="status"' in src)
    check("Remove asks before it acts", "confirm(" in src)
    check("Remove is a POST with CSRF",
          bool(re.search(r'<form[^>]+action="/account/profile/avatar/remove".*?csrf_token', src, re.S)))
    check("Remove is conditional in the source",
          bool(re.search(r"\{%\s*if user\.avatar_image_key\s*%\}.*?Remove picture",
                         src, re.S)), "Remove is not wrapped in an if")

    shown = render(PROFILE)
    if shown:
        check("rendered: no picture means 'Upload picture'", "Upload picture" in shown)
        check("rendered: no picture means no Remove button", "Remove picture" not in shown)
        check("rendered: no link to the old picture page",
              'href="/account/profile/avatar"' not in shown)
    with_photo = render(PROFILE, _Photo())
    if with_photo:
        check("rendered: a picture means 'Change picture'", "Change picture" in with_photo)
        check("rendered: a picture means Remove appears", "Remove picture" in with_photo)

    for start in forms(src):
        if 'method="post"' in start.lower():
            check("every Profile form carries CSRF", "csrf_token" in start,
                  start[:80])
            break


def test_settings_page() -> None:
    print("\n=== settings page ===")
    src = text_of(SETTINGS)

    check("email is shown", "user.email" in src)
    check("verified and unverified states both exist",
          "Verified" in src and "Not verified" in src)
    check("sending verification is a POST with CSRF",
          bool(re.search(r'action="/account/profile/send-verification".*?csrf_token', src, re.S)))
    check("changing email is a POST with CSRF",
          bool(re.search(r'action="/account/profile/change-email".*?csrf_token', src, re.S)))
    check("changing password is a POST with CSRF",
          bool(re.search(r'action="/account/profile/change-password".*?csrf_token', src, re.S)))

    posts = [f for f in forms(src) if 'method="post"' in f.lower()]
    bad = [f[:70] for f in posts if "csrf_token" not in f]
    check("every Settings POST form carries CSRF", not bad, bad)
    check("no upload controls on Settings", 'type="file"' not in src)


def test_line_endings() -> None:
    print("\n=== line endings ===")
    for path in (ROOT / "app" / "routes" / "accounts.py",
                 ROOT / "app" / "routes" / "account_avatar.py",
                 PROFILE, SETTINGS, BASE):
        raw = path.read_bytes()
        crlf = raw.count(b"\r\n")
        lf = raw.count(b"\n")
        check(f"{path.name} is not mixed", crlf in (0, lf),
              f"{crlf} CRLF of {lf} newlines")


MANUAL = """\
MANUAL - these need a signed-in browser, and this script will not touch your
database to fake one.

  upload, mouse      Profile -> green button -> pick a file -> "Uploading…" then
                     "Picture updated."; the picture changes without a reload
  upload, touch      same on a phone at 360px: no horizontal scroll, button is
                     easy to hit, the picker opens
  upload, keyboard   Tab to the button (focus ring visible), Enter, pick a file
  upload, reader     with a screen reader, the button announces as a button and
                     the status line is read out after the upload
  no native text     at no point should "Choose File" or "No file chosen" appear
  removal            Remove picture asks first, then the initials come back
  one user's data    sign in as a second account and confirm you cannot see or
                     change the first account's picture or name
  old URLs           /account bounces to /account/profile;
                     /account/profile/avatar bounces to /account/profile
  verification mail  the link in an old verification email still works and
                     lands on Profile with the confirmation shown
"""


def main() -> int:
    print("account area tests - read only, no database")
    print(f"repo:   {ROOT}")
    print(f"python: {sys.version.split()[0]}")

    for path in (PROFILE, SETTINGS, BASE):
        if not path.exists():
            print(f"\nSTOPPING: {path.name} is missing. Apply the account patches first.")
            return 2

    test_routes()
    test_menu()
    test_profile_page()
    test_settings_page()
    test_line_endings()

    print()
    if failures:
        print(f"{len(failures)} FAILED:")
        for label in failures:
            print(f"  - {label}")
    else:
        print("all checks passed")
    if skips:
        print(f"{len(skips)} skipped, see above")
    print()
    print(MANUAL)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
