from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel, Column
from sqlalchemy import Integer

from app.models.types import TZ_DATETIME, utcnow


class User(SQLModel, table=True):
    """Ordinary Radar contributor account; intentionally separate from AdminUser."""

    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(max_length=254, unique=True, index=True)
    password_hash: str
    # A pseudonym is optional. If set, it may appear next to a public community report.
    display_name: Optional[str] = Field(default=None, max_length=40)
    # Storage key for an uploaded picture. NULL means use initials.
    avatar_image_key: Optional[str] = Field(default=None, max_length=200)
    # NULL means "not chosen", so every existing account keeps its initial.
    avatar_mark: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    avatar_colour: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    is_active: bool = Field(default=True, nullable=False, index=True)
    email_verified_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    session_version: int = Field(default=0, nullable=False)
    last_login_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )

    # --- public profile -------------------------------------------------
    # A stable, readable, shareable identifier. Nullable because existing
    # accounts have none and nothing breaks if one never does - the profile is
    # simply not linkable until it is set.
    handle: Optional[str] = Field(default=None, max_length=40, index=True)

    # Free text, shown on the public profile. Passed through the discussion
    # guard before it is stored, so no links, phone numbers or emails.
    bio: Optional[str] = Field(default=None, max_length=500)

    # Newline-separated http(s) URLs, at most three, each nofollow ugc on
    # render. Stored as text rather than JSON to keep the migration boring.

    # When the handle last changed. NULL means it has never changed, so the
    # 30-day cooldown does not apply yet.
    handle_set_at: Optional[datetime] = Field(
        default=None, sa_column=Column(TZ_DATETIME, nullable=True)
    )
    external_links: Optional[str] = Field(default=None, max_length=600)

    @property
    def is_publisher(self) -> bool:
        """True when this account has at least one approved listing.

        Deliberately reads published evidence, not submission: submitting a
        listing is trying, publishing one is doing. The property needs the
        caller to have counted; see the route, which passes the count in.
        """
        return bool(getattr(self, "_approved_listings", 0))


    created_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False, index=True)
    )
    updated_at: datetime = Field(
        default_factory=utcnow, sa_column=Column(TZ_DATETIME, nullable=False)
    )
