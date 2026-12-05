"""Common interface for job sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable

import httpx

from ..models import Job

USER_AGENT = "job-hunter-agent/0.1 (+https://github.com/renklmor/job-hunter-agent)"


class Source(ABC):
    """A job board. Subclasses turn a search query into normalised Job objects."""

    name: str

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "de-CH,de;q=0.9,en;q=0.8"},
            timeout=20,
            follow_redirects=True,
        )

    @abstractmethod
    def search(self, query: str, location: str, limit: int) -> Iterable[Job]:
        """Yield jobs for one query. Implementations should be polite (few requests, no parallelism)."""

    def enrich(self, job: Job) -> Job:
        """Fill in the full description if the search result only had a teaser. Optional."""
        return job
