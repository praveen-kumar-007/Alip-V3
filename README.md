# ALIP v3

Charge sheet breakdown, seizure handover and tally, for a criminal-law office.

v3 takes the charge sheets of a case (one PDF or many, one report or six in a file) and:

1. labels every page with what it holds, as **spans** with one of the codes M01–M32 (or X01–X06), each tied to its report;
2. keeps one **status** per report for each of the 33 required codes (nine statuses), so "is anything missing" is a count, not a feeling;
3. extracts the **23 parts** of a charge sheet, every value with its file page and the exact words it was read from;
4. reads the **seizure list** from the charge sheet itself, takes in the papers the police **supplied** (inside the bundle, or uploaded later), and **tallies** the two: written, supplied, where, original or xerox, and what is still missing;
5. proves coverage with checks that must return zero rows; a person confirms everything a machine proposes.

Design: `docs/spec/ALIP_v3_Architecture.pdf`. Rules for anyone working here: `CLAUDE.md`.

## State of the build

**Built, tested on synthetic papers, and deployed on the VPS at `https://187.126.118.17:8300` (its own system, apart from v1 and v2), where the real OCR engines, the bge-m3 model and the Claude API ran on a synthetic scanned bundle. Not yet run on a real charge sheet, and not yet looked at in a browser.**
The honest step-by-step account is `docs/BUILD_STATUS.md`. Please read it before relying on anything.

| | |
|---|---|
| Back end | Python, FastAPI, PostgreSQL 16 + pgvector. 137 tests against a real PostgreSQL, lint and types clean |
| Database | 73 tables and 33 views; the tested core of the specification (25 tables, 17 views) reproduced exactly |
| Front end | React + TypeScript (`frontend/`); see `docs/FRONTEND_NOTES.md` |
| Deployment | Running on the VPS (docker compose, nginx, self-signed TLS on port 8300). CI, backup and restore test: **written, not run** |
| Language model | Claude API (`claude-opus-5-5`), on by the user's decision; every row it returns must quote its page |
| Reviews | an adversarial review and a security review by independent agents: `docs/reviews/` |

## Run it without Docker (development)

```
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest                 # 137 tests, real PostgreSQL 16 (embedded), about a minute
.venv\Scripts\python.exe scripts\devserver.py       # API on http://127.0.0.1:8000 with a SYNTHETIC demo case

cd ..\frontend
npm ci
npm run dev                                         # http://localhost:5173
```

Demo sign-ins (development only, printed in the header of `scripts/devserver.py`): `reviewer`, `admin`, `reader`.

## Run it with Docker

```
cp .env.example .env        # set POSTGRES_PASSWORD and the first administrator
make up
make admin
```

Then `docs/RUNBOOK.md`: production, TLS, firewall, users, failed jobs, backup and restore.

## Where things are

```
backend/app/db/sql/        the schema, SQL-first; 0001_core.sql is Appendix C of the specification, verbatim
backend/app/domain/        pure rules: identifiers, digits, dates, amounts, sections, original / xerox
backend/app/pipeline/      the stages s1 … s12, the runner with its gates, the OCR engines and their comparison
backend/app/rules/         segment_cues.yaml: the cues, as data a lawyer can read and change
backend/app/rag/           three-layer chunks, embeddings, hybrid search (the ALIP v2 design)
backend/app/services/      a person's actions: each attributed and audited
backend/app/api/           the HTTP API (docs/api/openapi.json)
backend/app/core/          passwords, sessions, audit log, evidence file storage
backend/tests/             synthetic papers only
frontend/                  the React app
deploy/                    nginx, backup, restore test
docs/                      everything below
```

## Documents

| Read | For |
|---|---|
| `docs/BUILD_STATUS.md` | what is done, what was verified and how, what is not done |
| `docs/BUILD_LOG.md` | what was done, by which process, with the real command output |
| `docs/VERIFICATION_GUIDE.md` | how to re-check every claim |
| `docs/DECISIONS.md` | choices made where the specification was silent; the open decisions waiting for the user |
| `docs/ARCHITECTURE.md` | the code map, chapter by chapter |
| `docs/SECURITY.md` | what is defended, how, where it is tested, what is still open |
| `docs/RUNBOOK.md` | operating the system |
| `docs/ENVIRONMENT.md` | the machine the build ran on (measured) and the server (not measured) |
| `docs/schema_gap.md` | the 23 parts against the tables |
| `docs/recon/v2_recon.md` | what was actually read from ALIP v2 |
| `docs/v2_migration_options.md` | v2 and v3: the options |
| `docs/reviews/` | the two independent reviews and the response to each finding |

## Not legal advice

Section numbers are working references, each marked `[verify]` until a lawyer checks it against the bare Act.
No judgment is cited. The system puts questions and pages in front of the advocate; it does not answer them.
