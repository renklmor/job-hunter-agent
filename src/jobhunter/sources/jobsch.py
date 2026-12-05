"""jobs.ch, the largest Swiss job board.

The site's search page is backed by a public JSON endpoint, so no HTML scraping is
needed for the listing. The full description comes from the posting's own page
(JSON-LD `JobPosting` block when present, plain text otherwise).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import datetime

from bs4 import BeautifulSoup

from ..models import Job
from .base import Source

SEARCH_URL = "https://www.jobs.ch/api/v1/public/search"  # undocumented, used by the site itself
PAGE_SIZE = 20  # the endpoint answers 422 for larger pages

log = logging.getLogger(__name__)


def parse_search(payload: dict) -> list[Job]:
    """Turn one page of the search API response into Job objects."""
    jobs = []
    for doc in payload.get("documents", []):
        try:
            jobs.append(_parse_doc(doc))
        except (KeyError, TypeError, ValueError) as exc:
            log.warning("skipping malformed jobs.ch document %s: %s", doc.get("job_id"), exc)
    return jobs


def _parse_doc(doc: dict) -> Job:
    grades = doc.get("employment_grades") or []
    links = doc.get("_links", {})
    url = (links.get("detail_de") or links.get("detail_en") or {}).get("href") or (
        f"https://www.jobs.ch/de/stellenangebote/detail/{doc['job_id']}/"
    )
    published = doc.get("publication_date")
    return Job(
        source="jobs.ch",
        id=doc["job_id"],
        title=(doc.get("title") or "").strip(),
        company=doc.get("company_name") or "unknown",
        location=doc.get("place") or "",
        url=url,
        published=datetime.fromisoformat(published) if published else None,
        workload_min=min(grades) if grades else None,
        workload_max=max(grades) if grades else None,
        description=doc.get("preview") or "",
    )


def extract_description(html: str) -> str | None:
    """Pull the posting text out of a jobs.ch detail page."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting" and item.get("description"):
                return BeautifulSoup(item["description"], "html.parser").get_text("\n", strip=True)
    main = soup.find("main")
    return main.get_text("\n", strip=True) if main else None


class JobsCh(Source):
    name = "jobs.ch"

    def search(self, query: str, location: str, limit: int) -> Iterable[Job]:
        rows = min(limit, PAGE_SIZE)
        page, seen = 1, 0
        while seen < limit:
            resp = self.client.get(
                SEARCH_URL,
                params={"query": query, "location": location, "rows": rows, "page": page},
            )
            resp.raise_for_status()
            payload = resp.json()
            batch = parse_search(payload)
            if not batch:
                return
            for job in batch[: limit - seen]:
                seen += 1
                yield job
            if page >= payload.get("num_pages", 1):
                return
            page += 1

    def enrich(self, job: Job) -> Job:
        try:
            resp = self.client.get(job.url)
            resp.raise_for_status()
        except Exception:  # noqa: BLE001 - a missing description should not stop the run
            return job
        text = extract_description(resp.text)
        return job.model_copy(update={"description": text}) if text else job
