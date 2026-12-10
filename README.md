# Policy pipeline (HIPPO)

Reads insurance policy PDFs (policy schedules, certificates, renewals) and extracts their key features: who the policyholder and insurer are, the policy number, the line of business, the period, currency, sum insured, deductible and premium, every coverage line and exclusion, and anything an underwriter must check. Then it checks that the policy is complete and consistent, and hands the result to a downstream agent. Built on LangGraph: one branch per PDF (via `Send`), every step result cached on disk under a hash of its hyperparameters and inputs.

It has the same layout as the hiro project (the invoice pipeline, `../hiro`): `main.py` and `hyperparams.py` at the root, the steps in `pipeline/`, the service that keeps the results in `backend/service/` with `database/`, the web page in `frontend/`, sample data in `dummy_data/`.

## Layout

Like Horizon's: one folder per part, and only what you edit most in the root.

```
README.md  Makefile  CLAUDE.md
hyperparams.py      every setting of the pipeline (models, prompts, rules): edit here
backend/            the Python: main.py (the graph), pipeline/, dummy_data/, tests/,
                      service/ (the API and background loop), integrations/ (Horizon, the pipeline API),
                      policies/ (corrections, storing), database/ (tables, migrations, the run_results view, the queries),
                    pyproject.toml, Dockerfile (built from the root: docker build -f backend/Dockerfile .)
frontend/           the web page
deploy/docker/      compose.yaml, and .env with the keys (copy .env.example)

```

`make` runs everything from the right folder; Python runs in `backend/` with the root on its path,
so `import hyperparams` finds `hyperparams.py`. Data, runs and the cache are in `backend/.data`,
`backend/.run` and `backend/.cache`.

## Quick start

```bash
make install
make test-py
make samples                  # the sample policies into .data/
make run                        # LlamaParse + Gemini (LLAMA_CLOUD_API_KEY and GEMINI_API_KEY in .env)
make run ARGS=--strict               # exit 2 if any hyperparameter went unused
```

Run it twice: the second run is 100% cache hits and makes no LlamaParse or LLM calls. Tests never call an API: they parse locally and use fakes.

## The steps

```
parse ──▶ policy ──▶ check ──┐
   └────▶ cover ─────────────┴──▶ handoff
```

