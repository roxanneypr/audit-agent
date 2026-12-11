"""API request/response models and the final audit report."""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl


class AuditRequest(BaseModel):
    url: HttpUrl
    business_name: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)


class Severity(StrEnum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"


class Category(StrEnum):
    seo = "seo"
    local = "local"
    performance = "performance"
    conversion = "conversion"
    technical = "technical"


class Finding(BaseModel):
    """One audit issue, grounded in collected evidence and the knowledge base."""

    title: str = Field(description="Short issue title, e.g. 'Missing meta description'.")
    category: Category
    severity: Severity
    evidence: str = Field(description="The observed data that shows the issue.")
    recommendation: str = Field(description="A concrete fix.")
    kb_sources: list[str] = Field(
        default_factory=list, description="Knowledge base documents that support this finding."
    )


class AnalysisResult(BaseModel):
    """Structured output of the Analyst Agent."""

    findings: list[Finding] = Field(
        description="Problems found, most important first. Only things that need fixing."
    )
    strengths: list[str] = Field(
        default_factory=list,
        description="Checks the business passes (e.g. 'Good mobile CLS: 0.04'). Not problems.",
    )


class CategoryScores(BaseModel):
    """0-100 per category; None means the category could not be assessed."""

    seo: int | None = Field(default=None, ge=0, le=100)
    local: int | None = Field(default=None, ge=0, le=100)
    performance: int | None = Field(default=None, ge=0, le=100)
    conversion: int | None = Field(default=None, ge=0, le=100)
    technical: int | None = Field(default=None, ge=0, le=100)


class Recommendation(BaseModel):
    priority: int = Field(ge=1, description="1 = do first.")
    action: str
    expected_impact: str
    effort: str = Field(description="low, medium or high")


class ReportNarrative(BaseModel):
    """What the Report Agent's LLM writes. Scores are computed in code, not by the LLM."""

    executive_summary: str = Field(description="3-5 sentences for a business owner.")
    recommendations: list[Recommendation] = Field(description="Prioritized action plan, 3-7 items.")


class AuditReport(BaseModel):
    url: str
    business_name: str | None = None
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    executive_summary: str
    overall_score: int | None = Field(
        default=None, ge=0, le=100, description="Weighted over assessed categories only."
    )
    scores: CategoryScores
    findings: list[Finding]
    recommendations: list[Recommendation]
    strengths: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(
        default_factory=list, description="What this audit could not check, and why."
    )
    data_sources: list[str] = Field(default_factory=list)
    markdown: str = ""
