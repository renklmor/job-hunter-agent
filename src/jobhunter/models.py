"""Data models shared across the pipeline."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["apply", "maybe", "skip"]


class Job(BaseModel):
    """A job posting, normalised across sources."""

    source: str
    id: str
    title: str
    company: str
    location: str
    url: str
    published: datetime | None = None
    workload_min: int | None = Field(None, description="Lowest workload in percent, if known")
    workload_max: int | None = Field(None, description="Highest workload in percent, if known")
    description: str = ""

    @property
    def key(self) -> str:
        """Stable identifier used for de-duplication across runs."""
        return f"{self.source}:{self.id}"

    @property
    def fingerprint(self) -> str:
        """Catches the same posting on two boards, or reposted under a new id."""
        norm = lambda s: " ".join("".join(c for c in s.lower() if c.isalnum() or c.isspace()).split())
        return f"{norm(self.company)}|{norm(self.title)}"

    @property
    def workload(self) -> str:
        if self.workload_min is None and self.workload_max is None:
            return "n/a"
        if self.workload_min == self.workload_max or self.workload_max is None:
            return f"{self.workload_min} %"
        return f"{self.workload_min}–{self.workload_max} %"


class Assessment(BaseModel):
    """Structured output the LLM returns for every job.

    The model only reports facts and a score. The verdict is derived from the score in
    code (see `verdict`), so there is one source of truth for ranking.
    """

    score: int = Field(description="Fit from 0 (no fit) to 100 (perfect fit)")
    reasons: list[str] = Field(description="Two to four short reasons for the score")
    matching_skills: list[str] = Field(description="Skills from the profile the posting asks for")
    missing_skills: list[str] = Field(description="Requirements the profile does not cover")
    workload_ok: bool = Field(description="Whether the workload can be combined with full-time studies")


def verdict(a: Assessment, apply_from: int = 75, maybe_from: int = 50) -> Verdict:
    if not a.workload_ok:
        return "skip"
    score = max(0, min(100, a.score))
    if score >= apply_from:
        return "apply"
    return "maybe" if score >= maybe_from else "skip"


class Result(BaseModel):
    """A job together with its assessment and optional cover-letter draft."""

    job: Job
    assessment: Assessment
    cover_letter: str | None = None

    @property
    def score(self) -> int:
        return max(0, min(100, self.assessment.score))

    @property
    def verdict(self) -> Verdict:
        return verdict(self.assessment)
