"""`fetch_page`: download a URL and extract the on-page facts a marketing audit needs."""

import json
import re
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag

from audit_agent.config import Settings, get_settings
from audit_agent.models import (
    CallToAction,
    ContactInfo,
    Headings,
    PageData,
    SchemaMarkup,
)
from audit_agent.tools.http import build_client, ensure_public_url

MAX_REDIRECTS = 5
MAX_CTAS = 25
MAX_HEADINGS = 20

CTA_PATTERN = re.compile(
    r"\b(call|contact|book|schedule|quote|estimate|buy|shop|order|sign ?up|subscribe|"
    r"get started|request|reserve|appointment|apply|join|download|try|free|start)\b",
    re.IGNORECASE,
)
CTA_CLASS_PATTERN = re.compile(r"\b(btn|button|cta)\b", re.IGNORECASE)
PHONE_PATTERN = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b")
# Interstitials served by bot-protection services instead of the real page.
CHALLENGE_PATTERN = re.compile(
    r"human verification|just a moment|attention required|verify you are human|"
    r"are you a robot|access denied|checking your browser|captcha|ddos protection",
    re.IGNORECASE,
)
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


class FetchError(RuntimeError):
    pass


class BlockedByBotProtectionError(FetchError):
    """The site served a bot-verification page instead of its content."""


async def fetch_page(
    url: str,
    *,
    client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> PageData:
    """Fetch `url` (following redirects safely) and parse it into `PageData`."""
    settings = settings or get_settings()
    owns_client = client is None
    client = client or build_client(settings)
    try:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            await ensure_public_url(current)
            async with client.stream("GET", current, follow_redirects=False) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise FetchError(f"Redirect without Location header from {current}")
                    current = urljoin(current, location)
                    continue
                content_type = resp.headers.get("content-type", "")
                if "html" not in content_type.lower():
                    raise FetchError(f"Expected HTML but got {content_type or 'unknown'!r}")
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) >= settings.max_html_bytes:
                        break
                html = body.decode(resp.encoding or "utf-8", errors="replace")
                _raise_if_unusable(html, resp.status_code, current)
                return parse_html(
                    html, url=url, final_url=str(resp.url), status_code=resp.status_code
                )
        raise FetchError(f"Too many redirects starting at {url}")
    finally:
        if owns_client:
            await client.aclose()


def parse_html(html: str, *, url: str, final_url: str, status_code: int = 200) -> PageData:
    """Pure HTML-to-`PageData` extraction. No network access."""
    soup = BeautifulSoup(html, "lxml")
    schema = _extract_schema(soup)
    text = _visible_text(soup)
    images = soup.find_all("img")

    return PageData(
        url=url,
        final_url=final_url,
        status_code=status_code,
        is_https=final_url.startswith("https://"),
        title=_clean(soup.title.get_text()) if soup.title else None,
        meta_description=_meta(soup, name="description"),
        canonical_url=_canonical(soup, final_url),
        lang=(soup.html.get("lang") if soup.html else None) or None,
        has_viewport_meta=_meta(soup, name="viewport") is not None,
        open_graph=_open_graph(soup),
        headings=Headings(h1=_texts(soup, "h1"), h2=_texts(soup, "h2"), h3=_texts(soup, "h3")),
        ctas=_extract_ctas(soup, final_url),
        contact=_extract_contact(soup, text, schema["addresses"]),
        schema_markup=SchemaMarkup(
            types=schema["types"],
            json_ld_blocks=schema["blocks"],
            invalid_json_ld_blocks=schema["invalid"],
            has_microdata=schema["microdata"],
        ),
        word_count=len(text.split()),
        image_count=len(images),
        images_missing_alt=sum(1 for img in images if not (img.get("alt") or "").strip()),
    )


# --- helpers -------------------------------------------------------------------


def _raise_if_unusable(html: str, status_code: int, url: str) -> None:
    """Never let an error or bot-challenge page be analyzed as if it were the site."""
    head = BeautifulSoup(html[:20_000], "lxml")
    title = _clean(head.title.get_text()) if head.title else ""
    probe = f"{title} {_clean(head.get_text(' '))[:500]}"
    if CHALLENGE_PATTERN.search(probe):
        raise BlockedByBotProtectionError(
            f"{url} returned a bot-verification page (HTTP {status_code}, title {title!r}). "
            "On-page data is unavailable to automated fetching; real visitors likely see the "
            "normal site. This is a data-collection limitation, not a website defect."
        )
    if status_code >= 400:
        raise FetchError(f"{url} returned HTTP {status_code} (title {title!r}).")


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _meta(soup: BeautifulSoup, *, name: str) -> str | None:
    tag = soup.find("meta", attrs={"name": re.compile(f"^{name}$", re.IGNORECASE)})
    if isinstance(tag, Tag) and tag.get("content") is not None:
        return _clean(str(tag["content"]))
    return None


