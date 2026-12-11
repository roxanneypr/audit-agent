"""`get_business_profile`: Google Business Profile data through the official Places API (New).

When no `GOOGLE_PLACES_API_KEY` is configured a clearly-labelled mock profile is returned,
so the rest of the pipeline can run in development.
"""

from typing import Any

import httpx

from audit_agent.config import Settings, get_settings
from audit_agent.models import BusinessProfile, OpeningHours

PLACES_SEARCH_ENDPOINT = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join(
    f"places.{f}"
    for f in (
        "id",
        "displayName",
        "formattedAddress",
        "nationalPhoneNumber",
        "websiteUri",
        "rating",
        "userRatingCount",
        "types",
        "businessStatus",
        "regularOpeningHours",
        "googleMapsUri",
        "photos",
    )
)


class PlacesAPIError(RuntimeError):
    pass


async def get_business_profile(
    name: str,
    location: str | None = None,
    *,
    client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> BusinessProfile:
    settings = settings or get_settings()
    if settings.google_places_api_key is None:
        return mock_business_profile(name, location)

    query = f"{name} {location}".strip() if location else name
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=settings.http_timeout_s)
    try:
        resp = await client.post(
            PLACES_SEARCH_ENDPOINT,
            json={"textQuery": query, "pageSize": 1},
            headers={
                "X-Goog-Api-Key": settings.google_places_api_key.get_secret_value(),
                "X-Goog-FieldMask": FIELD_MASK,
            },
        )
    finally:
        if owns_client:
            await client.aclose()

    if resp.status_code != 200:
        raise PlacesAPIError(f"Places API returned {resp.status_code}: {resp.text[:300]}")
    places = resp.json().get("places") or []
    if not places:
        return BusinessProfile(source="google_places", found=False, name=name)
    return parse_place(places[0])


def parse_place(place: dict[str, Any]) -> BusinessProfile:
    hours = place.get("regularOpeningHours")
    return BusinessProfile(
        source="google_places",
        found=True,
        place_id=place.get("id"),
        name=(place.get("displayName") or {}).get("text"),
        address=place.get("formattedAddress"),
        phone=place.get("nationalPhoneNumber"),
        website=place.get("websiteUri"),
        rating=place.get("rating"),
        review_count=place.get("userRatingCount"),
        categories=place.get("types") or [],
        business_status=place.get("businessStatus"),
        opening_hours=OpeningHours(
            weekday_descriptions=hours.get("weekdayDescriptions") or [],
            open_now=hours.get("openNow"),
        )
        if hours
        else None,
        maps_url=place.get("googleMapsUri"),
        photo_count=len(place["photos"]) if "photos" in place else None,
    )


def mock_business_profile(name: str, location: str | None = None) -> BusinessProfile:
    """Deterministic placeholder used when no Places API key is configured."""
    return BusinessProfile(
        source="mock",
        found=True,
        place_id="mock-place-id",
        name=name,
        address=f"123 Main St, {location}" if location else "123 Main St",
        phone="(555) 010-0000",
        website=None,
        rating=4.2,
        review_count=37,
        categories=["point_of_interest", "establishment"],
        business_status="OPERATIONAL",
        opening_hours=OpeningHours(
            weekday_descriptions=[
                "Monday: 9:00 AM - 5:00 PM",
                "Tuesday: 9:00 AM - 5:00 PM",
                "Wednesday: 9:00 AM - 5:00 PM",
                "Thursday: 9:00 AM - 5:00 PM",
                "Friday: 9:00 AM - 5:00 PM",
                "Saturday: Closed",
                "Sunday: Closed",
            ]
        ),
        maps_url=None,
        photo_count=3,
    )
