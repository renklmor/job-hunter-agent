import json
from datetime import date
from pathlib import Path

from jobhunter import digest
from jobhunter.config import Config, SearchConfig
from jobhunter.models import Assessment, Job, verdict
from jobhunter.pipeline import run
from jobhunter.prefilter import keep
from jobhunter.sources.base import Source
from jobhunter.sources.jobsch import extract_description, parse_search
from jobhunter.sources.linkedin import parse_cards
from jobhunter.store import Store

FIXTURES = Path(__file__).parent / "fixtures"


def jobs_from_fixture() -> list[Job]:
    return parse_search(json.loads((FIXTURES / "jobsch_search.json").read_text()))


class FixtureSource(Source):
    name = "jobs.ch"

    def __init__(self) -> None:  # no HTTP client needed
        self.enriched: list[str] = []

    def search(self, query, location, limit):
        return jobs_from_fixture()[:limit]

    def enrich(self, job):
        self.enriched.append(job.key)
        return job


class FakeScorer:
    """Deterministic stand-in for Claude so the pipeline can be tested offline."""

    def __init__(self) -> None:
        self.scored: list[str] = []
        self.letters: list[str] = []

    def score(self, job):
        self.scored.append(job.key)
        hit = "ai" in job.title.lower()
        return Assessment(
            score=90 if hit else 45,
            reasons=["fake"],
            matching_skills=["Python"] if hit else [],
            missing_skills=[],
            workload_ok=True,
        )

    def cover_letter(self, job, assessment):
        self.letters.append(job.key)
        return f"Draft for {job.title}"


def make_config(tmp_path, **search) -> Config:
    return Config(
        search=SearchConfig(queries=["a", "b"], exclude_title_words=["senior"], **search),
        output={"database": str(tmp_path / "db.sqlite")},
    )


def test_parse_search_normalises_fields():
    jobs = jobs_from_fixture()
    assert [j.id for j in jobs] == ["aaaa-1111", "bbbb-2222", "cccc-3333", "dddd-4444"]
    first = jobs[0]
    assert (first.workload_min, first.workload_max, first.workload) == (40, 60, "40–60 %")
    assert first.url.endswith("/aaaa-1111/")
    last = jobs[-1]
    assert last.company == "unknown" and last.workload == "n/a" and last.published is None
    assert last.url == "https://www.jobs.ch/de/stellenangebote/detail/dddd-4444/"


def test_extract_description_prefers_json_ld():
    text = extract_description((FIXTURES / "jobsch_detail.html").read_text())
    assert "Prozesse mit Python und LLMs automatisieren" in text
    assert "fallback" not in text


def test_linkedin_cards_skip_broken_entries_and_strip_tracking():
    jobs = parse_cards((FIXTURES / "linkedin_search.html").read_text())
    assert len(jobs) == 1
    assert jobs[0].id == "4498565006"
    assert jobs[0].title == "Werkstudent*in Operations & AI"
    assert "?" not in jobs[0].url


def test_prefilter_drops_full_time_and_excluded_titles():
    cfg = SearchConfig(queries=["x"], max_workload=60, exclude_title_words=["senior"])
    verdicts = {j.id: keep(j, cfg)[0] for j in jobs_from_fixture()}
    assert verdicts == {"aaaa-1111": True, "bbbb-2222": False, "cccc-3333": True, "dddd-4444": True}


def test_run_scores_new_jobs_once_and_writes_letters_for_top(tmp_path):
    cfg = make_config(tmp_path)
    store = Store(cfg.output.database)
    source, scorer = FixtureSource(), FakeScorer()

    out = run(cfg, [source], scorer, store)

    # two queries return the same postings: duplicates are removed within the run
    assert {k: out.stats[k] for k in ("fetched", "new", "prefiltered", "scored", "shown")} == {
        "fetched": 4,
        "new": 4,
        "prefiltered": 1,
        "scored": 3,
        "shown": 1,
    }
    assert not out.failed
    assert sorted(scorer.scored) == ["jobs.ch:aaaa-1111", "jobs.ch:cccc-3333", "jobs.ch:dddd-4444"]
    assert [r.job.id for r in out.results] == ["aaaa-1111"]  # "skip" verdicts are not shown
    assert out.results[0].cover_letter == "Draft for Working Student AI Automation (40-60%)"

    # second run: everything scored is remembered, nothing is sent to the LLM again
    scorer2 = FakeScorer()
    out2 = run(cfg, [FixtureSource()], scorer2, store)
    assert scorer2.scored == []
    assert out2.stats["new"] == 1  # the prefiltered posting is re-checked by rules, which is free
    store.close()


