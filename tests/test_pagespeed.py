import httpx
import pytest
from pydantic import SecretStr

from audit_agent.tools.pagespeed import PageSpeedError, check_page_speed, parse_pagespeed


def test_parse_pagespeed(pagespeed_payload):
    result = parse_pagespeed(pagespeed_payload, url="https://example.com", strategy="mobile")

    assert result.performance_score == 47
    assert result.lab.largest_contentful_paint_ms == pytest.approx(5200.2)
    assert result.lab.total_blocking_time_ms == 640
    assert result.lab.cumulative_layout_shift == pytest.approx(0.08)

    assert result.field.overall_rating == "AVERAGE"
    assert result.field.largest_contentful_paint_ms.percentile == 3100
    assert result.field.interaction_to_next_paint_ms.rating == "FAST"
    assert result.field.cumulative_layout_shift.percentile == pytest.approx(0.12)  # CrUX x100

    # Only failing opportunities, sorted by savings; passing and non-opportunity audits excluded
    assert [o.id for o in result.opportunities] == ["unused-javascript", "uses-optimized-images"]


def test_parse_pagespeed_without_field_data(pagespeed_payload):
    pagespeed_payload.pop("loadingExperience")
    result = parse_pagespeed(pagespeed_payload, url="https://example.com", strategy="desktop")
    assert result.field is None
    assert result.strategy == "desktop"


async def test_check_page_speed_calls_api(pagespeed_payload, settings):
    settings.pagespeed_api_key = SecretStr("psi-key")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(request.url.params)
        return httpx.Response(200, json=pagespeed_payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await check_page_speed(
            "https://example.com", "mobile", client=client, settings=settings
        )

    assert captured == {
        "url": "https://example.com",
        "strategy": "mobile",
        "category": "performance",
        "key": "psi-key",
    }
    assert result.performance_score == 47


async def test_check_page_speed_surfaces_api_errors(settings):
    def handler(request):
        return httpx.Response(429, json={"error": {"message": "Quota exceeded"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(PageSpeedError, match="429: Quota exceeded"):
            await check_page_speed("https://example.com", client=client, settings=settings)
