"""LangChain tool wrappers, grouped per agent.

The underlying functions are plain async functions that return Pydantic models, so they can
be unit tested without an LLM. `build_toolkit` binds them to settings and dependencies.
"""

from dataclasses import dataclass

from langchain_core.tools import BaseTool, tool

from audit_agent.config import Settings
from audit_agent.models import BusinessProfile, PageData, PageSpeedResult, Strategy
from audit_agent.rag.retriever import KBChunk, Retriever
from audit_agent.tools import business_profile as _bp
from audit_agent.tools import fetch_page as _fp
from audit_agent.tools import pagespeed as _ps


@dataclass
class Toolkit:
    scraper: list[BaseTool]
    performance: list[BaseTool]
    analyst: list[BaseTool]


def build_toolkit(settings: Settings, retriever: Retriever) -> Toolkit:
    @tool(parse_docstring=True)
    async def fetch_page(url: str) -> PageData:
        """Fetch a web page and extract its title, meta description, headings, calls to action,
        contact information and schema.org markup.

        Args:
            url: Absolute http(s) URL of the page to fetch.
        """
        return await _fp.fetch_page(url, settings=settings)

    @tool(parse_docstring=True)
    async def get_business_profile(name: str, location: str | None = None) -> BusinessProfile:
        """Look up the business's Google Business Profile (rating, reviews, hours, categories,
        phone, address) through the Google Places API.

        Args:
            name: Business name.
            location: City/region to disambiguate the search, e.g. "Austin, TX".
        """
        return await _bp.get_business_profile(name, location, settings=settings)

    @tool(parse_docstring=True)
    async def check_page_speed(url: str, strategy: Strategy = "mobile") -> PageSpeedResult:
        """Run Google PageSpeed Insights for a URL. Returns the Lighthouse performance score,
        Core Web Vitals (lab and real-user field data) and the top improvement opportunities.

        Args:
            url: Absolute URL to test.
            strategy: Device profile to emulate: "mobile" or "desktop".
        """
        return await _ps.check_page_speed(url, strategy, settings=settings)

    @tool(parse_docstring=True)
    async def search_best_practices(query: str) -> list[KBChunk]:
        """Search the marketing best-practices knowledge base (local SEO, Google Business
        Profile, page speed / Core Web Vitals, conversion and CTAs).

        Args:
            query: What to look up, e.g. "ideal meta description length".
        """
        return await retriever.search(query)

    return Toolkit(
        scraper=[fetch_page, get_business_profile],
        performance=[check_page_speed],
        analyst=[search_best_practices],
    )