| Step | What | Settings (`hyperparams.py`) |
|---|---|---|
| `parse` | the PDF's text, page by page (LlamaParse, or PyMuPDF locally) | `ParseParams` |
| `policy` | LLM: `insurer`, `policyholder`, `policy_number`, `line_of_business` (in English whatever the language), `period_start`/`period_end`, `currency`, `sum_insured`, `deductible`, `premium` (before insurance taxes) | `PolicyParams` |
| `cover` | LLM: `coverage_lines`, `exclusions` (short, in the policy's own words) and `issues`: what an underwriter must check (a non-standard clause, a missing or contradictory limit, an unreadable part) | `CoverParams` |
| `check` | no LLM: every key feature in `required` was found, the period ends after it starts and is between `min_period_days` and `max_period_days` long, amounts are above 0 and the deductible is not above the sum insured. **`complete`**: true, false (a warning says what), or empty when nothing was found | `CheckParams` |
| `handoff` | one validated `HandoffPayload` per PDF (`pipeline/handoff.py`): `values` are the fields of `PolicyValues`, `warnings` what the steps found | — |

`policy` and `cover` run in parallel, each with its own prompt, so a long policy is read twice by smaller prompts instead of once by one large one. The web page shows **a lamp: green when the policy is complete, red when not**.

## Sample policies: the policies behind HIRO's invoices

`.data/` is not in the repository. To create the synthetic sample policies:

```bash
make samples               # into .data/
make samples ARGS=--json-only   # only the answer files, existing PDFs untouched
make demo-mails                           # the demo mails into ../mailhandler/data/demo_mails (MAILHANDLER_DIR=...)
```

They are coupled with HIRO's three sample premium invoices (`../hiro/dummy_data/insurance.py`): for every policy those invoices bill there is a policy schedule here (`dummy_data/policies.py`) from the same insurer (Tryg in Danish, Länsförsäkringar in Swedish, Aviva in English), for the same policyholder and address, with the same policy number, cover, insured object, period and premium, plus what an invoice does not show: sum insured, deductible, coverage lines and exclusions. 20 policies, one PDF per policy.

**They look like real policies** (`dummy_data/render.py`): the insurer's letterhead and colour, the policyholder's address and a box of policy facts (policy number, customer number as on HIRO's invoice, date of issue, reason, broker), the period, the insured risk (address, land register number, construction and alarms for a building; make, registration, chassis number and weight for a vehicle; turnover and staff for liability), a cover table with sums insured and deductibles per section, the premium with its tax (the same tax HIRO's invoice bills) and the total, the main exclusions, special conditions, the terms, the small print (claims, cancellation, complaints, personal data), a signature, and a footer with the insurer's registration line and page numbers on every page. Two A4 pages each, in the insurer's language and number format. Every page says in the footer that it is a fictional sample.

Two differences are on purpose, so HIRO's check against HIPPO has something to find:

| Policy | HIRO's invoice | HIPPO | HIRO's check |
|---|---|---|---|
| Aviva CYB-55871-07 (cyber) | premium GBP 2,450.00 | the schedule says 2,150.00 | the premium differs from the policy |
| Länsförsäkringar AVB-339201 (business interruption) | billed | no schedule | not in HIPPO |

And one for the underwriter: Tryg's liability policy 62-004-1129 has a non-standard clause (*Klausul 14*), which the `cover` step reports as an issue, so its card says "Needs an underwriter's check". `tests/test_skeleton.py` checks the coupling against the hiro project itself when it is next to this one (`HIRO_PROJECT_DIR`).

Next to each `<name>.pdf` the script writes `<name>.json`: the correct answer (the scalar values and `complete`). The lists (`coverage_lines`, `exclusions`, `issues`) are not in the answer files: their wording varies from read to read.

**The demo mails** (`dummy_data/mails.py`): one per insurer, *"New policy schedules 2027: <policyholder>"*, with that insurer's schedules attached. Horizon's mail handler sorts them as *New policy* and hands each PDF to HIPPO as its own run, so after **Reset demo** the policies arrive in HIPPO as HIRO's invoices arrive in HIRO. In demo mode HIPPO's `GET /api/records` also answers from the same data (`dummy_data/register.py`), so HIRO's check works before anyone has pressed Store.

## Accuracy (development runs)

`make run` adds two evaluation nodes (`pipeline/evaluate.py`): `evaluate` compares each result with `<name>.json` and writes `eval.json` into the policy's run folder; `score` computes accuracy per key. The keys compared are the keys in the answer file. Numbers within 0.01, text ignoring case and surrounding spaces. The result is printed (`Accuracy: all keys right: 3/4 policies | premium 4/4 | ...`), stored in `run.json` and shown in `summary.md`.

## Front end (web page)

A React + Vite app in `frontend/`: drop one or more policy PDFs, and each gets a card with its status (ok / partial / failed), the lamp, the extracted values, the coverage lines, exclusions and issues, any problems, and the pipeline's steps (status, cache, time, tokens). Files are sent one after another; nothing is stored.

```bash
make up        # page on http://localhost:8081 (PORT=... to change; 8080 is HIRO's)
make down
```

Development with hot reload:

```bash
make dev-api                                       # API on http://localhost:8020
make dev-runs                                      # run service on http://localhost:8021 (SQLite in .runs-data/)
make dev-web                                       # page on http://localhost:5181, /api -> :8020 / :8021
cd frontend && npm run test                        # Vitest + Testing Library (API calls mocked)
```

## Inside Horizon (HIPPO)

**Inside Horizon, the tables are in Horizon's one database**: database `horizon`, schema `hippo`, with the login `hippo` (password `HIPPO_DB_PASSWORD` in this project's `deploy/docker/.env`), which owns only that schema and starts there. Look them up with `make hippo-db` in horizon, or `make db` there for every app's schema; Horizon's README, "The database", has the picture. Run on its own (`make up` here), the app keeps its own small database.

Horizon (the AI task board) runs this project as its policy app, HIPPO. Horizon holds no HIPPO code: this project reads, keeps and shows its results, and Horizon only gets a card per result (status, one line of text and a link). Compose here starts the same four containers Horizon would:

| Container | What it does |
|---|---|
| `hippo-pipeline` | `POST /policies`: reads one PDF with the settings in `hyperparams.py`; stores nothing (read-only) |
| `hippo-runs` | the service (`backend/service/`, `python -m service`, port 8002): takes PDFs from Horizon's mail handler (`POST /inbox`), reads each with `hippo-pipeline`, keeps everything in `hippo-db` (the PDFs in `hippo-documents`), reports each run to Horizon's board, answers other apps' policy lookups (`GET /api/records`), and serves the web page with the pipeline's API under `/api` (`service/web.py`) |
| `hippo-db` | HIPPO's database (PostgreSQL): every PDF, run, read and correction |
| `hippo-migrate` | once, before `hippo-runs`: `python -m database upgrade retention` |

**One PDF, one run, one link.** Each PDF is its own run, also when one mail brings several policies. Its id (`hippo-20261208-1a2b3c4d`) is also the task id in Horizon, and the card links to `/runs/<run id>`:

