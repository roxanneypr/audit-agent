"""Schemas produced by the Performance Agent's tools."""

from typing import Literal

from pydantic import BaseModel, Field

Strategy = Literal["mobile", "desktop"]
MetricRating = Literal["FAST", "AVERAGE", "SLOW", "NONE"]


class LabMetrics(BaseModel):
    """Lighthouse lab measurements (simulated load)."""

    first_contentful_paint_ms: float | None = None
    largest_contentful_paint_ms: float | None = None
    total_blocking_time_ms: float | None = None
    cumulative_layout_shift: float | None = None
    speed_index_ms: float | None = None


class FieldMetric(BaseModel):
    percentile: float
    rating: MetricRating


class FieldMetrics(BaseModel):
    """Chrome UX Report data from real users (absent for low-traffic sites)."""

    overall_rating: MetricRating | None = None
    largest_contentful_paint_ms: FieldMetric | None = None
    interaction_to_next_paint_ms: FieldMetric | None = None
    cumulative_layout_shift: FieldMetric | None = None
    first_contentful_paint_ms: FieldMetric | None = None
    time_to_first_byte_ms: FieldMetric | None = None


class Opportunity(BaseModel):
    id: str
    title: str
    estimated_savings_ms: float | None = None


class PageSpeedResult(BaseModel):
    url: str
    strategy: Strategy
    performance_score: int | None = Field(default=None, ge=0, le=100)
    lab: LabMetrics = Field(default_factory=LabMetrics)
    field: FieldMetrics | None = None
    opportunities: list[Opportunity] = Field(default_factory=list)
