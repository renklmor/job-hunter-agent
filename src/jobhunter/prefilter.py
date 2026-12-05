"""Cheap rule-based filter that runs before any LLM call.

Most postings a keyword search returns are obviously wrong (100 % positions,
senior roles). Dropping those with plain rules keeps the LLM bill small and the
run fast.
"""

from __future__ import annotations

from .config import SearchConfig
from .models import Job


def keep(job: Job, cfg: SearchConfig) -> tuple[bool, str]:
    if job.workload_min is not None and job.workload_min > cfg.max_workload:
        return False, f"workload starts at {job.workload_min} %"
    title = job.title.lower()
    for word in cfg.exclude_title_words:
        if word.lower() in title:
            return False, f"title contains '{word}'"
    return True, ""
