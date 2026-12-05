from .base import Source
from .jobsch import JobsCh
from .linkedin import LinkedIn

REGISTRY: dict[str, type[Source]] = {
    JobsCh.name: JobsCh,
    LinkedIn.name: LinkedIn,
}

__all__ = ["REGISTRY", "JobsCh", "LinkedIn", "Source"]
