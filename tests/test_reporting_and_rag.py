from audit_agent.models import Category, Finding, PageSpeedResult
from audit_agent.rag.ingest import chunk_markdown
from audit_agent.reporting import compute_scores


def _finding(category, severity):
    return Finding(
        title="x", category=category, severity=severity, evidence="e", recommendation="r"
    )


def test_scores_without_findings_are_perfect():
    overall, scores = compute_scores([], {})
    assert overall == 100
    assert scores.seo == scores.local == scores.performance == 100


def test_scores_penalize_by_severity_and_floor_at_zero():
    findings = [_finding("seo", "critical")] * 4 + [_finding("local", "low")]
    overall, scores = compute_scores(findings, {})
    assert scores.seo == 0
    assert scores.local == 96
    assert overall == round(0 * 0.25 + 96 * 0.2 + 100 * 0.2 + 100 * 0.25 + 100 * 0.1)


def test_performance_score_prefers_mobile_measurement():
    perf = {
        "desktop": PageSpeedResult(url="u", strategy="desktop", performance_score=95),
        "mobile": PageSpeedResult(url="u", strategy="mobile", performance_score=30),
    }
    _, scores = compute_scores([], perf)
    assert scores.performance == round(0.7 * 30 + 0.3 * 100)


def test_unassessed_categories_are_excluded_from_overall():
    overall, scores = compute_scores([_finding("performance", "high")], {}, {Category.performance})
    assert scores.performance == 82
    assert scores.seo is None
    assert overall == 82  # weighted over assessed categories only


def test_nothing_assessed_gives_no_overall_score():
    overall, scores = compute_scores([], {}, set())
    assert overall is None
    assert scores.model_dump() == dict.fromkeys(scores.model_dump())


def test_chunk_markdown_splits_on_h2(tmp_path):
    doc = tmp_path / "guide.md"
    doc.write_text("# Guide\n\n## First\nAlpha text.\n\n## Second\nBeta text.\n")
    chunks = chunk_markdown(doc)
    assert [c.section for c in chunks] == ["First", "Second"]
    assert chunks[0].text.startswith("Guide — First")
    assert chunks[0].source == "guide.md"
    assert len({c.id for c in chunks}) == 2


def test_blank_secret_in_env_means_unset(monkeypatch, tmp_path):
    from audit_agent.config import Settings

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "")
    monkeypatch.setenv("PAGESPEED_API_KEY", "  ")
    s = Settings()
    assert s.google_places_api_key is None
    assert s.pagespeed_api_key is None


async def test_parallel_searches_share_one_chroma_client(settings):
    """Regression: parallel tool calls used to race to open the Chroma client on first use."""
    import asyncio
    import subprocess
    import sys

    from audit_agent.rag.retriever import ChromaRetriever

    # Ingest in another process so this process opens Chroma for the first time below,
    # exactly like the API server does.
    script = (
        "from audit_agent.config import Settings; from audit_agent.rag.ingest import ingest; "
        f"ingest(Settings(_env_file=None, chroma_path={str(settings.chroma_path)!r}))"
    )
    await asyncio.to_thread(subprocess.run, [sys.executable, "-c", script], check=True)

    retriever = ChromaRetriever(settings)
    queries = ["title", "LCP", "CTA", "reviews", "schema", "hours", "photos", "CLS"]
    results = await asyncio.gather(*(retriever.search(q, k=1) for q in queries))
    assert all(len(r) == 1 for r in results)


def test_openai_reasoning_models_use_responses_api(tmp_path, monkeypatch):
    from pydantic import SecretStr

    from audit_agent.config import Settings
    from audit_agent.llm import get_chat_model

    monkeypatch.chdir(tmp_path)
    settings = Settings(
        _env_file=None, llm_provider="openai", openai_api_key=SecretStr("sk-test"), llm_model=None
    )
    model = get_chat_model(settings)
    assert model.model_name == "gpt-5.4-mini"
    assert model.use_responses_api is True
    assert model.reasoning_effort == "low"

    settings.llm_model = "gpt-4.1-mini"
    legacy = get_chat_model(settings)
    assert not legacy.use_responses_api and legacy.reasoning_effort is None
