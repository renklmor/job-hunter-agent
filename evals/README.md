# Scorer eval

`postings.jsonl` holds 20 fictional postings, each labelled by hand as `apply`,
`maybe` or `skip` for the candidate in `profile.example.md`. The mix is deliberate:
clear matches, clear misses (wrong field, 100 % roles, senior roles) and borderline
cases where a human would hesitate too.

Run it locally or through the "Scorer eval" workflow:

```bash
jobhunter eval                              # model and effort from config.toml
jobhunter eval --effort medium              # compare effort levels
jobhunter eval --model claude-sonnet-5-5    # compare models
```

The two numbers that matter most are **good jobs hidden** (`apply` predicted as
`skip`) and **bad jobs pushed** (`skip` predicted as `apply`). A `maybe` that lands
one step off is cheap: it only costs a minute of reading.
