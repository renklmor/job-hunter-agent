"""Command-line entry point: `jobhunter run` and `jobhunter eval`."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import digest, notify
from .config import load
from .pipeline import run
from .sources import REGISTRY
from .store import Store

log = logging.getLogger("jobhunter")


def load_profile(path: str) -> str:
    """The profile comes from $PROFILE_MD (CI secret) or a local, git-ignored file."""
    if text := os.environ.get("PROFILE_MD"):
        return text
    p = Path(path)
    if not p.exists():
        sys.exit(f"No profile found. Create {path} (see profile.example.md) or set PROFILE_MD.")
    return p.read_text(encoding="utf-8")


def cmd_run(args, cfg) -> int:
    sources = [REGISTRY[name]() for name in cfg.search.sources]
    store = Store(cfg.output.database)

    scorer = None
    if not args.dry_run:
        from .llm import ClaudeScorer  # imported lazily so a dry run needs no API credentials

        scorer = ClaudeScorer(load_profile(cfg.profile_path), cfg.llm)

    try:
        out = run(cfg, sources, scorer, store)
        cost = scorer.usage.summary() if scorer else None
        if scorer:
            store.record_run(out.stats, scorer.usage.cost_usd)
    finally:
        store.close()

    if args.dry_run:
        print(f"{out.stats}\nWould score {len(out.candidates)} postings:")
        for job in out.candidates:
            print(f"  [{job.workload:>9}] {job.title} · {job.company} · {job.url}")
        return 1 if out.failed else 0

    today = datetime.now(ZoneInfo("Europe/Zurich")).date()
    outdir = Path(cfg.output.directory)
    outdir.mkdir(parents=True, exist_ok=True)
    full = digest.markdown(out.results, today, out.stats, cost)
    (outdir / f"digest-{today.isoformat()}.md").write_text(full, encoding="utf-8")
    (outdir / "latest.md").write_text(full, encoding="utf-8")

    # Logs and the GitHub step summary only get the public part: no reasons, no letters.
    public = digest.summary(out.results, today, out.stats, cost)
    print(public)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(public)

    if not args.no_email and notify.smtp_configured() and out.results:
        try:
            notify.send(
                f"{len(out.results)} new job matches ({today.isoformat()})",
                full,
                digest.html_email(out.results, today, out.stats, cost),
            )
        except Exception as exc:  # noqa: BLE001 - scoring results are already saved
            log.error("email failed: %s", exc)
            return 1
    if out.failed:
        log.error("run failed: %s", out.stats)
        return 1
    return 0


def cmd_eval(args, cfg) -> int:
    from .evaluate import run_eval

    if args.model:
        cfg.llm.model = args.model
    if args.effort:
        cfg.llm.scoring_effort = args.effort
    print(run_eval(args.postings, args.profile, cfg.llm))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobhunter", description="Find, score and draft applications for jobs.")
    parser.add_argument("-c", "--config", default="config.toml")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="fetch, score and write the digest")
    p_run.add_argument("--dry-run", action="store_true", help="fetch and prefilter only, no LLM calls")
    p_run.add_argument("--no-email", action="store_true")

    p_eval = sub.add_parser("eval", help="measure the scorer against hand-labelled postings")
    p_eval.add_argument("--postings", default="evals/postings.jsonl")
    p_eval.add_argument("--profile", default="profile.example.md")
    p_eval.add_argument("--model")
    p_eval.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = load(args.config)
    return cmd_run(args, cfg) if args.command == "run" else cmd_eval(args, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