| Path | Page |
|---|---|
| `/runs/<id>` | One run: the values, lamp, lists, problems and steps, the PDF, the mail it came from, links to the other policies from the same mail, **Correct values**, **Store in the administrative tool** (Horizon moves the card to Completed) and **Read again** (the card goes back to Running; the PDF is read with the settings in `hyperparams.py` now) |
| `/runs` | The latest runs, with the lamp, policyholder and policy number, and the accuracy per field |
| `/` | The upload page (nothing stored, nothing sent to Horizon) |

The card's line says who and what, for example *"Vesterhavets Byggeselskab A/S: policy 40-118-0233 (commercial property: building), 2027-01-01 to 2027-12-31, premium DKK 38,450.00. Ready to store in the administrative tool."*, or ends with what to check and *"Needs an underwriter's check."*

**Correct values** (run page, while the result is ready to store): every key feature, and the coverage lines and exclusions (one per line). A correction never changes the read: it is its own row (`corrections`: the value read, the new value, who, when), and the page, the card's line and the stored policy use the values with the corrections on top. The corrected values are checked again with the pipeline's own `check` step, so the lamp and the card follow. The runs page shows the **accuracy per field**: of the stored policies, how many needed a correction of that value. HIPPO has no login: **Your name** at the top of each page says who is working (a link from Horizon fills it in from `?demo_user=`).

### HIPPO's policies, for other apps (HIRO)

A stored run is one of HIPPO's policies. Other apps look one up by its number, container to container, with the token the apps share:

```
GET /api/records?value=40-118-0233
Authorization: Bearer <INBOX_TOKEN>

{"app": "HIPPO", "field": "policy_number",
 "records": [{"policyholder": "...", "policy_number": "40-118-0233", "premium": 38450.0,
              "period_start": "2027-01-01", "period_end": "2027-12-31", "currency": "DKK", ...,
              "run_id": "hippo-...", "stored_at": "...", "stored_by": "Anna Jensen", "source": "stored"}]}
```

