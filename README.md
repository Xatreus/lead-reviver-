# Lead Reviver

Lead Reviver helps sales teams decide which conversations to reopen. Import leads from a CSV, see why each follow-up ranks where it does, and review an email, SMS or LinkedIn draft alongside the product guidance behind it.

[![CI](https://github.com/Xatreus/lead-reviver-/actions/workflows/ci.yml/badge.svg)](https://github.com/Xatreus/lead-reviver-/actions/workflows/ci.yml) · [Quick start](#quick-start) · [Unlock Docker](#unlock-your-workspace) · [Invite teammates](#give-a-teammate-access) · [Model providers](#model-providers) · [Deployment](#postgresql-and-docker-compose) · [REST API](#rest-api)

| What you want to do | Where to start | What you need |
| --- | --- | --- |
| Try nine fictional leads on your computer | [Local SQLite setup](#quick-start), then [try the sample](#try-the-sample) | Python and Git. No keys required. |
| Run your own Docker instance | [Docker Compose setup](#postgresql-and-docker-compose) | Docker, Python and the workspace key generated during setup |
| Join an existing team | [Unlock your workspace](#unlock-your-workspace) | The team's server URL and your individual workspace key from its administrator |
| Generate an AI draft | [Connect a provider](#model-providers) | One provider key. Local templates work without one. |

### A sample follow-up

Maya asked about onboarding 36 days ago. Her proposal is past its follow-up date. Lead Reviver puts her first, explains the **95/100** score, and saves a draft alongside the passage about the 30-minute pilot session. A teammate can reopen both later. **Nothing is sent automatically.** There is no email, phone or social delivery integration.

[![Nine fictional contacts ranked by score and a saved draft beside the approved pilot guide](docs/review.png)](docs/review.png)

## Quick start

Use Python 3.12–3.14 and Git. The local SQLite workflow needs no account, API key or Docker installation. Start in a fresh checkout. [Upgrading an existing installation](#upgrading-from-02) includes backup steps.

```sh
git clone https://github.com/Xatreus/lead-reviver-.git
cd lead-reviver-
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` on macOS/Linux. Then run the following commands from the repository root.

```sh
python -m pip install --require-hashes -r requirements.txt
python -m pip install -e . --no-deps
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open the [dashboard](http://127.0.0.1:8000). The default database lives at `data/lead_reviver.db`. The server migrates it on startup. [Interactive API docs](http://127.0.0.1:8000/docs) and [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) are enabled only in local mode without workspace keys. Anyone able to access the loopback service in this mode has admin access. Keep it on a private machine.

## Try the sample

1. In an empty **Queue**, choose **Load sample leads**. This writes nine fictional contacts to the current workspace. Use a disposable database when exploring.
2. Open **Knowledge → Add document → Use sample → Add document**. Search for `onboarding` to read the approved sentence.
3. Return to **Queue**, choose **Maya Chen**, and expand **Revival score**. She has 20 base points, 30 for contact age, 20 for an overdue follow-up, 15 for value and 10 for the proposal stage.
4. Choose **Email**, **Local template** and **Create draft**. In **Saved drafts**, open **Review sources** and compare the message with the passage. Try `Schedule a short call` as the goal or switch to SMS or LinkedIn.
5. Filter by **Do not contact** and select June. Her score is zero and drafting is blocked. The app checks eligibility again after model generation and before it saves a result.

Local templates recognize check-in, call/demo and information-sharing goals and can quote a sentence from the top match. A hosted model supports free-form goals and additional context. When an AI email arrives with an empty or missing subject, the app supplies a neutral follow-up subject. SMS and LinkedIn drafts have no subject. Check the recipient, wording, claims and permission to contact before copying anything.

## How the queue works

The API ranks matching records before pagination. Ties favor the newer lead ID. The score is a transparent rule of thumb. It does not estimate conversion probability.

| Signal | Points |
| --- | ---: |
| Active lead | 20 |
| Last contact 3 / 7 / 14 / 30 days ago | 6 / 14 / 22 / 30, highest applicable tier |
| No contact history | 10 in place of contact age |
| Follow-up at or before now | 20 |
| Deal value at least 1,000 / 10,000 | 8 / 15, highest applicable tier |
| Proposal or negotiation | 10 |

**Stale** means at least 14 days without contact or no recorded contact. **Due now** requires a follow-up timestamp. Both filters exclude opted-out, do-not-contact, won, lost and unqualified records. Those records score zero and cannot generate drafts. Keep deal values in one currency. All comparisons use UTC.

## Model providers

Select **Providers** for configuration status, model IDs and connection tests. The six services below offer free models, limited free allowances or developer access. Check the provider's terms, billing controls, data use and regional availability before using a key. An account on a paid plan may incur charges. The local template never makes model requests.

| Service and terms | ID | Default model | Server credential |
| --- | --- | --- | --- |
| [Groq](https://console.groq.com/docs/rate-limits) | `groq` | `openai/gpt-oss-120b` | `GROQ_API_KEY` |
| [Google Gemini](https://ai.google.dev/gemini-api/docs/pricing) | `gemini` | `gemini-4-hydrogen` | `GEMINI_API_KEY` |
| [Z.ai](https://docs.z.ai/guides/overview/pricing) | `zai` | `glm-4.7-flash` | `ZAI_API_KEY` |
| [NVIDIA developer endpoint](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b) | `nvidia` | `nvidia/nemotron-3.5-lightning-30b-a3b` | `NVIDIA_API_KEY` |
| [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) | `cloudflare` | `@cf/google/gemma-4-26b-a4b-it` | `CLOUDFLARE_API_KEY` and `CLOUDFLARE_ACCOUNT_ID` |
| [OpenRouter](https://openrouter.ai/openrouter/free) | `openrouter` | `openrouter/free` | `OPENROUTER_API_KEY` |

- **Server configuration** — Copy [.env.example](.env.example) to `.env` for local customization, or generate it using the Compose instructions below. Set the keys you have and restart the server. Environment credentials serve only the `default` workspace. Override any model using its uppercase ID followed by `_MODEL`. OpenRouter's router chooses an available free model for each request.
- **Dashboard configuration** — An admin can test a candidate key with a fictional lead. To enable encrypted storage, set `CREDENTIAL_KEY` to a Fernet key and restart. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep it separate from database backups. Saved credentials override server keys within their workspace. Removing a saved key exposes the existing server option again. Losing the encryption key requires restoring it or replacing the saved credentials.
- **Drafting** — Choose a configured service under **Draft with**. A request includes the name, company, stage, last-contact timestamp, notes, goal, tone, channel, additional context and up to three matched passages. Dedicated email, phone and deal-value fields stay out of the prompt. Free text can still contain personal information. Only use services authorized to process that data.
- **Backups** — Explicitly check **Allow backups** per draft. The primary goes first, then remaining configured providers in `AI_FALLBACK_ORDER`, once each. The default order is `groq,gemini,zai,nvidia,cloudflare,openrouter`. Set `off` to disable backups. Every attempt receives the same context. An unavailable primary credential requires a new selection. A failed generation can try the next service for up to 15 seconds per request within a 60-second generation budget. If none succeeds, no draft is written. Connection tests never use backups.

## Knowledge and evidence

Add a title, optional source label and approved text. Lead Reviver stores overlapping 900-character passages with 120 characters of overlap. Keyword search ranks by the fraction of distinct query terms found in the title or passage after filtering common words. It works with every provider and offline.

Opt into [Gemini embeddings](https://ai.google.dev/gemini-api/docs/embeddings) when indexing to send the document to Gemini and store 768-dimensional vectors. Select semantic search separately to send a query to Gemini. For drafting this query can contain the goal, notes, company and extra context. Selecting a different drafting provider does not enable semantic search. Local templates always use keyword search.

PostgreSQL uses pgvector cosine distance with an HNSW index. SQLite computes cosine similarity in process. Hybrid search keeps the stronger positive keyword or cosine score per passage. Scores indicate matches, not factual confidence. If Gemini fails, retry with semantic search off. Knowledge text and model output are untrusted. The displayed passages show what was supplied to the draft, not proof of every claim.

A saved draft retains the channel, provider, configured model, providers attempted and source snapshots, including passage text. Deleting a document removes it from new searches. To erase historical copies, remove the associated drafts or leads and apply your backup retention policy.

## CSV and contact data

Start with the [example CSV](app/static/example.csv). Admins can import a UTF-8 CSV up to 2 MB and 5,000 rows. The only required header is `name`. Optional columns are `email`, `phone`, `company`, `source`, `status`, `deal_value`, `notes`, `last_contact_at`, `next_follow_up_at` and `opted_out`. Export metadata columns are ignored on import. Dates accept ISO 8601, with UTC assumed for date-only and offset-free values. Use `true` or `false` for consent flags.

Supported stages are `new`, `contacted`, `engaged`, `proposal`, `negotiation`, `won`, `lost`, `unqualified` and `do_not_contact`. An invalid row rejects the complete batch. **Imports append records.** Match duplicates and honor contact suppressions across files before importing. Opt-outs apply to the individual record. Exports prefix spreadsheet formula-like cells with an apostrophe, including international phone numbers that start with `+`. Use database backups for exact recovery.

## PostgreSQL and Docker Compose

Use Docker Compose v2 and Python 3.12+ for the setup command. On a new checkout with no `.env`, run the following.

```sh
python -m app.setup_env
docker compose up --build -d --wait
```

The setup command creates a private `.env` beside `docker-compose.yml` with random database passwords, a workspace key and a credential encryption key. Each installation gets its own secrets. Setup leaves existing files untouched. Use `docker compose down` to stop the stack while retaining its database volume.

### Unlock your workspace

1. Open [Lead Reviver](http://127.0.0.1:8000) on the Docker host. If you are joining a team, use the HTTPS address and individual key your administrator gave you.
2. For your own new installation, open the repository's **`.env`** file in a text editor. Find `WORKSPACE_KEYS=default:admin:<your-token>`. Copy only the part after `default:admin:`, stopping at the first comma or end of line. The example file contains no working key.
3. Paste that token into **Workspace key** and select **Unlock**. You can now use the queue and local templates. A provider API key goes under **Providers** and cannot unlock the dashboard.

If you see the prompt again after a refresh, enter your token again. If a key fails, check that it belongs to this installation and that the server was recreated after any configuration changes. Keep the complete `.env` file private.

Compose uses PostgreSQL 16 with pgvector, runs migrations in a separate container and starts a non-root, read-only API with a restricted database role. Only the web port is published, on loopback. The service runs with `APP_ENV=production`. For shared access, follow the [deployment and restore guide](docs/operations.md) to configure HTTPS, trusted proxy settings, backups and monitoring. This repository does not provision an Internet-facing host.

## Workspace access

Set `WORKSPACE_KEYS` to comma-separated `workspace:role:token` entries. Generate a different random token for each person with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Use 32–128 URL-safe characters. Redeploy after adding, rotating or revoking tokens. The dashboard holds the bearer token in memory until lock or reload. API clients send `Authorization: Bearer <token>`. No authentication cookies are used.

| Role | Access inside its workspace |
| --- | --- |
| Viewer | Read contacts, metrics, history, provider status and knowledge. Search by keyword. |
| Editor | Viewer access plus creating and editing leads, blocking contact, drafting and semantic search. |
| Admin | Editor access plus lifting contact blocks, deleting records, CSV import/export, managing documents and provider keys, and reading the audit log. |

Workspace IDs come from credentials. Records and provider secrets are scoped in the application using a shared database. For stronger isolation, use separate deployments and databases. Use an identity-aware proxy for organizational sign-in and MFA. See [operations](docs/operations.md) for limits.

### Give a teammate access

The default Docker address works only on the computer running the app. For remote teammates, [configure HTTPS and the proxy](docs/operations.md#deployment-boundary) first. Cloning the repository creates a separate installation with its own data.

1. Generate a fresh token using the command above. Choose the least privileged role that supports the person's work.
2. Append an entry to the existing `WORKSPACE_KEYS` line in `.env`. To share the default workspace with an editor, the format is `WORKSPACE_KEYS=default:admin:<existing-token>,default:editor:<new-token>`. Replace both placeholders with real tokens. Keep the existing admin token.
3. Run `docker compose up -d --force-recreate --no-deps app` on the configured host. Send the teammate the server URL and only their token through a secure channel. To revoke access, remove their entry and recreate the app again.

## REST API

```sh
curl -H "Content-Type: application/json" -d '{"name":"Maya Chen","notes":"Asked about onboarding"}' http://127.0.0.1:8000/api/leads
curl -H "Content-Type: application/json" -d '{"title":"Pilot","content":"The pilot includes a 30-minute onboarding session."}' http://127.0.0.1:8000/api/knowledge
curl -H "Content-Type: application/json" -d '{"channel":"email","provider":"local"}' http://127.0.0.1:8000/api/leads/1/draft
```

These examples use a fresh, keyless SQLite database and a POSIX shell. Substitute the returned lead ID as needed. Use `provider`, `allow_fallback`, `semantic`, `channel`, `goal`, `tone` and `extra_context` to customize a draft. Channels are `email`, `sms` and `linkedin`. Tones are `friendly`, `professional` and `concise`.

| Method | Route | Purpose |
| --- | --- | --- |
| GET / POST | `/api/leads` | Search or create. Filters include `q`, `status` and `view=all/active/due/stale/blocked`. Use `offset` and `limit` (default 50, max 200). Count is in `X-Total-Count`. |
| GET / PATCH / DELETE | `/api/leads/{id}` | Read, change or remove a lead and its drafts. Pass the last `updated_at` in `If-Match` to reject stale edits. |
| GET | `/api/metrics` | Active pipeline, status totals, due, stale and draft counts |
| POST / GET | `/api/leads/import` / `/api/leads/export.csv` | Multipart field `file` or full workspace CSV download |
| POST | `/api/leads/{id}/draft` | Generate and save one draft. Defaults to local. |
| GET | `/api/leads/{id}/drafts` | Newest first, paged by `offset` and `limit` |
| DELETE | `/api/leads/{id}/drafts/{draft_id}` | Discard one saved draft |
| GET / POST | `/api/knowledge` | List documents or add `title`, `content`, optional `source` and `semantic` |
| GET | `/api/knowledge/search` | Supply `q`, optional `semantic=true` and `limit` from 1 to 10 |
| DELETE | `/api/knowledge/{id}` | Remove document and chunks |
| GET | `/api/providers` | Models, availability, role and backup order |
| PUT / DELETE | `/api/providers/{id}` | Save `api_key` and Cloudflare `account_id` or remove a saved credential |
| POST | `/api/providers/{id}/test` | Test supplied or configured credentials |
| GET | `/api/audit` | Recent actions with actor fingerprints and resource IDs |
| GET | `/health` / `/ready` | Process liveness / database readiness |

## Upgrading from 0.2

1. Stop writers and back up the database and current configuration. For Compose, retain the volume, project name, PostgreSQL major version and original owner password.
2. Review [.env.example](.env.example). Keep your `GEMINI_API_KEY`. Remove obsolete model overrides. Add the new workspace and encryption keys and separate `APP_DB_PASSWORD`. See [existing deployments](docs/operations.md#existing-deployments).
3. Run the new server on a copy first. Local startup recognizes the original unversioned SQLite tables. Compose applies Alembic automatically. For separately managed PostgreSQL run `alembic upgrade head` with a migration account before starting the API.
4. Existing records belong to `default`. Old drafts retain their text. Historical model IDs and source passages that were never stored cannot be reconstructed. Re-index documents created with a different embedding model.
5. API callers should explicitly send `"provider":"gemini"` to request Gemini. Semantic indexing and retrieval require `"semantic":true`. Listings now use pagination and priority order. Health checks no longer disclose provider settings.

## Development and verification

```sh
python -m pip install -e ".[dev]"
ruff check app tests migrations
ruff format --check app tests migrations
python -m pytest
node --check app/static/app.js
python -m pip install playwright
python -m playwright install chromium
python tests/browser_smoke.py
```

**Live provider check.** Groq (`openai/gpt-oss-120b`) generated an email for a fictional lead through the Docker stack. The saved draft included a subject, the correct 30-minute onboarding duration and the supporting passage. Gemini, Z.ai, NVIDIA, Cloudflare and OpenRouter have automated integration coverage with simulated responses. Live generation for those five remains unverified.

CI checks Python 3.12, 3.13 and 3.14, Chromium and a migrated Compose stack. Tests use simulated provider responses and synthetic embeddings. They cover routing and failure handling without using live keys. Test each configured endpoint in **Providers** before using real data. The [PostgreSQL check](tests/postgres_smoke.py) verifies the index, role and vector retrieval with a rolled-back fixture.

The API uses FastAPI, Pydantic, SQLAlchemy, Alembic and HTTPX. Static browser assets need no build step. Update dependencies in `pyproject.toml` and regenerate the production lock with `uv pip compile pyproject.toml --universal --generate-hashes --output-file requirements.txt`. Rebuild and retest before upgrading.

[MIT license](LICENSE)

## Reuse previous wording

For AI drafts, check **Share up to 3 recent unsent drafts** or pass `"use_draft_history": true` to `POST /api/leads/{id}/draft`. This is off by default. Only drafts for the current workspace, lead and channel qualify. The selected provider and any explicitly allowed backups receive the same excerpts (160 subject characters and 800 body characters per draft). The excerpts are wording examples. They do not establish previous contact or product facts. The current knowledge search supplies those facts. Local templates do not use this option. Delete saved drafts to remove them from future context.
