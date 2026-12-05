"""SQLite store so each posting is scored only once.

Only public metadata (title, company, URL, score) is stored: in CI this file lives
in the Actions cache, which is not a place for profile details or cover letters.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .models import Job, Result

MAX_ATTEMPTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key         TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    first_seen  TEXT NOT NULL,
    title       TEXT NOT NULL,
    company     TEXT NOT NULL,
    url         TEXT NOT NULL,
    score       INTEGER,
    verdict     TEXT,
    attempts    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jobs_fingerprint ON jobs (fingerprint);
CREATE TABLE IF NOT EXISTS runs (
    started     TEXT PRIMARY KEY,
    fetched     INTEGER, new INTEGER, scored INTEGER, shown INTEGER,
    cost_usd    REAL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def seen(self, job: Job) -> bool:
        """True if this posting (or a repost of it) was scored, or failed too often."""
        row = self.db.execute(
            "SELECT 1 FROM jobs WHERE (key = ? OR fingerprint = ?) AND (score IS NOT NULL OR attempts >= ?)",
            (job.key, job.fingerprint, MAX_ATTEMPTS),
        ).fetchone()
        return row is not None

    def _upsert(self, job: Job) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO jobs (key, fingerprint, first_seen, title, company, url) VALUES (?, ?, ?, ?, ?, ?)",
            (job.key, job.fingerprint, _now(), job.title, job.company, job.url),
        )

    def save(self, result: Result) -> None:
        self._upsert(result.job)
        self.db.execute(
            "UPDATE jobs SET score = ?, verdict = ? WHERE key = ?",
            (result.score, result.verdict, result.job.key),
        )
        self.db.commit()

    def record_failure(self, job: Job) -> None:
        self._upsert(job)
        self.db.execute("UPDATE jobs SET attempts = attempts + 1 WHERE key = ?", (job.key,))
        self.db.commit()

    def record_run(self, stats: dict[str, int], cost_usd: float) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), stats.get("fetched"), stats.get("new"), stats.get("scored"), stats.get("shown"), cost_usd),
        )
        self.db.commit()

    def close(self) -> None:
        self.db.close()
