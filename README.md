# job-hunter-agent

[![CI](https://github.com/renklmor/job-hunter-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/renklmor/job-hunter-agent/actions/workflows/ci.yml)

Every weekday morning this pipeline searches jobs.ch for part-time IT jobs in Zürich,
has Claude score each new posting against my profile, writes first drafts of cover
letters for the best matches and emails me a digest. I built it while looking for a
40–60 % position next to my CS studies.

It runs on GitHub Actions and needs no server. Each run reports its own LLM cost, and a hard cap keeps it bounded.

Personal project, built in **December 2026**.

> **About this project.** This is an example of how a job search can be partly
> automated, built as a portfolio project to show how I approach AI automation. It
> doesn't replace searching by hand. I still look for jobs myself, read every posting
> and write every application myself. The pipeline gives me a shortlist and a first
> draft, nothing more, and nothing is ever sent automatically.

## How it works

```mermaid
flowchart LR
    cron([GitHub Actions cron<br/>weekdays 07:00]) --> fetch
    subgraph free [no LLM cost]
        fetch[Fetch<br/>jobs.ch search API] --> dedup[De-duplicate<br/>SQLite: id + title/company]
        dedup --> rules[Rule prefilter<br/>workload, title words]
    end
    subgraph paid [LLM calls, capped per run]
        rules --> enrich[Load full posting] --> score[Claude scores fit<br/>structured output]
        score --> letters[Cover-letter drafts<br/>top 3 'apply']
    end
    letters --> digest[Digest]
    digest --> mail[Email: full digest]
    digest --> log[CI summary: table only]
    mail --> human([I read, edit and apply])
```

| Step | What happens | Code |
|---|---|---|
| Fetch | Runs each query from `config.toml` against the jobs.ch search endpoint and normalises the results into one `Job` model. | [`sources/jobsch.py`](src/jobhunter/sources/jobsch.py) |
| De-duplicate | Postings that were already scored are skipped. Matching on title and company as well as on the id catches reposts and the same job on two boards. | [`store.py`](src/jobhunter/store.py) |
| Prefilter | Plain rules drop what is obviously wrong, like 100 % positions or "Senior" titles, before any tokens are spent. | [`prefilter.py`](src/jobhunter/prefilter.py) |
| Score | Claude returns a validated `Assessment`: a 0–100 score, reasons, matching and missing skills, and whether the workload fits. The code derives `apply` / `maybe` / `skip` from those fields. | [`llm.py`](src/jobhunter/llm.py), [`models.py`](src/jobhunter/models.py) |
| Draft | For the top three `apply` hits, Claude writes a short cover letter that may only use facts from the profile. | [`llm.py`](src/jobhunter/llm.py) |
| Report | Markdown and HTML digest with the funnel, the cost of the run and the prompt-cache hit rate. | [`digest.py`](src/jobhunter/digest.py) |

## Design decisions

**A pipeline, not an autonomous agent.** The order of steps is fixed in code, and the LLM is
only called where judgement is needed. That makes runs cheap and predictable, and the
whole flow can be tested offline with a fake scorer ([`tests/`](tests)).

**Rules before the LLM.** Many search hits are obviously out (full-time, senior,
apprenticeships). Filtering them with plain rules costs nothing, and the digest shows how
many were dropped this way.

**Structured output instead of parsing text.** `client.messages.parse(output_format=Assessment)`
returns a Pydantic object, so the code never has to scrape a score out of prose.

**One source of truth for ranking.** The model reports a score and facts. The verdict is
computed in code from the score and `workload_ok`, so the score and the label can never
disagree.

**Each posting is paid for once.** A small SQLite database remembers what was scored. In CI
it is carried between runs with `actions/cache` and saved even when a later step fails.
A posting that fails three times is given up instead of costing tokens every day.

**Hard cost limits.** `max_jobs_per_run` caps the scoring calls, and the newest postings
go first. The profile sits in a cached system prompt, and each run reports what it cost
and how many input tokens came from the cache.

**Postings are untrusted input.** Job ads are text from the internet. They are fenced in
`<posting>` tags, the prompt says to treat them as data, and nothing is ever sent
automatically. A person reads every draft.

**Failures are loud.** If every source query fails, or every scoring call fails, the run
exits non-zero and the workflow goes red, rather than reporting "no new jobs".

## Privacy

My CV is not in this repository.

| Data | Where it lives |
|---|---|
| Profile / CV text | `profile.md` locally (git-ignored) or the `PROFILE_MD` Actions secret |
| API key, SMTP credentials | Actions secrets |
| Reasons and cover letters | Email, and `out/` when run locally. Never in CI logs or artifacts. |
| Seen-jobs database | Actions cache. Holds only public data: title, company, URL, score. |
| CI log and step summary | Funnel numbers and the table of roles only |

## Measuring the scorer

[`evals/postings.jsonl`](evals/postings.jsonl) contains 20 fictional postings that I
labelled by hand for the example profile. `jobhunter eval` scores them and prints the
accuracy, a confusion matrix, the mismatches and the cost. I use it to pick the model and
effort level instead of guessing ([details](evals/README.md)).

```bash
jobhunter eval                             # settings from config.toml
jobhunter eval --model claude-sonnet-5-5   # compare a cheaper model
```

<!-- Paste the output of a real eval run here. -->

## Project structure

```
src/jobhunter/
  cli.py          entry point: jobhunter run / eval
  pipeline.py     fetch → de-duplicate → prefilter → score → draft → digest
  sources/        job sources: jobsch.py (default), linkedin.py (experimental, off), base.py (interface)
  store.py        SQLite store of postings already seen and scored
  prefilter.py    rule-based filters before any LLM call
  llm.py          Claude calls: scoring (structured output) and cover-letter drafts
  models.py       Pydantic models (Job, Assessment)
  digest.py       Markdown/HTML digest with funnel, cost and cache hit rate
  notify.py       email delivery
  evaluate.py     scorer evaluation against hand-labelled postings
  config.py       loads config.toml
tests/            offline tests with a fake scorer and recorded fixtures
evals/            20 hand-labelled fictional postings for `jobhunter eval`
.github/workflows ci.yml (lint + tests), daily.yml (weekday run), eval.yml
```

## Run it yourself

```bash
git clone https://github.com/renklmor/job-hunter-agent && cd job-hunter-agent
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'

cp profile.example.md profile.md       # then describe yourself
export ANTHROPIC_API_KEY=...            # from console.anthropic.com

jobhunter run --dry-run                 # fetch + prefilter only, no LLM calls
jobhunter run --no-email                # full run, digest in out/latest.md
pytest                                  # offline tests, no network or key needed
```

Edit [`config.toml`](config.toml) for search terms, location, workload limit, model and
effort.

### On GitHub Actions

1. Fork the repo and add these secrets under *Settings → Secrets and variables → Actions*:
   `ANTHROPIC_API_KEY`, `PROFILE_MD` (the content of your profile), and optionally
   `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `DIGEST_TO` for the email.
2. Start *Daily job hunt* once by hand with `dry_run` ticked to check the search.
3. After that it runs every weekday morning. GitHub pauses scheduled workflows after 60
   days without commits, so push something now and then.

## Limits

- The jobs.ch endpoint is the one the website itself calls. It is not a documented API
  and may change. A change shows up as a red run.
- A LinkedIn source exists in [`sources/linkedin.py`](src/jobhunter/sources/linkedin.py)
  but is experimental and off by default: LinkedIn's terms restrict automated access.
- If GitHub evicts the cache (after 7 days without a run), the next run scores
  everything again once.
- The scores are only as good as the profile. A vague profile gives vague scores.

## Stack

Python 3.11+, [Anthropic SDK](https://github.com/anthropics/anthropic-sdk-python)
(Claude Opus 5.5, structured output, prompt caching), httpx, BeautifulSoup, Pydantic,
SQLite, pytest, ruff, GitHub Actions.

## License

MIT
