import httpx
import pytest

from audit_agent.tools.fetch_page import (
    BlockedByBotProtectionError,
    FetchError,
    fetch_page,
    parse_html,
)
from audit_agent.tools.http import UnsafeURLError


def test_parse_html_extracts_on_page_facts(sample_html):
    page = parse_html(sample_html, url="https://smith.example", final_url="https://smith.example/")

    assert page.title == "Smith Plumbing | Emergency Plumber in Austin, TX"
    assert page.meta_description.startswith("24/7 emergency plumbing")
    assert page.canonical_url == "https://smith.example/"
    assert page.lang == "en"
    assert page.has_viewport_meta
    assert page.is_https
    assert page.open_graph == {"title": "Smith Plumbing"}
    assert page.headings.h1 == ["Emergency Plumber in Austin"]
    assert page.headings.h2 == ["Our Services", "Reviews"]

    cta_texts = {c.text: c.kind for c in page.ctas}
    assert cta_texts["Call (512) 555-0142"] == "phone"
    assert cta_texts["Get a Free Quote"] == "button"
    assert cta_texts["Book an appointment"] == "link"
    assert cta_texts["Send message"] == "form"
    assert "About us" not in cta_texts

    # tel: link and the plain-text number are the same phone, so it is deduplicated
    assert page.contact.phones == ["+15125550142"]
    assert page.contact.emails == ["hello@smithplumbing.example"]
    assert page.contact.addresses == ["100 Congress Ave, Austin, TX, 78701"]
    assert page.contact.has_contact_form

    assert page.schema_markup.types == ["Plumber", "PostalAddress"]
    assert page.schema_markup.json_ld_blocks == 2
    assert page.schema_markup.invalid_json_ld_blocks == 1

    assert page.image_count == 3
    assert page.images_missing_alt == 2
    assert "tracking" not in str(page.word_count)  # script text excluded from word count
    assert 0 < page.word_count < 80


def test_parse_html_handles_bare_page():
    page = parse_html(
        "<html><body>hi</body></html>", url="http://x.example", final_url="http://x.example"
    )
    assert page.title is None
    assert page.meta_description is None
    assert not page.is_https
    assert not page.has_viewport_meta
    assert page.ctas == []


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_fetch_page_follows_redirects(sample_html, settings):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.scheme == "http":
            return httpx.Response(301, headers={"location": "https://smith.example/"})
        return httpx.Response(200, text=sample_html, headers={"content-type": "text/html"})

    async with _client(handler) as client:
        page = await fetch_page("http://smith.example", client=client, settings=settings)

    assert seen == ["http://smith.example", "https://smith.example/"]
    assert page.url == "http://smith.example"
    assert page.final_url == "https://smith.example/"
    assert page.is_https
    assert page.status_code == 200


async def test_fetch_page_rejects_non_html(settings):
    def handler(request):
        return httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})

    async with _client(handler) as client:
        with pytest.raises(FetchError, match="Expected HTML"):
            await fetch_page("https://smith.example/file", client=client, settings=settings)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000",
        "http://127.0.0.1/",
        "http://10.0.0.5/admin",
        "http://169.254.169.254/latest",
        "file:///etc/passwd",
    ],
)
async def test_fetch_page_blocks_private_targets(url, settings):
    def handler(request):  # pragma: no cover - must never be reached
        raise AssertionError("request should have been blocked")

    async with _client(handler) as client:
        with pytest.raises(UnsafeURLError):
            await fetch_page(url, client=client, settings=settings)


async def test_fetch_page_blocks_redirect_to_private_ip(settings):
    def handler(request):
        return httpx.Response(302, headers={"location": "http://192.168.1.1/"})

    async with _client(handler) as client:
        with pytest.raises(UnsafeURLError):
            await fetch_page("https://smith.example", client=client, settings=settings)


@pytest.mark.parametrize(
    ("status", "html"),
    [
        (
            405,
            "<title>Human Verification</title><body><h1>JavaScript is disabled</h1></body>",
        ),
        (
            200,
            "<title>Just a moment...</title><body>Checking your browser</body>",
        ),
        (
            403,
            "<title>Attention Required! | Cloudflare</title><body></body>",
        ),
    ],
)
async def test_fetch_page_detects_bot_protection(status, html, settings):
    def handler(request):
        return httpx.Response(status, text=html, headers={"content-type": "text/html"})

    async with _client(handler) as client:
        with pytest.raises(BlockedByBotProtectionError, match="not a website defect"):
            await fetch_page("https://smith.example", client=client, settings=settings)


async def test_fetch_page_rejects_error_status(settings):
    def handler(request):
        return httpx.Response(
            404, text="<title>Not Found</title>", headers={"content-type": "text/html"}
        )

    async with _client(handler) as client:
        with pytest.raises(FetchError, match="HTTP 404"):
            await fetch_page("https://smith.example/missing", client=client, settings=settings)