def test_dry_run_makes_no_llm_calls(tmp_path):
    cfg = make_config(tmp_path)
    store = Store(cfg.output.database)
    out = run(cfg, [FixtureSource()], None, store)
    assert len(out.candidates) == 3 and out.results == [] and out.stats["scored"] == 0
    store.close()


def test_max_jobs_per_run_caps_llm_calls(tmp_path):
    cfg = make_config(tmp_path)
    cfg.llm.max_jobs_per_run = 1
    store = Store(cfg.output.database)
    scorer = FakeScorer()
    run(cfg, [FixtureSource()], scorer, store)
    assert len(scorer.scored) == 1
    store.close()


def test_failing_scorer_does_not_stop_the_run(tmp_path):
    class Flaky(FakeScorer):
        def score(self, job):
            if job.id == "aaaa-1111":
                raise RuntimeError("boom")
            return super().score(job)

    cfg = make_config(tmp_path)
    store = Store(cfg.output.database)
    out = run(cfg, [FixtureSource()], Flaky(), store)
    assert out.stats["scored"] == 2
    assert out.stats["score_errors"] == 1
    failed_job = next(j for j in jobs_from_fixture() if j.id == "aaaa-1111")
    assert not store.seen(failed_job)  # retried next run ...
    store.record_failure(failed_job)
    store.record_failure(failed_job)
    assert store.seen(failed_job)  # ... but given up after three failures
    store.close()


def test_digest_renders_table_and_escapes_pipes(tmp_path):
    cfg = make_config(tmp_path)
    store = Store(cfg.output.database)
    out = run(cfg, [FixtureSource()], FakeScorer(), store)
    store.close()
    out.results[0].job.title = "AI | Automation"
    md = digest.markdown(out.results, date(2026, 12, 5), out.stats, "1 LLM call, $0.010")
    assert "# Job digest 2026-12-05" in md
    assert "AI \\| Automation" in md
    assert "<details><summary>Cover letter draft</summary>" in md
    assert "$0.010" in md
    public = digest.summary(out.results, date(2026, 12, 5), out.stats)
    assert "Draft for" not in public and "fake" not in public  # nothing profile-derived in public logs
    assert "Example Data AG" in digest.html_email(out.results, date(2026, 12, 5), out.stats)
    assert "No new matches" in digest.markdown([], date(2026, 12, 5), {})


def test_verdict_is_derived_from_score_and_workload():
    base = {"reasons": [], "matching_skills": [], "missing_skills": []}
    assert verdict(Assessment(score=80, workload_ok=True, **base)) == "apply"
    assert verdict(Assessment(score=60, workload_ok=True, **base)) == "maybe"
    assert verdict(Assessment(score=20, workload_ok=True, **base)) == "skip"
    assert verdict(Assessment(score=95, workload_ok=False, **base)) == "skip"
    assert verdict(Assessment(score=140, workload_ok=True, **base)) == "apply"  # clamped


def test_repost_with_new_id_is_not_scored_again(tmp_path):
    cfg = make_config(tmp_path)
    store = Store(cfg.output.database)
    run(cfg, [FixtureSource()], FakeScorer(), store)

    class Reposted(FixtureSource):
        def search(self, query, location, limit):
            return [j.model_copy(update={"id": j.id + "-repost"}) for j in jobs_from_fixture()]

    scorer = FakeScorer()
    run(cfg, [Reposted()], scorer, store)
    assert scorer.scored == []
    store.close()


def test_all_sources_failing_marks_run_failed(tmp_path):
    class Down(FixtureSource):
        def search(self, query, location, limit):
            raise ConnectionError("jobs.ch unreachable")

    store = Store(tmp_path / "db.sqlite")
    out = run(make_config(tmp_path), [Down()], FakeScorer(), store)
    assert out.failed and out.stats["source_errors"] == 2
    store.close()


def test_malformed_document_is_skipped_not_fatal():
    payload = json.loads((FIXTURES / "jobsch_search.json").read_text())
    payload["documents"].insert(0, {"title": "no id"})
    assert len(parse_search(payload)) == 4


def test_jobsch_requests_pages_of_at_most_20():
    import httpx

    from jobhunter.sources.jobsch import JobsCh

    seen_rows = []

    def handler(request):
        seen_rows.append(int(request.url.params["rows"]))
        page = json.loads((FIXTURES / "jobsch_search.json").read_text())
        page["num_pages"] = 2
        return httpx.Response(200, json=page)

    source = JobsCh(client=httpx.Client(transport=httpx.MockTransport(handler)))
    jobs = list(source.search("x", "Zürich", 30))
    assert seen_rows and max(seen_rows) <= 20
    assert len(jobs) == 8  # two pages of four
