from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field

from app.models.enums import RiskSeverity, RiskLevel


class Signal(BaseModel):
    code: str
    label: str
    detail: Optional[str] = None
    severity: RiskSeverity
    weight: int = Field(..., ge=0, le=10)

class NetworkInfo(BaseModel):
    # None = "not yet determined". Must not default to False: the success path in
    # network.py only overwrites this when it is None, so a False default made every
    # successful check report a spurious "No HTTPS" risk signal.
    https_available: Optional[bool] = None
    final_url: Optional[str] = None
    redirect_chain: List[str] = Field(default_factory=list)
    redirect_summary: Optional[dict] = None
    status_code: Optional[int] = None
    server: Optional[str] = None
    content_type: Optional[str] = None
    response_time_ms: Optional[int] = None
    error: Optional[str] = None

class DomainInfo(BaseModel):
    domain: str
    registered_at: Optional[datetime] = None
    age_days: Optional[int] = None
    registrar: Optional[str] = None
    expires_at: Optional[datetime] = None
    country: Optional[str] = None
    ip_address: Optional[str] = None
    hosting_country: Optional[str] = None
    cert_issuer: Optional[str] = None
    cert_valid_days: Optional[int] = None
    error: Optional[str] = None


class ContentInfo(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    h1_count: int = 0
    form_count: int = 0
    has_password_field: bool = False
    has_payment_keywords: bool = False
    external_scripts: int = 0
    technologies: List[str] = Field(default_factory=list)
    social_links: dict = Field(default_factory=dict)
    last_modified: Optional[str] = None
    error: Optional[str] = None


class AnalysisResult(BaseModel):
    target_url: str
    analyzed_at: datetime
    duration_ms: int

    network: NetworkInfo
    domain: Optional[DomainInfo] = None
    content: Optional[ContentInfo] = None

    signals: List[Signal] = Field(default_factory=list)
    risk_score: int = Field(..., ge=0, le=10)
    risk_level: RiskLevel

    assessment: str
    disclaimers: List[str] = Field(default_factory=list)

    error: Optional[str] = None