"""The daily run: fetch -> de-duplicate -> prefilter -> score -> draft letters -> digest.

This is a fixed pipeline, not a free-roaming agent: the code decides the order of
steps and the LLM is used only where judgement is needed (scoring, writing). That
keeps every run cheap, predictable and testable without network access.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field

from .config import Config
from .llm import Scorer
from .models import Job, Result
from .prefilter import keep
from .sources import Source
from .store import Store

log = logging.getLogger(__name__)


@dataclass
class RunOutput:
    results: list[Result] = field(default_factory=list)
    candidates: list[Job] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)

    @property
    def failed(self) -> bool:
        """A run that could not do its job should go red in CI, not report 'nothing new'."""
        s = self.stats
        all_sources_down = s.get("queries", 0) > 0 and s.get("source_errors", 0) == s.get("queries")
        all_scoring_failed = s.get("score_errors", 0) > 0 and s.get("scored", 0) == 0
        return all_sources_down or all_scoring_failed


def collect(cfg: Config, sources: Iterable[Source], stats: dict[str, int]) -> list[Job]:
    """Run every query on every source and drop duplicates within this run."""
    by_key: dict[str, Job] = {}
    fingerprints: set[str] = set()
    for source in sources:
        for query in cfg.search.queries:
            stats["queries"] += 1
            try:
                for job in source.search(query, cfg.search.location, cfg.search.limit_per_query):
                    if job.key in by_key or job.fingerprint in fingerprints:
                        continue
                    by_key[job.key] = job
                    fingerprints.add(job.fingerprint)
            except Exception as exc:  # noqa: BLE001 - one broken source must not stop the others
                stats["source_errors"] += 1
                log.warning("%s failed for %r: %s", source.name, query, exc)
    return list(by_key.values())


def run(cfg: Config, sources: list[Source], scorer: Scorer | None, store: Store) -> RunOutput:
    """Execute one run. With scorer=None this is a dry run that stops before the LLM."""
    stats = dict.fromkeys(
        ["queries", "source_errors", "fetched", "new", "prefiltered", "deferred", "scored", "score_errors", "shown"], 0
    )
    out = RunOutput(stats=stats)
    fetched = collect(cfg, sources, stats)
    new = [j for j in fetched if not store.seen(j)]

    for job in new:
        ok, why = keep(job, cfg.search)
        if ok:
            out.candidates.append(job)
        else:
            log.info("prefilter drop %s (%s): %s", job.key, job.title, why)

    # Newest first, so if the cap bites, older postings wait for the next run.
    out.candidates.sort(key=lambda j: j.published.timestamp() if j.published else 0, reverse=True)
    capped = out.candidates[: cfg.llm.max_jobs_per_run]
    stats.update(
        fetched=len(fetched),
        new=len(new),
        prefiltered=len(new) - len(out.candidates),
        deferred=len(out.candidates) - len(capped),
    )
    if scorer is None:
        return out

    by_source = {s.name: s for s in sources}
    scored: list[Result] = []
    for job in capped:
        job = by_source[job.source].enrich(job)
        try:
            assessment = scorer.score(job)
        except Exception as exc:  # noqa: BLE001
            stats["score_errors"] += 1
            store.record_failure(job)
            log.warning("scoring failed for %s: %s", job.key, exc)
            continue
        result = Result(job=job, assessment=assessment)
        store.save(result)
        scored.append(result)
    stats["scored"] = len(scored)

    scored.sort(key=lambda r: r.score, reverse=True)
    out.results = [r for r in scored if r.verdict != "skip"]
    stats["shown"] = len(out.results)

    for result in [r for r in out.results if r.verdict == "apply"][: cfg.output.cover_letters_for_top]:
        try:
            result.cover_letter = scorer.cover_letter(result.job, result.assessment)
        except Exception as exc:  # noqa: BLE001
            log.warning("cover letter failed for %s: %s", result.job.key, exc)
    return out
