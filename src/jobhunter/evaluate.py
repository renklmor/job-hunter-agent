"""Measure the scorer against hand-labelled postings.

`jobhunter eval` scores every posting in evals/postings.jsonl against the example
profile and compares the derived verdict with the human label. It prints accuracy,
a confusion matrix and the cost, so model and effort choices are based on numbers.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .config import LLMConfig
from .llm import ClaudeScorer
from .models import Job, Result

LABELS = ("apply", "maybe", "skip")


def load_postings(path: str | Path) -> list[tuple[Job, str]]:
    rows = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        data = json.loads(line)
        label = data.pop("label")
        rows.append((Job(source="eval", id=str(i), url=f"https://example.org/eval/{i}", **data), label))
    return rows


def report(pairs: list[tuple[str, str]]) -> str:
    """pairs = [(expected, predicted), ...]"""
    if not pairs:
        return "no postings"
    counts = Counter(pairs)
    exact = sum(n for (e, p), n in counts.items() if e == p)
    # The costly mistakes: a good job hidden, or a bad job shown as "apply".
    missed = counts[("apply", "skip")]
    false_apply = counts[("skip", "apply")]
    width = max(len(x) for x in LABELS) + 2
    lines = [
        f"accuracy {exact}/{len(pairs)} = {exact / len(pairs):.0%}",
        f"good jobs hidden (apply→skip): {missed}, bad jobs pushed (skip→apply): {false_apply}",
        "",
        "expected \\ predicted".ljust(22) + "".join(label.rjust(width) for label in LABELS),
    ]
    for e in LABELS:
        lines.append(e.ljust(22) + "".join(str(counts[(e, p)]).rjust(width) for p in LABELS))
    return "\n".join(lines)


def run_eval(postings_path: str, profile_path: str, cfg: LLMConfig) -> str:
    scorer = ClaudeScorer(Path(profile_path).read_text(encoding="utf-8"), cfg)
    pairs, misses = [], []
    for job, expected in load_postings(postings_path):
        try:
            predicted = Result(job=job, assessment=scorer.score(job)).verdict
        except Exception as exc:  # noqa: BLE001
            predicted = f"error: {exc}"
        pairs.append((expected, predicted))
        if predicted != expected:
            misses.append(f"  {expected:>5} → {predicted:<5}  {job.title} · {job.company}")
    header = f"model {cfg.model}, scoring effort {cfg.scoring_effort}, {len(pairs)} postings"
    body = report([(e, p) for e, p in pairs if p in LABELS])
    errors = sum(1 for _, p in pairs if p not in LABELS)
    footer = f"{errors} errors\n{scorer.usage.summary()}"
    return "\n".join([header, "", body, "", "mismatches:", *(misses or ["  none"]), "", footer])
