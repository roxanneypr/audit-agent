import json
from pathlib import Path

import pytest

from audit_agent.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Isolated settings: no API keys, no .env file."""
    return Settings(
        _env_file=None,
        anthropic_api_key=None,
        openai_api_key=None,
        google_places_api_key=None,
        pagespeed_api_key=None,
        chroma_path=tmp_path / "chroma",
    )


@pytest.fixture
def sample_html() -> str:
    return (FIXTURES / "sample_page.html").read_text()


@pytest.fixture
def pagespeed_payload() -> dict:
    return json.loads((FIXTURES / "pagespeed_mobile.json").read_text())


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    """Resolve every hostname to a public IP so the SSRF guard never hits real DNS."""

    async def fake_resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr("audit_agent.tools.http._resolve_host", fake_resolve)
