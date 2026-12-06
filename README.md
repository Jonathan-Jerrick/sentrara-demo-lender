# Demo Lender

Demo Lender is a fictional lender's borrower help app. It exists to show what
[Sentrara](#connecting-it-to-sentrara) looks like from a customer's side: a
borrower chats with a support assistant, and every message and answer passes
through Sentrara, which checks it, acts on it and records it.

Demo Lender is not a real company. Its loans, fees and policies are invented,
and the app says so on every screen. Please do not type real personal details
into it.

## What a borrower can do

- **Start as a new borrower.** Each browser gets its own private borrower,
  picked from a few loan profiles. There are no passwords and no shared
  accounts. A borrower and everything about them are deleted after 7 days
  without use.
- **Chat with the assistant.** Answers stream in and cite the lender's policy
  documents they were drawn from.
- **See personal data handled.** Share a PAN or Aadhaar number and the app says
  it was removed before the message reached the assistant.
- **Dispute a refusal.** A message a policy refused shows the policy's own
  message and a "This was a mistake" button. The dispute's status updates in
  the chat. Errors meant for the company's staff (a provider key, a budget, an
  outage) are shown to the borrower in plain words instead.
- **Watch the monthly allowance.** A meter shows tokens used and left, what used
  them, and tips. The composer closes when the allowance or a suspension says
  so, with the time it ends.
- **Choose about training.** Consent is off by default. Turning it on sends
  Sentrara the consent header; turning it off files a withdrawal.
- **Get or delete their data.** "Get my report" requests the borrower's own data
  report. "Delete everything" files an erasure request and deletes the app's
  own copy of the chat.

## How it is built

| Part                  | What it is                                                                   |
| --------------------- | ---------------------------------------------------------------------------- |
| `lender/`             | FastAPI backend: borrowers, chat relay, disputes, data requests, rate limits |
| `web/`                | React and TypeScript frontend, built with Vite and Tailwind                  |
| `alembic/`            | The database schema                                                          |
| `tests/`              | Backend tests, against Postgres and a stand-in for Sentrara's API            |
| `lender/contract.py`  | Checks the app's Sentrara client against a real Sentrara                     |
| `infra/provision.sql` | Creates the database and its two roles                                       |
| `Dockerfile`          | One image that serves the API and the built frontend                         |
| `compose.yml`         | Postgres, the migration and the app, for running it locally                  |

Conversation text is encrypted at rest with the app's own key and never
logged. Model answers are rendered as text, never as HTML. The borrower cookie
is signed, HttpOnly and SameSite=Lax, and every state change is
CSRF-protected. The app's runtime database role can read and write its tables
and nothing else.

## Running it

You need Docker, and a Sentrara instance with an application and a live API
key for it (see below).

```bash
cp .env.example .env
# Fill in the values; generate keys and passwords with: openssl rand -hex 32
docker compose up -d --build
open http://localhost:8090
```

`compose.yml` starts Postgres, creates the `lender` database and its roles,
runs the migrations, and serves the app on port 8090 of this machine only.
Behind a TLS proxy, set `LENDER_ENV=production` and `LENDER_PUBLIC_URL` to the
public address.

## Connecting it to Sentrara

Demo Lender talks to Sentrara the way any company's backend would: one base
URL and one API key, through Sentrara's OpenAI-compatible API.

| Variable                    | What to put there                                                                            |
| --------------------------- | -------------------------------------------------------------------------------------------- |
| `LENDER_SENTRARA_URL`       | The base URL of the Sentrara gateway, without `/v1`                                          |
| `LENDER_SENTRARA_KEY`       | A live API key of the Sentrara application the borrowers use                                 |
| `LENDER_SENTRARA_SMALL_KEY` | A live key of a second application with a small monthly allowance, for the allowance journey |
| `LENDER_MODEL`              | The model name the application allows (default `openai/gpt-oss-20b`)                         |

The keys stay on the server and never reach the browser. Each borrower's id is
sent as Sentrara's customer id, so allowances, disputes and data requests are
per borrower.

## Developing

Backend (Python 3.12, [uv](https://docs.astral.sh/uv/)):

```bash
uv sync --extra dev
uv run ruff check . && uv run ruff format --check . && uv run mypy lender tests
# Tests need a Postgres database made by infra/provision.sql and migrated:
LENDER_DATABASE_URL=postgresql+asyncpg://lender_app:<password>@127.0.0.1:5432/lender uv run pytest
```

The tests replace Sentrara with a stand-in that answers like its API, so they
run without one. To check that the stand-in still matches a real Sentrara:

```bash
LENDER_SENTRARA_URL=<gateway> LENDER_SENTRARA_KEY=<live key> uv run python -m lender.contract
```

Frontend (Node 24):

```bash
cd web
npm ci
npm run typecheck && npm run lint && npm test && npm run build
```
