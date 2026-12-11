# audit-agent

[![CI](https://github.com/roxanneypr/audit-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/roxanneypr/audit-agent/actions/workflows/ci.yml)

A multi-agent system that runs a **marketing audit** of a local business website with minimal
human input. Give it a URL, plus a business name and location if you have them. A team of LLM
agents gathers data, compares it against a best-practices knowledge base (RAG), and returns a
structured audit report as JSON and Markdown.

**Stack:** Python 3.12 · uv · LangGraph · LangChain (OpenAI / Anthropic) · Chroma · FastAPI ·
Streamlit · Pydantic v2 · httpx + BeautifulSoup · pytest · ruff

## Sample run

Live audit of [kariton.com.ph](https://www.kariton.com.ph/), a gelato shop in Metro Manila,
in the Streamlit demo (`gpt-5.4-mini`, 57 seconds):

![Streamlit demo: audit of kariton.com.ph](docs/sample-run-kariton.png)

- **Findings** cite real evidence ("18 images total and 11 are missing alt attributes") and
  the knowledge-base document behind each one. Checks the site passes are listed separately
  under "What is working well".
- No business name was given, so the Google Business Profile was **not checked**. The report
  says so under "What this audit could not check" and does not guess.

A second live run on the same site (64 seconds) is saved in full: the
[Markdown report](docs/sample-report-kariton.md) and the
[JSON report with the agent trace](docs/sample-report-kariton.json). Its trace shows the
agents' own decisions:

```
supervisor  → scraper       fetch_page(https://www.kariton.com.ph/)
supervisor  → performance   check_page_speed(mobile), check_page_speed(desktop)   # in parallel
supervisor  → analyst       search_best_practices × 6                             # own queries
supervisor  → report        write_report (overall 95)
```

The two runs report different findings; see [Known limitations](#known-limitations).

## Architecture

```mermaid
flowchart LR
    START((start)) --> S{Supervisor<br/>LLM handoff tools}
    S -->|transfer_to_scraper| SC[Scraper Agent<br/>fetch_page<br/>get_business_profile]
    S -->|transfer_to_performance| P[Performance Agent<br/>check_page_speed]
    S -->|transfer_to_analyst| A[Analyst Agent<br/>search_best_practices]
    S -->|transfer_to_report| R[Report Agent]
    SC --> S
    P --> S
    A --> S
    A -. RAG .-> KB[(Chroma<br/>knowledge base)]
    R --> END((end))
```

| Agent | Tools | Output |
|---|---|---|
| **Supervisor** | `transfer_to_scraper`, `transfer_to_performance`, `transfer_to_analyst`, `transfer_to_report` | The next agent to run |
| **Scraper** | `fetch_page(url)`: title, meta, headings, CTAs, contact info, schema.org markup · `get_business_profile(name, location)`: Google Places API (New) | `PageData`, `BusinessProfile` |
| **Performance** | `check_page_speed(url, strategy)`: Google PageSpeed Insights (Lighthouse scores, Core Web Vitals, real-user field data) | `PageSpeedResult` per strategy |
| **Analyst** | `search_best_practices(query)`: retrieval from the Chroma knowledge base | `AnalysisResult`: findings with severity, evidence and sources, plus strengths |
| **Report** | none (writes structured output) | `AuditReport` (JSON) and its Markdown rendering |

How it works:

- **The supervisor** routes by calling one handoff tool, with forced tool choice. The LLM
  decides the order. It sees a compact progress summary built from the typed state (what has
  been collected, which errors occurred), not a growing chat transcript. Handoffs to agents
  that have reached their visit limit are not offered.
- **Each worker agent** runs its own tool-calling loop (`agents/base.py::run_tool_loop`). The
  LLM decides which tools to call and with what arguments: whether to look up the business
  profile, whether to test mobile and desktop, what to search the knowledge base for. Parallel
  tool calls run concurrently.
- **Shared typed state** (`graph/state.py::AuditState`, a Pydantic model) holds the request,
  each tool's typed output, the findings and the report, plus append-only `trace` and `errors`
  logs.
- **Structured outputs** (`AnalysisResult`, `ReportNarrative`) use a forced tool call that
  Pydantic validates. This works the same way on OpenAI and Anthropic.

### Design decisions

| Decision | Why |
|---|---|
| Scores are computed in code (`reporting.py`). The LLM writes only the narrative. | Reproducible, explainable scoring. An LLM inventing "72/100" is not auditable. |
| Coverage-aware scoring: a category with no collected data shows "not assessed" and is left out of the overall score. | A blocked fetch must not turn into a perfect SEO score, or into findings about a site the agent never saw. |
| Data gaps (bot-protected sites, missing API keys, failed tools) are listed in a "could not check" section built from state. Mock data is never shown to the Analyst. | Missing data is a limitation of the audit, not a defect of the business. |
| `fetch_page` detects bot-verification and error pages and fails clearly. | Otherwise a "Human Verification" page gets audited as if it were the homepage. This happened during development and produced a false "critical" finding. |
| Tool failures go back to the LLM as `ToolMessage` errors and are also recorded in state. | The agent can retry or work around the failure, and the report lists the gaps. |
| Guardrails: supervisor step cap, at most 2 visits per agent, per-agent iteration cap, recursion limit. | The graph always terminates, and it does not retry permanent errors such as HTTP 403 in a loop. |
| Structured-output calls retry once, with the validation error fed back to the model. | Robust against occasional malformed LLM output. |
| Tools are plain async functions wrapped as LangChain tools. | They are unit tested without an LLM; LangChain is only the adapter. |
| SSRF guard on `fetch_page`: scheme check, private/loopback/link-local IPs blocked, every redirect hop re-checked. | The API fetches URLs supplied by users. |
| Google Places API, not scraping Google. | Compliant with Google's terms and stable. Without a key, the profile is reported as not checked. |
| Local ONNX embeddings by default. | RAG works with no extra API key. Set `AUDIT_EMBEDDING_PROVIDER=openai` to switch. |
| OpenAI reasoning models are called through the Responses API at `low` reasoning effort. | Newer models reject function tools combined with reasoning effort on Chat Completions. `low` effort cut audit time from about 5 minutes to about 1 minute. |

## Requirements

- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- An LLM API key: **OpenAI** or **Anthropic**
- A **PageSpeed Insights** API key: free from Google Cloud Console. Enable "PageSpeed Insights
  API", then create a key under Credentials.
- Optional: a **Google Places API (New)** key for real Google Business Profile data. This
  requires billing on the Google Cloud project.

## Quickstart

```bash
uv sync                               # Python + all dependencies
cp .env.example .env                  # then fill in your keys (see Configuration)
uv run python scripts/ingest_kb.py    # embed knowledge_base/*.md into .chroma/
```

The first ingest downloads the local embedding model (about 80 MB).

### Streamlit demo

```bash
uv run --group demo streamlit run demo/app.py
```

Open http://localhost:8501, enter a URL and watch the agents work: each supervisor handoff and
tool call appears as it happens. Results show the scores, findings with evidence, the action
plan, the raw collected data and the full agent trace, with Markdown and JSON downloads. The
demo runs the graph in-process; the FastAPI service is the production entry point.

### API

```bash
uv run uvicorn audit_agent.api.app:app --reload

curl -s localhost:8000/health
curl -s -X POST localhost:8000/audits \
  -H 'content-type: application/json' \
  -d '{"url": "https://www.kariton.com.ph/", "business_name": "Kariton", "location": "Taguig"}' \
  | jq -r .report.markdown
```

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness, and whether the LLM is configured. Returns `degraded` with a reason if not. |
| `POST` | `/audits` | Body `{url, business_name?, location?}`. Runs the graph synchronously (about 1 minute) and returns an `AuditRecord`: status, report, agent trace and errors. A failed run still returns its partial trace. |
| `GET` | `/audits/{id}` | Fetch a past audit from the in-memory store. |

Interactive API docs are at http://localhost:8000/docs.

### Docker

```bash
docker build -t audit-agent .
docker run --env-file .env -p 8000:8000 audit-agent
```

The image builds the vector index at build time and runs as a non-root user.

## Configuration

Settings live in `src/audit_agent/config.py` (pydantic-settings) and are read from the
environment or `.env`. See `.env.example`.

| Variable | Default | Description |
|---|---|---|
| `AUDIT_LLM_PROVIDER` | `anthropic` | `openai` or `anthropic` |
| `AUDIT_LLM_MODEL` | `gpt-5.4-mini` / `claude-sonnet-5-5` | Override the model for the chosen provider |
| `AUDIT_LLM_REASONING_EFFORT` | `low` | OpenAI reasoning models only: `minimal`, `low`, `medium` or `high` |
| `AUDIT_LLM_TEMPERATURE` | unset | Leave unset for models that only accept their default |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | none | The key for the chosen provider |
| `PAGESPEED_API_KEY` | none | Keyless calls share a global Google quota and often fail with HTTP 429 |
| `GOOGLE_PLACES_API_KEY` | none | Without it, the business profile is reported as not checked |
| `AUDIT_EMBEDDING_PROVIDER` | `default` | `default` (local ONNX MiniLM) or `openai` |
| `AUDIT_MAX_SUPERVISOR_STEPS` | `10` | Maximum number of routing decisions per audit |
| `AUDIT_MAX_AGENT_VISITS` | `2` | How many times the supervisor may send work to the same agent |
| `AUDIT_MAX_AGENT_ITERATIONS` | `6` | Maximum LLM turns inside one agent's tool loop |

An empty value such as `GOOGLE_PLACES_API_KEY=` counts as "not configured".

## Project layout

```
src/audit_agent/
  config.py            settings (pydantic-settings)
  llm.py               provider factory: OpenAI | Anthropic
  models/              Pydantic schemas: page data, PageSpeed, findings, report
  tools/               fetch_page, check_page_speed, get_business_profile, SSRF guard,
                       LangChain tool wrappers (build_toolkit)
  agents/              supervisor, scraper/performance/analyst workers, report agent,
                       prompts, base.py (tool loop + structured output with retry)
  graph/               AuditState and graph wiring (builder.py)
  rag/                 Markdown chunking/ingest, Chroma retriever
  reporting.py         coverage-aware scoring and Markdown rendering
  api/                 FastAPI app, routes, in-memory store
demo/app.py            Streamlit demo with a live agent trace
knowledge_base/        best-practice docs: local SEO, Google Business Profile,
                       page speed / Core Web Vitals, conversion and CTAs
scripts/ingest_kb.py   build the vector index
docs/                  sample run: screenshot, Markdown and JSON reports
tests/                 tool tests (HTTP mocked), graph tests (scripted fake LLM), API tests
```

## Testing

```bash
uv run pytest            # 45 tests, no API keys needed
uv run ruff check .      # lint
uv run ruff format .     # format
```

- **Tool tests** mock HTTP with `httpx.MockTransport`. They cover HTML extraction, redirects,
  SSRF blocking, bot-challenge detection, PageSpeed parsing, and Places API calls and errors.
- **Graph tests** use `tests/fakes.py::ScriptedChatModel`, a fake chat model that supports
  `bind_tools`, so the production code paths (tool loops, forced tool choice, handoffs) run
  against scripted LLM turns. They check that tools ran with the arguments the LLM chose, that
  outputs landed in typed state, and that the failure cases behave correctly: tool errors,
  step and visit caps, invalid routing, structured-output retry, partial state on failure,
  and "not assessed" scoring.
- **A regression test** for a race condition in parallel knowledge-base searches. It fails
  without the fix. This is the only test that touches the network: it downloads the local
  embedding model (about 80 MB) on its first run.
- **CI** (GitHub Actions) runs lint, format check and the full test suite on Python 3.11 and
  3.12 for every push and pull request.

## Known limitations

- **Findings vary between runs.** The same site can get different findings from one run to
  the next: compare the screenshot with the full sample report. Scores are deterministic
  given the findings, but the LLM chooses which findings to report. Deterministic rule checks
  for objective facts (see Roadmap) would make the core findings stable.
- **Bot-protected sites** (Cloudflare and similar) cannot be fetched. The audit detects this
  and reports what it could not check, rather than working around the protection.
- **Only the homepage** (plus at most one extra page) is analyzed.
- **Live testing so far used OpenAI `gpt-5.4-mini`.** Anthropic is supported through the same
  interface but has not been run against the live API yet.
- **The API runs synchronously and keeps audits in memory.** Results are lost on restart.

## Roadmap

- **Deterministic checks:** rule-based checks for objective facts (missing alt text, title
  length, missing schema, Core Web Vitals thresholds) feed the Analyst. The LLM then explains
  and prioritizes them instead of having to spot them, which makes findings consistent
  between runs.
- **Evaluation harness:** golden sites with expected findings, measuring precision and recall
  of findings across runs and models.
- **Async jobs:** `POST /audits` returns 202 and the client polls. Progress streams over SSE
  from LangGraph events.
- **Persistence:** SQLite or Postgres, plus a LangGraph checkpointer for resumable runs.
- **More data:** a sitemap crawl, competitors from the Places API, review analysis, and a
  larger knowledge base.
- **Observability:** tracing with LangSmith or OpenTelemetry.
