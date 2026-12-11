"""Schemas produced by the Scraper Agent's tools."""

from typing import Literal

from pydantic import BaseModel, Field


class CallToAction(BaseModel):
    text: str
    href: str | None = None
    kind: Literal["button", "link", "phone", "email", "form"] = "link"


class ContactInfo(BaseModel):
    phones: list[str] = Field(default_factory=list)
    emails: list[str] = Field(default_factory=list)
    addresses: list[str] = Field(default_factory=list)
    has_contact_form: bool = False


class SchemaMarkup(BaseModel):
    types: list[str] = Field(default_factory=list, description="e.g. LocalBusiness, Organization")
    json_ld_blocks: int = 0
    has_microdata: bool = False
    invalid_json_ld_blocks: int = 0


class Headings(BaseModel):
    h1: list[str] = Field(default_factory=list)
    h2: list[str] = Field(default_factory=list)
    h3: list[str] = Field(default_factory=list)


class PageData(BaseModel):
    """Structured on-page facts extracted from one URL."""

    url: str
    final_url: str
    status_code: int
    is_https: bool
    title: str | None = None
    meta_description: str | None = None
    canonical_url: str | None = None
    lang: str | None = None
    has_viewport_meta: bool = False
    open_graph: dict[str, str] = Field(default_factory=dict)
    headings: Headings = Field(default_factory=Headings)
    ctas: list[CallToAction] = Field(default_factory=list)
    contact: ContactInfo = Field(default_factory=ContactInfo)
    schema_markup: SchemaMarkup = Field(default_factory=SchemaMarkup)
    word_count: int = 0
    image_count: int = 0
    images_missing_alt: int = 0


class OpeningHours(BaseModel):
    weekday_descriptions: list[str] = Field(default_factory=list)
    open_now: bool | None = None


class BusinessProfile(BaseModel):
    """Google Business Profile data, via the Google Places API (New)."""

    source: Literal["google_places", "mock"]
    found: bool
    place_id: str | None = None
    name: str | None = None
    address: str | None = None
    phone: str | None = None
    website: str | None = None
    rating: float | None = None
    review_count: int | None = None
    categories: list[str] = Field(default_factory=list)
    business_status: str | None = None
    opening_hours: OpeningHours | None = None
    maps_url: str | None = None
    photo_count: int | None = None
