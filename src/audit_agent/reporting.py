"""Deterministic scoring and Markdown rendering for audit reports.

Scores are computed in code (not by the LLM) so they are reproducible and explainable.
"""

from audit_agent.models import AuditReport, Category, CategoryScores, Finding, PageSpeedResult

SEVERITY_PENALTY = {"critical": 30, "high": 18, "medium": 10, "low": 4}
CATEGORY_WEIGHTS = {
    Category.seo: 0.25,
    Category.local: 0.20,
    Category.performance: 0.20,
    Category.conversion: 0.25,
    Category.technical: 0.10,
}
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def assessed_categories(
    *, has_page: bool, has_real_profile: bool, has_pagespeed: bool, findings: list[Finding]
) -> set[Category]:
    """A category gets a score only if we collected the data needed to judge it."""
    assessed: set[Category] = set()
    if has_page:
        assessed |= {Category.seo, Category.conversion, Category.local, Category.technical}
    if has_real_profile:
        assessed.add(Category.local)
    if has_pagespeed:
        assessed |= {Category.performance, Category.technical}
    return assessed | {f.category for f in findings}


def compute_scores(
    findings: list[Finding],
    performance: dict[str, PageSpeedResult],
    assessed: set[Category] | None = None,
) -> tuple[int | None, CategoryScores]:
    assessed = set(Category) if assessed is None else assessed
    scores: dict[Category, int] = {}
    for category in assessed:
        penalty = sum(SEVERITY_PENALTY[f.severity] for f in findings if f.category == category)
        scores[category] = max(0, 100 - penalty)

    # Prefer the measured Lighthouse score for performance (mobile first), blended with findings.
    measured = next(
        (
            performance[s].performance_score
            for s in ("mobile", "desktop")
            if s in performance and performance[s].performance_score is not None
        ),
        None,
    )
    if measured is not None and Category.performance in scores:
        scores[Category.performance] = round(0.7 * measured + 0.3 * scores[Category.performance])

    weight = sum(CATEGORY_WEIGHTS[c] for c in scores)
    overall = (
        round(sum(v * CATEGORY_WEIGHTS[c] for c, v in scores.items()) / weight) if weight else None
    )
    return overall, CategoryScores(**{c.value: v for c, v in scores.items()})


def sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: SEVERITY_ORDER[f.severity])


def render_markdown(report: AuditReport) -> str:
    title = report.business_name or report.url
    lines = [
        f"# Marketing Audit: {title}",
        "",
        f"**URL:** {report.url}  ",
        f"**Generated:** {report.generated_at:%Y-%m-%d %H:%M UTC}  ",
        "**Overall score:** "
        + (f"{report.overall_score}/100" if report.overall_score is not None else "not assessed"),
        "",
        "## Executive summary",
        "",
        report.executive_summary,
        "",
        "## Scores",
        "",
        "| Category | Score |",
        "|---|---|",
        *[
            f"| {name.title()} | {value if value is not None else 'not assessed'} |"
            for name, value in report.scores.model_dump().items()
        ],
        "",
        "## Findings",
        "",
    ]
    if not report.findings:
        lines.append("_No issues found._")
    for i, f in enumerate(report.findings, 1):
        lines += [
            f"### {i}. {f.title}",
            "",
            f"**Severity:** {f.severity.value} · **Category:** {f.category.value}",
            "",
            f"- **Evidence:** {f.evidence}",
            f"- **Recommendation:** {f.recommendation}",
        ]
        if f.kb_sources:
            lines.append(f"- **Sources:** {', '.join(f.kb_sources)}")
        lines.append("")
    if report.strengths:
        lines += ["## What is working well", "", *[f"- {x}" for x in report.strengths], ""]
    lines += ["## Recommended action plan", ""]
    for r in sorted(report.recommendations, key=lambda r: r.priority):
        lines.append(f"{r.priority}. **{r.action}**: {r.expected_impact} _(effort: {r.effort})_")
    if report.limitations:
        lines += [
            "",
            "## What this audit could not check",
            "",
            *[f"- {x}" for x in report.limitations],
        ]
    if report.data_sources:
        lines += ["", "## Data sources", "", *[f"- {s}" for s in report.data_sources]]
    return "\n".join(lines) + "\n"
