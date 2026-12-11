from fastapi.testclient import TestClient

from audit_agent.api.app import create_app
from audit_agent.graph.builder import build_graph
from tests.fakes import ScriptedChatModel, ai_calls, tool_call
from tests.test_graph import NARRATIVE, Recorder, make_toolkit


def make_client(settings, responses) -> TestClient:
    app = create_app()
    llm = ScriptedChatModel(responses=responses)
    app.state.graph = build_graph(llm, settings=settings, toolkit=make_toolkit(Recorder()))
    return TestClient(app)


def test_health(settings):
    with make_client(settings, []) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_create_and_get_audit(settings):
    responses = [
        ai_calls(tool_call("transfer_to_report", reason="quick")),
        ai_calls(tool_call("ReportNarrative", **NARRATIVE)),
    ]
    with make_client(settings, responses) as client:
        resp = client.post(
            "/audits", json={"url": "https://smith.example", "business_name": "Smith"}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["report"]["business_name"] == "Smith"
        assert body["report"]["markdown"].startswith("# Marketing Audit")

        fetched = client.get(f"/audits/{body['id']}")
        assert fetched.status_code == 200
        assert fetched.json()["id"] == body["id"]

        assert client.get("/audits/does-not-exist").status_code == 404


def test_invalid_url_rejected(settings):
    with make_client(settings, []) as client:
        assert client.post("/audits", json={"url": "not a url"}).status_code == 422


def test_degraded_without_llm_credentials(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # so a developer's local .env is not picked up
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from audit_agent.config import get_settings

    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            health = client.get("/health").json()
            assert health["status"] == "degraded"
            assert "OPENAI_API_KEY" in health["detail"]
            assert client.post("/audits", json={"url": "https://smith.example"}).status_code == 503
    finally:
        get_settings.cache_clear()
