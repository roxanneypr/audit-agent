import json

import httpx
import pytest
from pydantic import SecretStr

from audit_agent.tools.business_profile import (
    FIELD_MASK,
    PlacesAPIError,
    get_business_profile,
)


async def test_returns_mock_without_api_key(settings):
    def handler(request):  # pragma: no cover
        raise AssertionError("no HTTP call expected without an API key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        profile = await get_business_profile(
            "Smith Plumbing", "Austin, TX", client=client, settings=settings
        )

    assert profile.source == "mock"
    assert profile.name == "Smith Plumbing"
    assert "Austin, TX" in profile.address


async def test_queries_places_api(settings):
    settings.google_places_api_key = SecretStr("places-key")
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "places": [
                    {
                        "id": "ChIJ123",
                        "displayName": {"text": "Smith Plumbing", "languageCode": "en"},
                        "formattedAddress": "100 Congress Ave, Austin, TX 78701, USA",
                        "nationalPhoneNumber": "(512) 555-0142",
                        "websiteUri": "https://smith.example/",
                        "rating": 4.7,
                        "userRatingCount": 212,
                        "types": ["plumber", "point_of_interest"],
                        "businessStatus": "OPERATIONAL",
                        "regularOpeningHours": {
                            "openNow": True,
                            "weekdayDescriptions": ["Monday: Open 24 hours"],
                        },
                        "photos": [{"name": "p1"}, {"name": "p2"}],
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        profile = await get_business_profile(
            "Smith Plumbing", "Austin, TX", client=client, settings=settings
        )

    assert captured["headers"]["X-Goog-Api-Key"] == "places-key"
    assert captured["headers"]["X-Goog-FieldMask"] == FIELD_MASK
    assert captured["body"]["textQuery"] == "Smith Plumbing Austin, TX"
    assert profile.source == "google_places"
    assert profile.found
    assert profile.rating == 4.7
    assert profile.review_count == 212
    assert profile.photo_count == 2
    assert profile.opening_hours.open_now is True


async def test_no_match_returns_not_found(settings):
    settings.google_places_api_key = SecretStr("places-key")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    ) as client:
        profile = await get_business_profile("Nobody", client=client, settings=settings)
    assert profile.found is False


async def test_api_error_raises(settings):
    settings.google_places_api_key = SecretStr("bad-key")
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(403, text="API key invalid"))
    ) as client:
        with pytest.raises(PlacesAPIError, match="403"):
            await get_business_profile("Smith", client=client, settings=settings)