def _canonical(soup: BeautifulSoup, base: str) -> str | None:
    link = soup.find("link", rel=lambda v: v and "canonical" in v)
    if isinstance(link, Tag) and link.get("href"):
        return urljoin(base, str(link["href"]))
    return None


def _open_graph(soup: BeautifulSoup) -> dict[str, str]:
    og: dict[str, str] = {}
    for tag in soup.find_all("meta", attrs={"property": re.compile(r"^og:")}):
        if tag.get("content"):
            og[str(tag["property"])[3:]] = _clean(str(tag["content"]))
    return og


def _texts(soup: BeautifulSoup, tag_name: str) -> list[str]:
    texts = [_clean(t.get_text(" ")) for t in soup.find_all(tag_name)]
    return [t for t in texts if t][:MAX_HEADINGS]


def _visible_text(soup: BeautifulSoup) -> str:
    body = soup.body or soup
    clone = BeautifulSoup(str(body), "lxml")
    for tag in clone(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    return _clean(clone.get_text(" "))


def _extract_ctas(soup: BeautifulSoup, base: str) -> list[CallToAction]:
    ctas: list[CallToAction] = []
    seen: set[tuple[str, str | None]] = set()

    def add(text: str, href: str | None, kind: str) -> None:
        text = _clean(text)[:120]
        key = (text.lower(), href)
        if text and key not in seen and len(ctas) < MAX_CTAS:
            seen.add(key)
            ctas.append(CallToAction(text=text, href=href, kind=kind))  # type: ignore[arg-type]

    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        text = a.get_text(" ") or str(a.get("aria-label") or "")
        classes = " ".join(a.get("class") or [])
        if href.lower().startswith("tel:"):
            add(text or href[4:], href, "phone")
        elif href.lower().startswith("mailto:"):
            add(text or href[7:], href, "email")
        elif CTA_CLASS_PATTERN.search(classes):
            add(text, urljoin(base, href), "button")
        elif CTA_PATTERN.search(text) and len(text) <= 60:
            add(text, urljoin(base, href), "link")

    for button in soup.find_all("button"):
        if button.get("type") not in ("reset",):
            add(button.get_text(" ") or str(button.get("aria-label") or ""), None, "button")
    for submit in soup.find_all("input", attrs={"type": "submit"}):
        add(str(submit.get("value") or "Submit"), None, "form")
    return ctas


def _extract_contact(soup: BeautifulSoup, text: str, schema_addresses: list[str]) -> ContactInfo:
    phones: list[str] = []
    emails: list[str] = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if href.lower().startswith("tel:"):
            phones.append(href[4:].strip())
        elif href.lower().startswith("mailto:"):
            emails.append(href[7:].split("?")[0].strip())
    phones += PHONE_PATTERN.findall(text)
    emails += EMAIL_PATTERN.findall(text)

    addresses = list(schema_addresses)
    addresses += [_clean(a.get_text(" ")) for a in soup.find_all("address")]

    has_form = any(
        form.find("textarea") or form.find("input", attrs={"type": "email"})
        for form in soup.find_all("form")
    )
    return ContactInfo(
        phones=_dedupe(phones, key=lambda p: re.sub(r"\D", "", p)[-10:]),
        emails=_dedupe(emails, key=str.lower),
        addresses=_dedupe([a for a in addresses if a], key=str.lower),
        has_contact_form=has_form,
    )


def _extract_schema(soup: BeautifulSoup) -> dict[str, Any]:
    types: list[str] = []
    addresses: list[str] = []
    blocks = invalid = 0

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            t = node.get("@type")
            for name in t if isinstance(t, list) else [t]:
                if isinstance(name, str):
                    types.append(name)
            addr = node.get("address")
            if isinstance(addr, dict):
                parts = [
                    addr.get(k)
                    for k in (
                        "streetAddress",
                        "addressLocality",
                        "addressRegion",
                        "postalCode",
                    )
                ]
                joined = ", ".join(str(p) for p in parts if p)
                if joined:
                    addresses.append(joined)
            elif isinstance(addr, str):
                addresses.append(addr)
            for value in node.values():
                if isinstance(value, dict | list):
                    walk(value)

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        blocks += 1
        try:
            walk(json.loads(script.string or script.get_text() or ""))
        except json.JSONDecodeError:
            invalid += 1

    microdata = False
    for el in soup.find_all(attrs={"itemtype": True}):
        microdata = True
        types.append(str(el["itemtype"]).rstrip("/").rsplit("/", 1)[-1])

    return {
        "types": _dedupe(types, key=str),
        "addresses": addresses,
        "blocks": blocks,
        "invalid": invalid,
        "microdata": microdata,
    }


def _dedupe(items: list[str], *, key) -> list[str]:
    seen: set = set()
    out: list[str] = []
    for item in items:
        k = key(item)
        if k and k not in seen:
            seen.add(k)
            out.append(item)
    return out
