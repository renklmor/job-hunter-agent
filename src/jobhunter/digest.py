"""Render results.

Two levels of detail:
- `summary`: stats and a table of roles. Safe for public CI logs.
- `markdown` / `html_email`: adds the LLM's reasons and the cover-letter drafts,
  which are derived from the private profile. These go to local files or email only.
"""

from __future__ import annotations

import html
from datetime import date

from .models import Result

BADGE = {"apply": "🟢 apply", "maybe": "🟡 maybe", "skip": "⚪ skip"}


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _funnel(stats: dict[str, int], cost: str | None) -> str:
    line = (
        f"{stats.get('fetched', 0)} fetched → {stats.get('new', 0)} new → "
        f"{stats.get('prefiltered', 0)} dropped by rules → {stats.get('scored', 0)} scored by the LLM → "
        f"{stats.get('shown', 0)} shown."
    )
    if stats.get("deferred"):
        line += f" {stats['deferred']} deferred to the next run (per-run cap)."
    problems = []
    if stats.get("source_errors"):
        problems.append(f"{stats['source_errors']} of {stats.get('queries', 0)} source queries failed")
    if stats.get("score_errors"):
        problems.append(f"{stats['score_errors']} postings could not be scored")
    if problems:
        line += f"\n\n⚠️ {'; '.join(problems)}. See the run log."
    if cost:
        line += f"\n\n{cost}"
    return line


def _table(results: list[Result]) -> list[str]:
    lines = ["| Score | Verdict | Role | Company | Workload | Location |", "|---:|---|---|---|---|---|"]
    for r in results:
        j = r.job
        lines.append(
            f"| {r.score} | {BADGE[r.verdict]} | [{_md_cell(j.title)}]({j.url}) | {_md_cell(j.company)} "
            f"| {j.workload} | {_md_cell(j.location)} |"
        )
    return lines


def summary(results: list[Result], run_date: date, stats: dict[str, int], cost: str | None = None) -> str:
    lines = [f"# Job digest {run_date.isoformat()}", "", _funnel(stats, cost), ""]
    lines += _table(results) if results else ["No new matches today."]
    return "\n".join(lines) + "\n"


def markdown(results: list[Result], run_date: date, stats: dict[str, int], cost: str | None = None) -> str:
    lines = [summary(results, run_date, stats, cost)]
    for r in results:
        j, a = r.job, r.assessment
        lines += [f"## {r.score} · {j.title} · {j.company}", ""]
        lines += [f"- {reason}" for reason in a.reasons]
        if a.matching_skills:
            lines.append(f"- **Matches:** {', '.join(a.matching_skills)}")
        if a.missing_skills:
            lines.append(f"- **Gaps:** {', '.join(a.missing_skills)}")
        lines.append(f"- [Open posting]({j.url})")
        if r.cover_letter:
            lines += ["", "<details><summary>Cover letter draft</summary>", "", r.cover_letter, "", "</details>"]
        lines.append("")
    return "\n".join(lines)


def html_email(results: list[Result], run_date: date, stats: dict[str, int], cost: str | None = None) -> str:
    font = "font-family:sans-serif"
    rows = "".join(
        f"<tr><td style='text-align:right'><b>{r.score}</b></td>"
        f"<td>{BADGE[r.verdict]}</td>"
        f"<td><a href='{html.escape(r.job.url)}'>{html.escape(r.job.title)}</a><br>"
        f"<small>{html.escape(' '.join(r.assessment.reasons))}</small></td>"
        f"<td>{html.escape(r.job.company)}</td><td>{html.escape(r.job.workload)}</td></tr>"
        for r in results
    )
    letters = "".join(
        f"<h3 style='{font}'>{html.escape(r.job.title)} · {html.escape(r.job.company)}</h3>"
        f"<pre style='white-space:pre-wrap;{font}'>{html.escape(r.cover_letter)}</pre>"
        for r in results
        if r.cover_letter
    )
    table = (
        f"<table cellpadding='6' style='border-collapse:collapse;{font}'>"
        f"<tr><th>Score</th><th></th><th>Role</th><th>Company</th><th>Workload</th></tr>{rows}</table>"
    )
    funnel = html.escape(_funnel(stats, cost)).replace("\n\n", "<br>")
    return (
        f"<h2 style='{font}'>Job digest {run_date.isoformat()}</h2><p style='{font}'>{funnel}</p>"
        f"{table if results else '<p>No new matches today.</p>'}{letters}"
    )
