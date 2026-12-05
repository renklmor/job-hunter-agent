"""Configuration, read from a TOML file."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Effort = Literal["low", "medium", "high", "xhigh", "max"]
KNOWN_SOURCES = ("jobs.ch", "linkedin")


class SearchConfig(BaseModel):
    queries: list[str]
    location: str = "Zürich"
    sources: list[str] = ["jobs.ch"]
    limit_per_query: int = 30
    max_workload: int = Field(60, description="Drop postings whose lowest workload is above this")
    exclude_title_words: list[str] = []

    @field_validator("sources")
    @classmethod
    def _known(cls, value: list[str]) -> list[str]:
        unknown = set(value) - set(KNOWN_SOURCES)
        if unknown:
            raise ValueError(f"unknown source(s) {sorted(unknown)}; choose from {KNOWN_SOURCES}")
        return value


class LLMConfig(BaseModel):
    model: str = "claude-opus-5-5"
    scoring_effort: Effort = "low"
    letter_effort: Effort = "medium"
    language: str = "German"
    max_jobs_per_run: int = Field(40, description="Upper bound on scoring calls per run, to cap cost")


class OutputConfig(BaseModel):
    cover_letters_for_top: int = 3
    directory: str = "out"
    database: str = "data/jobs.sqlite"


class Config(BaseModel):
    profile_path: str = "profile.md"
    search: SearchConfig
    llm: LLMConfig = LLMConfig()
    output: OutputConfig = OutputConfig()


def load(path: str | Path) -> Config:
    with open(path, "rb") as fh:
        return Config.model_validate(tomllib.load(fh))
