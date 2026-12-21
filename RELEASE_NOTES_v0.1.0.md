# QueryMind CLI v0.1.0

Natural-language to SQL in your terminal. It reads your real schema, checks the query, runs it safely, and repairs its own mistakes.

## What is in this release

- MySQL, PostgreSQL and SQLite. SQLite needs no server, so you can try it in one command.
- Free LLM keys work: Gemini, Groq, OpenRouter, Mistral, or a local Ollama model. The router falls back to the next provider when one is throttled.
- Safety first: one SELECT only, parsed, planned with `EXPLAIN`, row limit applied, comments removed. SQLite opens the file read-only.
- Self-repair: a database error goes back to the model, with a limited number of tries.
- `QUERYMIND.md` for your business rules, plus correction learning from your fixes.
- Approval-gated writes, with a dry run and a row preview.
- MCP server mode, so Claude Code and Cursor can query your database through QueryMind.
- Docker image: `ghcr.io/navjot2005/querymind`

## Benchmark

45 questions on the demo shop database, Gemini 3.5 Flash on the free tier:

| Metric | Result |
|---|---|
| Overall accuracy | 97.8% (44/45) |
| Easy / Medium / Hard | 93.3% / 100% / 100% |
| Average latency | 3.39 s |
| Average model calls | 1.1 |

The one miss was a provider throttle, not a wrong query. Details in `bench/report.md`.

## Install

```bash
pip install querymind-sql
```

Python 3.11 or newer. PostgreSQL users also need `pip install 'querymind-sql[postgres]'`.

## Try it in 3 commands

```bash
python scripts/build_sqlite_demo.py
export QUERYMIND_DB_URL=sqlite:///demo/shop.db
querymind ask "which countries bring in the most revenue?"
```

## Known limits

- Results can look right and be wrong. Read the SQL and the explanation.
- PostgreSQL support was not tested against a live server in this release.
- Writes and `--snippet` export are MySQL-only.
