"""LinkedIn public (logged-out) job search.

Uses the same HTML fragments the public job search page loads while scrolling.
EXPERIMENTAL and off by default. LinkedIn's terms restrict automated access, so
only enable this for personal use after reading them, keep the volume low, and
never use logged-in cookies here.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from datetime import datetime

from bs4 import BeautifulSoup

from ..models import Job
from .base import Source

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
DETAIL_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"
DELAY_S = 2.0

log = logging.getLogger(__name__)


def parse_cards(html: str) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs = []
    for card in soup.select("div.base-card, div.base-search-card"):
        urn = card.get("data-entity-urn", "")
        job_id = urn.rsplit(":", 1)[-1]
        title = card.select_one(".base-search-card__title")
        company = card.select_one(".base-search-card__subtitle")
        location = card.select_one(".job-search-card__location")
        link = card.select_one("a.base-card__full-link")
        when = card.select_one("time")
        if not (job_id and title and link):
            continue
        jobs.append(
            Job(
                source="linkedin",
                id=job_id,
                title=title.get_text(strip=True),
                company=company.get_text(strip=True) if company else "unknown",
                location=location.get_text(strip=True) if location else "",
                url=link["href"].split("?")[0],
                published=datetime.fromisoformat(when["datetime"]) if when and when.get("datetime") else None,
            )
        )
    return jobs


class LinkedIn(Source):
    name = "linkedin"

    def search(self, query: str, location: str, limit: int) -> Iterable[Job]:
        start, seen = 0, 0
        while seen < limit:
            resp = self.client.get(
                SEARCH_URL,
                # f_TPR=r604800: posted in the last 7 days
                params={"keywords": query, "location": location, "start": start, "f_TPR": "r604800"},
            )
            if resp.status_code != 200:
                raise RuntimeError(f"LinkedIn search returned HTTP {resp.status_code}")
            batch = parse_cards(resp.text)
            if not batch:
                return
            for job in batch[: limit - seen]:
                seen += 1
                yield job
            start += len(batch)
            time.sleep(DELAY_S)

    def enrich(self, job: Job) -> Job:
        time.sleep(DELAY_S)
        try:
            resp = self.client.get(DETAIL_URL.format(id=job.id))
            resp.raise_for_status()
        except Exception:  # noqa: BLE001
            return job
        box = BeautifulSoup(resp.text, "html.parser").select_one(".show-more-less-html__markup")
        return job.model_copy(update={"description": box.get_text("\n", strip=True)}) if box else job