Newest first, with corrections applied; a run *marked as handled* (it could not be read) is not a policy. HIRO checks each line of a premium invoice against it: premium, period and currency (`HIPPO_URL` in HIRO's settings). The answer has the same shape as before HIPPO was its own project, so HIRO needs no change. In demo mode HIPPO also answers with the demo register (`dummy_data/register.py`): the sample policies above, so HIRO's check works before anyone has stored them. `/api/records` is not exposed through the web page.

The run service's settings are environment variables, not hyperparameters (`service/settings.py`: `DATABASE_URL`, `PUBLIC_URL`, `PIPELINE_URL`, `HORIZON_URL`, `HORIZON_API_KEY`, `HORIZON_PUBLIC_URL`, `INBOX_TOKEN`, `DEMO_MODE`, `DEMO_CONTROL_TOKEN`, ...). Standalone (`make up` here) it has no Horizon and no mailbox, so `/runs` stays empty. Horizon's demo controls reach `hippo-runs` (`/demo/status`, `pause`, `resume`, `reset`) when `DEMO_MODE=true` and `DEMO_CONTROL_TOKEN` match.

## HIPPO's database

Everything HIPPO does is kept in one database (`database/`), so the result of every read of every PDF can be found afterwards. Nothing is overwritten: **Read again** adds a read, a correction adds a row.

| Table | One row per | Holds |
|---|---|---|
| `documents` | distinct PDF | its SHA-256, first file name, size, the PDF itself |
| `runs` | PDF received from the mailbox | its id (also the task id in Horizon and the link `/runs/<id>`), `task_short_id` (the card's number, `#by6f`), the PDF's `document_sha256`, the mail (`mail_id`, `source`), status (`STAGED` → `RUNNING` → `READY` → `STORED`), when it was received and stored, and by whom |
| `reads` | time the PDF was read | `number` (1, 2, … for Read again), start and end, `outcome` (`ok`, `partial`, `failed`), `settings` (hyperparams.py as used) and `settings_hash`, `answer` (the pipeline's whole answer), `result` (JSON: summary, outcome, values, problems, error), the error |
| `corrections` | corrected value | `run_id`, `read_number`, `field`, `read_value`, `new_value`, `corrected_by`, `corrected_at` |
| `outbox` | update for Horizon | sent in order, retried while Horizon is down |
| `alembic_version` | — | the revision this database is at |
| `run_results` (view) | finished read | the policy's key features as columns (`insurer`, `policyholder`, `policy_number`, `line_of_business`, `period_start`, `period_end`, `currency`, `sum_insured`, `deductible`, `premium`) next to the run, the mail and the settings; `summary` and `result`; `latest` marks each run's latest read |

```sql
-- every stored policy (latest read), newest first
SELECT policyholder, policy_number, line_of_business, period_start, period_end, currency, premium, stored_by
FROM run_results WHERE latest AND run_status = 'STORED' ORDER BY stored_at DESC;

-- the run behind a card on Horizon's board (#by6f)
SELECT * FROM run_results WHERE task_short_id = 'by6f';

-- what underwriters corrected most
SELECT field, COUNT(*) FROM corrections GROUP BY field ORDER BY 2 DESC;
```

**Where it runs:** PostgreSQL in Docker (`hippo-db`, data in the `hippo-db-data` volume; on Azure: Azure Database for PostgreSQL – Flexible Server) and SQLite for the tests and `make dev-runs` (the same code, SQLAlchemy). `DATABASE_URL` decides. **Changing the tables: Alembic.** Every change is a revision in `backend/database/alembic/versions/` (`0001_baseline`: the tables as they were in December 2026; `0002`: documents outside the database). `python -m database upgrade` brings a database to the latest revision and rebuilds the `run_results` view; in Docker the one-shot `hippo-migrate` runs it before the service, which then refuses an older database (`MIGRATE_ON_START=false`); locally and in the tests the service upgrades on start. **The documents are not in the database** when `DOCUMENTS_URL` is set (Docker: the volume `hippo-documents`; Azure: Blob Storage); `DOCUMENT_RETENTION_DAYS` removes a stored run's document that many days after it was stored, keeping the run and its reads (0: kept). `TEST_DATABASE_URL=postgresql://…/hippo_test make test-py tests/test_runs.py` also runs the run-service tests on PostgreSQL (it empties that database: never point it at real data).

## Run as a service (Docker)

```bash
docker compose up --build -d          # web page + API on http://localhost:8081, keys from .env
curl --data-binary @policy.pdf -H "Content-Type: application/pdf" http://localhost:8081/api/policies

# or without compose (--read-only is required)
docker build -t policy-pipeline .
docker run --read-only -p 8081:8000 --env-file .env policy-pipeline
```

`POST /policies` takes the PDF as the raw request body (`Content-Type: application/pdf`; multipart forms are refused with 415) and returns the extracted policy, each step's status, any problems, and the settings it was read with. `GET /health` reports that it is up. As in HIRO, a request reads and writes no files (the image refuses to start on a writable filesystem), API keys come only from environment variables, bodies over 25 MB or that are not PDFs are refused (413 / 400), and keys are never baked into the image.

## API keys (.env)

Put keys in `.env` in the project root (gitignored; `.env.example` is the template).

- `LLAMA_CLOUD_API_KEY`: for `parse.engine="llamaparse"` (the default), cheapest tier `fast`. `LLAMA_CLOUD_BASE_URL` for EU keys.
- `GEMINI_API_KEY`: the `policy` and `cover` steps (`gemini-3.5-flash-lite`). On the free tier Google may use prompts and responses and asks not to send confidential or personal data: use the free tier for the synthetic samples only, and a paid key for real policies.
- `ANTHROPIC_API_KEY`: only if you switch a step to `provider="anthropic"` (and a Claude model) in `hyperparams.py`.

## Layout

```
main.py, hyperparams.py      the graph and its settings (shipped to other people: keep them minimal)
pipeline/                    the steps (nodes/), cache, LLM clients, runner, HTTP API: stateless
service/                     the service: the API, the background loop, settings
integrations/                Horizon, the pipeline API
policies/                     corrections, storing, lookups (review.py)
database/                    tables, revisions (alembic/), the documents, the run_results view, the queries
frontend/                    the web page (React + Vite), served by the service
dummy_data/                  sample policies, answer files, the demo register
tests/                       pytest (no API calls)
.data/<company>/*.pdf        input (not in the repository)
.run/<timestamp>/            one folder per run: summary.md, run.json, graph.png, per PDF 1_parse.md,
                             2_policy.json, 3_cover.json, 4_check.json, handoff.json, nodes.json, eval.json
.cache/<step>/<key>/         reuse store (never needs opening)
```

## When does a step run again? (cache)

Each step's result is cached in `.cache/<step>/<key>/result.json`. The key is the step's hyperparameters (its class in `hyperparams.py`, prompts and model included) and its input (the PDF's content for `parse`, the upstream step's result for the others). So changing `CoverParams` re-runs only `cover`; changing `ParseParams` re-runs `parse`, and the later steps only if the parsed text actually came out different.

**The step's code is not part of the key.** After changing a step's code without changing a setting, delete its cache folder (`rm -rf .cache/cover`).

## Hyperparameters

All of them live in `hyperparams.py`: one frozen class per step (`ParseParams`, `PolicyParams`, `CoverParams`, `CheckParams`) with its values as defaults, plus `RunSettings`, grouped in `PipelineConfig`. A section without a step, or a step without a section, fails when the graph is built. Fields no step read are printed as `WARN unused params: ...` after a run (`--strict` exits 2).

## Not done yet

- Storing is HIPPO's own database: connect the real administrative tool in `service/api.py` (`store_result`).
- Clause comparison against a library of standard clauses (today the `cover` step only flags clauses it thinks are non-standard).
- Policies longer than the model's context: one call per step reads the whole text.
