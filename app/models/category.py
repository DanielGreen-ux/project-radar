from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING
from sqlmodel import SQLModel, Field, Relationship

if TYPE_CHECKING:
    from app.models.opportunity import Opportunity


class Category(SQLModel, table=True):
    __tablename__ = "categories"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)          # e.g., "Airdrop"
    slug: str = Field(index=True, unique=True)          # e.g., "airdrop"
    description: Optional[str] = None
    icon: Optional[str] = None                          # emoji or icon name
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    opportunities: List["Opportunity"] = Relationship(back_populates="category")