"""`check_page_speed`: Google PageSpeed Insights v5 (Lighthouse + Chrome UX Report)."""

from typing import Any

import httpx

from audit_agent.config import Settings, get_settings
from audit_agent.models import (
    FieldMetric,
    FieldMetrics,
    LabMetrics,
    Opportunity,
    PageSpeedResult,
    Strategy,
)

PAGESPEED_ENDPOINT = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
MAX_OPPORTUNITIES = 8

_LAB_AUDITS = {
    "first_contentful_paint_ms": "first-contentful-paint",
    "largest_contentful_paint_ms": "largest-contentful-paint",
    "total_blocking_time_ms": "total-blocking-time",
    "cumulative_layout_shift": "cumulative-layout-shift",
    "speed_index_ms": "speed-index",
}
_FIELD_METRICS = {
    "largest_contentful_paint_ms": "LARGEST_CONTENTFUL_PAINT_MS",
    "interaction_to_next_paint_ms": "INTERACTION_TO_NEXT_PAINT",
    "cumulative_layout_shift": "CUMULATIVE_LAYOUT_SHIFT_SCORE",
    "first_contentful_paint_ms": "FIRST_CONTENTFUL_PAINT_MS",
    "time_to_first_byte_ms": "EXPERIMENTAL_TIME_TO_FIRST_BYTE",
}


class PageSpeedError(RuntimeError):
    pass


async def check_page_speed(
    url: str,
    strategy: Strategy = "mobile",
    *,
    client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> PageSpeedResult:
    settings = settings or get_settings()
    params: dict[str, str] = {"url": url, "strategy": strategy, "category": "performance"}
    if settings.pagespeed_api_key:
        params["key"] = settings.pagespeed_api_key.get_secret_value()

    owns_client = client is None
    client = client or httpx.AsyncClient()
    try:
        resp = await client.get(
            PAGESPEED_ENDPOINT, params=params, timeout=settings.pagespeed_timeout_s
        )
    finally:
        if owns_client:
            await client.aclose()

    if resp.status_code != 200:
        try:
            message = resp.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = resp.text[:300]
        raise PageSpeedError(f"PageSpeed Insights returned {resp.status_code}: {message}")
    return parse_pagespeed(resp.json(), url=url, strategy=strategy)


def parse_pagespeed(payload: dict[str, Any], *, url: str, strategy: Strategy) -> PageSpeedResult:
    lighthouse = payload.get("lighthouseResult") or {}
    audits: dict[str, Any] = lighthouse.get("audits") or {}
    score = (lighthouse.get("categories") or {}).get("performance", {}).get("score")

    lab = LabMetrics(
        **{
            field: audits.get(audit_id, {}).get("numericValue")
            for field, audit_id in _LAB_AUDITS.items()
        }
    )

    opportunities = []
    for audit_id, audit in audits.items():
        details = audit.get("details") or {}
        audit_score = audit.get("score")
        savings = details.get("overallSavingsMs")
        if (
            details.get("type") == "opportunity"
            and audit_score is not None
            and audit_score < 0.9
            and savings != 0  # zero estimated savings is noise for the LLM
        ):
            opportunities.append(
                Opportunity(
                    id=audit_id,
                    title=audit.get("title", audit_id),
                    estimated_savings_ms=savings,
                )
            )
    opportunities.sort(key=lambda o: o.estimated_savings_ms or 0, reverse=True)

    return PageSpeedResult(
        url=url,
        strategy=strategy,
        performance_score=round(score * 100) if isinstance(score, int | float) else None,
        lab=lab,
        field=_parse_field(payload.get("loadingExperience")),
        opportunities=opportunities[:MAX_OPPORTUNITIES],
    )


def _parse_field(experience: dict[str, Any] | None) -> FieldMetrics | None:
    metrics = (experience or {}).get("metrics")
    if not metrics:
        return None
    values: dict[str, FieldMetric] = {}
    for field, key in _FIELD_METRICS.items():
        raw = metrics.get(key)
        if raw and raw.get("percentile") is not None:
            percentile = float(raw["percentile"])
            if key == "CUMULATIVE_LAYOUT_SHIFT_SCORE":
                percentile /= 100  # CrUX reports CLS multiplied by 100
            values[field] = FieldMetric(percentile=percentile, rating=raw.get("category", "NONE"))
    return FieldMetrics(overall_rating=experience.get("overall_category"), **values)
