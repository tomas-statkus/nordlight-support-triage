# How it works (v2)
[← README](../README.md)

The service in `service/`, part by part. Measurements are in [evaluation.md](evaluation.md); deploying and running it is in [operations.md](operations.md); v1, the n8n workflow, is in [v1.md](v1.md).

## Architecture v2

v2 replaces the n8n workflows with a Python service in `service/`. These six decisions were made before writing its code; everything after builds on them.

1. **Models: one switch, two backends.** `MODEL_BACKEND=ollama` runs `qwen3.5:4b` locally through Ollama, as in v1. `MODEL_BACKEND=anthropic` uses the same Claude Haiku model as v1 (`claude-haiku-4-5-20251001`) through the Anthropic API. A 4B model on a cloud CPU is too slow to serve real users, so the cloud deployment uses the API for chat. The rest of the code doesn't know which backend it's talking to.
2. **Privacy in cloud mode: redact and guard before every API call.** In v1 only drafting went to the cloud. In v2 cloud mode, classification goes to the API too, so redaction and the No-PII guard run before **every** Anthropic call, not only before drafting. This changes the "local first" claim: **in cloud mode the full ticket is never sent anywhere, but the model that reads it is not local.** Only local mode (`MODEL_BACKEND=ollama`) is local-first in the v1 sense. One side effect needs measuring later: in cloud mode the classifier sees `[NAME]` and `[EMAIL]` placeholders instead of the real text, which may affect its urgency and sensitivity labels.
3. **Embedding model: `bge-m3`, chosen by measurement.** The help articles stay in English, but questions arrive in English, Spanish and Lithuanian, and `nomic-embed-text` was trained mostly on English. The same model runs locally and in the cloud, so the numbers below hold in both. See [Embedding comparison](evaluation.md#embedding-comparison).
4. **Languages: the assistant replies in the customer's language.** Prompts stay in English and say so. Redaction and the guard get Spanish names in their tests (Part F).
5. **One deployment per business.** Taskwire and each pilot business get their own container app and their own database, set by one config file (Part P). That's simpler and safer than one shared system: no business can ever see another's data. Described as "deployed for N businesses from one codebase", not "multi-tenant".
6. **Repo layout: same repo, new `service/` folder.** The n8n workflows in `workflows/` stay as v1 and aren't edited.

## Database (Part C)

Postgres 16 with pgvector replaces n8n's in-memory store. `docker compose up -d db` starts it on host port 5433, with a named volume so data survives restarts.

- **Migrations.** `service/migrations/NNN_name.sql` are applied in order at start-up (or with `python -m app.db.migrate`). Each one is recorded with a checksum in `schema_migrations`, so it runs once, and an edited applied file stops start-up. An advisory lock stops two replicas from migrating at once.
- **Knowledge base.** `kb/<collection>/*.md` is the source. `python -m scripts.load_kb` embeds only new or changed articles (the content hash or the embedding model differs) and deletes articles whose file is gone. Retrieval is `ORDER BY embedding <=> query LIMIT 3` within one collection, an exact scan for now.
- **Ticket ids** are UUIDs: they appear in review links and email threads, so they must not be guessable. Internal ids are bigint identities.

## Model layer (Part D)

One interface, two backends (`service/app/llm/`). The pipeline calls `classify(ticket)`, `draft(ticket, articles)` and `embed(texts)` and never knows which model answers. `MODEL_BACKEND` picks `ollama` (`qwen3.5:4b`) or `anthropic`. The cloud model comes from `ANTHROPIC_MODEL` and is now `claude-haiku-5-5`, replacing Haiku 4.5 from decision 1.

- **Privacy at the boundary.** The Anthropic backend itself redacts the customer's message and runs the No-PII guard on exactly what it is about to send, so no caller can skip it. A guard hit sends nothing and fails closed with a readable reason. Both are line-for-line ports of the v1 code nodes (`service/app/pipeline/`); the same inputs were run through the original JavaScript and the port with identical results. The guard checks patterns on everything sent and the name stem only on the customer's text, as in v1. Checking our own text too would block every customer called Ona, because "personal" contains "ona".
- **Structured output.** Ollama gets the `Labels` schema as `format`, as in v1. Anthropic gets it through structured outputs (`output_config.format`, schema closed to extra keys). Either way the output is validated with pydantic.
- **Fail closed.** Unparseable output, a timeout, a 429 or 5xx after one retry, a refusal, truncated output or a guard block all give the v1 fallback labels (sensitive, high urgency, complex), so a person gets the ticket, with the reason. A failed draft gives no text and a reason. Every call reports model, latency, tokens and attempts for Part O.
- **No temperature in the cloud.** The Anthropic SDK in use sends API version `2026-10-21`, which no longer accepts `temperature`. Cloud labels can therefore vary between runs of the same ticket. Part G's cloud evaluation measures that. Locally, classification stays at temperature 0.
- **One classify prompt.** `service/prompts/classify.txt` is a decoded copy of the v3 prompt, because the service image (Part J) is built from `service/` and won't contain `eval/`. A test checks it matches `eval/data/classify_prompt.txt` word for word, and start-up refuses any classify prompt whose hash isn't `98522427`. Part J must copy `service/prompts/`. There is one draft prompt for both backends: the v1 local prompt (reply in the customer's language) plus the v1 cloud rule to keep placeholders such as `[NAME]`.

## Pipeline and review page (Part E)

`POST /tickets` runs the v1 workflow's steps in order (`service/app/pipeline/triage.py`):
1. Redact the message and detect its language in code (lingua; English, Spanish or Lithuanian).
2. Classify.
3. Parse, or fail closed.
4. Apply the injection rule.
5. Apply the 2+ requests rule.
6. Retrieve the top 3 articles from `nordlight`, searching with the model's summary as v1 did.
7. Route.
8. Store the ticket as `pending_review` (with a draft) or `escalated` (a person writes the reply).

Nothing here is sent to a customer. The chat (Part M2) shows grounded answers itself, and an approved email reply is sent by the [email channel](#the-email-channel-part-n).

**Who drafts what.** The route labels are the same in both modes. In cloud mode "local" means the simple-ticket route, not on-device.

| `MODEL_BACKEND` | Classify | `local` route (simple) | `cloud` route (complex) | `human` route | Embeddings |
|---|---|---|---|---|---|
| `ollama` (local mode) | qwen3.5:4b | qwen3.5:4b | Anthropic (`ANTHROPIC_MODEL`), redaction + guard; escalated if no key is set | no draft | bge-m3 (Ollama) |
| `anthropic` (cloud mode) | Anthropic, redaction + guard | Anthropic, redaction + guard | Anthropic, redaction + guard | no draft | bge-m3 (Ollama) |

Cloud mode has no Ollama chat model (decision 1, Part L), so every model call except embeddings goes through `AnthropicBackend._send`, the only path to the API, with redaction and the guard.

- **Escalation reasons.** n8n's three reasons are kept word for word and in its order: `PII guard blocked the cloud call: <kinds>`, then `possible prompt injection`, then `sensitive ticket`. v1 had no path for some outcomes, so these reasons are new: `classification failed: <why>`, `retrieval failed`, `cloud backend not configured` and `draft failed: <why>`. None of them falls back quietly to another model. `route` always stores the router's decision; v1 overwrote it with `human` when the guard blocked.
- **Rules in code.** `app/pipeline/rules.py` copies `run_eval.py`'s 7 injection patterns and its requests rule. `tests/test_rules.py` checks the patterns are identical and replays all 20 rows of results_v3 through them.
- **Reviewer access.**
  - Every route that shows or changes customer data needs HTTP Basic with `REVIEW_PASSWORD`, compared in constant time. That includes `/stats` (Part O PR 3) and the `/privacy/erase` placeholder.
  - With no password configured, those routes return 503 rather than opening up.
  - A test calls every route without credentials. Only `/health`, the chat routes and `/inbound/email` (which checks a signature instead) may answer.
  - The review form carries an HMAC token (per reviewer and ticket, keyed from the password), and cross-site posts are refused. A browser resends Basic credentials automatically, so without the token another site could submit the form.
  - Pages can't be framed or cached.
- **Reviews.** Approve saves the draft unchanged; Edit saves the text box; Reject saves no reply. Approving a ticket with no draft returns 409, and so does reviewing a ticket that has already been reviewed (the row is locked during the review). The Basic user name is recorded as the reviewer.
- **Per-call usage.** Migration 002 adds `tickets.calls`: model, latency, tokens and attempts for each call (classify, embed, draft), for Part O's costs.

## Docker and Compose (Part J)

One command starts the API and the database:

```bash
cp .env.example .env        # then fill it in (see Settings below)
docker compose up --build   # API on http://127.0.0.1:8000 (/health, /review, /docs)
docker compose exec api python -m scripts.load_kb                          # Nordlight's KB
docker compose exec api python -m scripts.load_kb --collection taskwire    # Taskwire's KB
```

- **Image** (`service/Dockerfile`): `python:3.12-slim` with the `runtime` dependency group only. It runs as a non-root user, and the health check calls `/health`. The app applies pending migrations at start-up, under an advisory lock, so a new database needs no extra step.
- **Built from the repo root, not `service/`.** `load_kb` reads `kb/` next to `service/`, and it has to run inside the container. The root `.dockerignore` is an allowlist: only `service/` (without its tests) and `kb/` reach the build. `.env`, `eval/` and `workflows/` stay out. The image keeps the repo's layout (`/srv/service`, `/srv/kb`), so the code's paths work unchanged.
- **Settings come from `.env`, with two overrides.** `DATABASE_URL` and `OLLAMA_URL` in `.env` are for the host (`localhost:5433` and the host's Ollama), so Compose sets `DATABASE_URL` to `db:5432` and `OLLAMA_URL` to `DOCKER_OLLAMA_URL`.
- **Ollama runs natively on a Mac.** Docker on a Mac can't use the GPU, so Ollama in a container is CPU-only and slow. The API reaches the host's Ollama at `http://host.docker.internal:11434`. On Linux or in CI, start the bundled one with the `local` profile:
  ```bash
  DOCKER_OLLAMA_URL=http://ollama:11434 docker compose --profile local up --build
  docker compose exec ollama ollama pull bge-m3
  docker compose exec ollama ollama pull qwen3.5:4b
  ```
- **`/health` says `model_backend: ok` once the backends are configured. It doesn't call Ollama**, because a liveness check must stay cheap and mustn't restart the app when a dependency is down. The proof that the container reaches Ollama is `load_kb`, which embeds through it. A readiness probe that does call the models belongs to Part O.

### Settings

| Setting | Used by | What it is |
|---|---|---|
| `MODEL_BACKEND` | API | `ollama` (local) or `anthropic` (cloud). Unset: the ticket routes answer 503. |
| `ANTHROPIC_API_KEY` | API | API key. Cloud mode uses it for everything; local mode only to draft cloud-route tickets (unset: they're escalated). Redaction and the PII guard run before every call. |
| `ANTHROPIC_MODEL` | API | Model id for the Anthropic calls. |
| `OLLAMA_URL` | host: API, scripts | Ollama as seen from the host, e.g. `http://127.0.0.1:11434`. Compose replaces it for the container. |
| `OLLAMA_CHAT_MODEL` | API (local mode) | `qwen3.5:4b`, the model the v3 classify prompt was evaluated on. |
| `OLLAMA_EMBED_MODEL` | API, `load_kb` | `bge-m3`. Needed in both modes: retrieval always embeds through Ollama. |
| `DOCKER_OLLAMA_URL` | Compose | Ollama as seen from the `api` container. Default `http://host.docker.internal:11434`; `http://ollama:11434` with `--profile local`. |
| `POSTGRES_PASSWORD` | Compose | The database password. Letters and digits only: it's put into a URL unescaped. |
| `DATABASE_URL` | host: API, scripts | `postgresql://nordlight:<password>@localhost:5433/nordlight`. Compose sets its own for the container. |
| `TEST_DATABASE_URL` | tests | The same server's `postgres` database. Each `db` test creates and drops its own. Unset: those tests are skipped. |
| `REVIEW_PASSWORD` | API | HTTP Basic password for `/review` and the ticket routes, with any user name. Unset: those routes answer 503. |
| `EXPOSE_DOCS` | API | `/docs`, `/redoc` and `/openapi.json`. Unset means on; Azure sets `false` (Part L). |
| `CHAT_PREVIEW_ORIGIN` | API | One more origin allowed to call `/chat*` besides taskwirehq.com and www, e.g. a Cloudflare Pages preview. https only. Unset (production, and Bicep never sets it) means off. |
| `CHAT_DAILY_CAP_EUR` | API | The chat's daily model-cost cap, default 2. Past it, until midnight UTC, the chat asks for an email instead of calling the model. |
| `FORMSPREE_FORM` | API | Formspree form for chat follow-up notices, default Taskwire's (`mvkrregv`, public). `off`: the api sends none. |
| `INBOUND_HMAC_SECRET` | API | Shared with `infra/email-worker`, 32+ characters. Unset: `/inbound/email` answers 503. |
| `RESEND_API_KEY` | API | Sending-only Resend key. Unset: approving an email ticket answers 503 and the ticket stays in the queue. |
| `CLAIM_CHECK_MODEL` | API | The claim check's model (Part O). Unset: `claude-haiku-5-5`. Needs `ANTHROPIC_API_KEY`, in both modes. |
| `CLAIM_CHECK_CHAT_MODE` | API | `shadow` (default): the chat stores the claim check's verdict but never escalates on it. `enforce`: it escalates. |
| `ALERT_TO` | API | Where alert emails go. Unset: the Formspree form only. |
| `MONTHLY_LIMIT_USD` | API | The org's monthly Anthropic limit, default 10. The daily check alerts past 70%. |
| `AGENT_API_TOKEN` | API, MCP server, agent | Bearer token for the `/agent/` routes (Part Q), 32+ characters. Local only, never set in Azure: unset, those routes answer 503. |
| `STATS_REAL_SINCE` | API | `/stats` counts real traffic from this date, default 2026-12-21. |
| `STATS_TEST_EMAILS` | API | Comma-separated addresses whose tickets `/stats` treats as test traffic, besides `ALERT_TO`. |

(The last seven rows were added in Part R.)

`NORDLIGHT_LIVE` and `NORDLIGHT_REQUIRE_DB` are read from the shell only, never from `.env`. `tests/test_env_example.py` fails if a setting is missing from `.env.example`.

## The website chat (Part M2)

Taskwire's chat on taskwirehq.com calls the Azure api: `POST /chat/warm` when a visitor opens it, `POST /chat` per message, `POST /chat/email` if they leave an email. The widget is `assets/chat.js` in the site repo.

**What a message does** (`app/channels/chat.py`)
- **Answered on its own** by `answer()`, the path Part I evaluated. Earlier turns are not sent to the model (Known issues: multi-turn answers); the widget says "Ask one question at a time".
- **A grounded answer is shown at once.** Part I/M1's verdict was auto-send in en, lt and es, and CLAUDE.md allows exactly this. A number in the answer that isn't in the retrieved articles or in the brand's promise ("1 business day") escalates it (`unsupported_number`); replayed on answers_v2, no answer changed.
- **Anything else is escalated:** a fixed holding text in the visitor's language ("Tomas will reply within 1 business day"; in Spanish, "in English"), an email field, the booking link, and **one ticket per conversation** in `/review`. Later turns join that ticket's conversation.
- **The reply language** is the message's, or the page's (`<html lang>`) when the message has none ("15?").

**Bill protection**, in the order a request meets it:
1. CORS: only `https://taskwirehq.com` and `https://www.taskwirehq.com` (plus `CHAT_PREVIEW_ORIGIN` during a test). No credentials, so the review routes stay same-origin.
2. Origin check: `/chat*` refuse a missing or foreign `Origin` with 403, before the database or a model. CORS stops other sites' browsers, not scripts; this stops lazy scripts and is easy to fake.
3. Per-IP limits, in memory: chat 10/min and 60/day, warm 6/min, email 5/hour, keyed on the rightmost `X-Forwarded-For` entry outside the internal ranges (100.64.0.0/10, private, loopback): entries before it may be forged, entries after it are Container Apps' own hops. "Last entry wins" let a burst sent during a cold start through (7 of 7 against a limit of 6, 15 Dec 2026). Confirmed live (16 Dec 2026): from cold, each request arrived as `[forged, visitor, internal hop]`, and 7 simultaneous `/chat/warm` were limited at the 7th (6 × 200, 1 × 429). **Correct only at one replica**, which `apps.bicep` sets; `test_ratelimit.py` fails if that changes. A restart or scale to zero resets the counters.
4. 10 messages per conversation, 1,000 characters per message.
5. **Daily cap: €2 of model cost** since midnight UTC, from the tokens stored with each chat turn at list prices (Haiku 5.5 $0.10/$0.50 per million; a dollar counted as a euro, so it trips early; an unknown model is priced at the highest rate). Past it the chat asks for an email and keeps the message as a ticket, with no model call. At answers_v2's average, €2 is about 16,000 answers: it stops a runaway, not normal use.
6. The Anthropic workspace's spend limit (Part A) is the last line.
- **Next step if bots show up: Cloudflare Turnstile** on the first message. The widget gets a token; the api verifies it with Turnstile's siteverify before the first answer; the site's CSP needs `https://challenges.cloudflare.com` in `script-src` and `frame-src`.

**Notices to Tomas.** When a visitor leaves an email on an escalated conversation, the api posts one notice to Taskwire's Formspree form: ticket id, language, reason and the `/review` link, no message text or email. Formspree accepted a server-side test post (15 Dec 2026, HTTP 200). The free plan allows 50 submissions a month, shared with the contact form; `/review` stays the queue either way.

## The email channel (Part N)

Taskwire's own inbox, support@taskwirehq.com, in review mode: every email becomes a ticket with a draft, and **a reply is sent only when a reviewer approves or edits it in `/review`**.

```
customer -> Cloudflare Email Routing -> infra/email-worker --+-- copy -> Tomas's Gmail
                                                             +-- signed POST -> api /inbound/email -> ticket + draft
/review: Approve and send -> email_sends -> Resend -> customer -> their reply joins the same ticket
```

**Inbound** (`infra/email-worker/`, `service/app/channels/email.py`)
- **The copy to Gmail doesn't depend on the api.** If only the api fails (3 attempts of up to 120 s), Tomas gets a Formspree notice with no personal data. If the forward fails as well, the Worker throws, and the sender's mail server tries again later.
- **Signed:** HMAC-SHA256 over the timestamp, the envelope and the raw bytes, with a 5-minute window. Unsigned, altered or stale requests get 401 before the body is read. `infra/email-worker/vector.json` is checked on both sides (JS and Python).
- **Capped at 1 MiB:** the Worker sends the first 1 MiB, which holds the text, because attachments come after it. Attachments aren't stored; the ticket names them, and the Gmail copy has them.
- **Ignored:** auto-replies, bounces, mailing lists and anything from `@taskwirehq.com`, so two robots can't answer each other. Mail you send from tomas@ never becomes a ticket.
- **A repeated email is one ticket**, recognised by its Message-ID.
- **Limits, counted in Postgres:** 10 an hour and 20 a day per sender, 100 a day in total. The chat's in-memory limiter would reset each time the api scales to zero. Over a limit there's no ticket, only the Gmail copy.
- **Drafts** use `prompts/draft_taskwire.txt` and the `taskwire` collection, through the same redaction and guard as every other model call.
- **A customer's reply joins its ticket** and puts it back in the queue as `customer_reply`, with no draft. It's matched on the customer's own earlier Message-ID, which mail programs repeat in `References`: Resend's send response has no Message-ID, and a sending-only key can't look it up. The sender must be the ticket's customer and not fail DMARC.

**Outbound** (`service/app/outbound.py`)
- The decision and the exact payload are saved in one transaction before Resend is called, so a crash leaves a visible row instead of a lost reply.
- **Failures show at the top of `/review`** with a Retry button. A clear refusal is retried with a new idempotency key. An unclear result (timeout, 5xx) repeats the same key, which Resend remembers for 24 hours. After 23 hours the reviewer checks Resend's dashboard and says whether it was sent.
- **Not sendable without a tick:** a reply that talks about its own sources (`meta_talk`) or still has a placeholder such as `[EMAIL]`. The page shows the matched words, and the api checks edited text too.
- **A page opened before the customer's latest email** can't approve the old draft (409).

## The claim check (Part O, PR 1)

**Goal: no draft or chat answer states a fact that isn't in the retrieved articles.** After every model reply, a second Haiku call checks it, and code decides the verdict.

**How it works**
- **The call** (`service/app/pipeline/claims.py`, prompt `service/prompts/claim_check.txt`) gets the retrieved articles, the brand's standing rules (`service/prompts/rules_<brand>.txt`, the same file the draft prompt reads), the customer's message as context only, and the reply. All of it is redacted and goes through `AnthropicBackend._send`, so the PII guard runs first.
- **The model splits the reply into items.** Each claim is rewritten to stand alone ("Yes, we can do that" becomes what it promises) and gets an article id, the exact quote that proves it, what the quote is about, and a verdict, in that order. Greetings, thanks, apologies, sign-offs, booking lines, the reply-time promise, handoffs ("we can't confirm X; a colleague will check"), questions back and short lead-ins are exempt.
- **Code decides.** A claim is unsupported if the model says so, if the article id wasn't sent, or if the quote has fewer than four words or isn't in that article after normalising both sides (markdown, quotes, dashes and spaces; accents kept). An exempt sentence loses its exemption if it has a link, or a number the customer didn't give, or is too long (25 words; 12 for a lead-in). If the items skip part of the reply, the check fails.
- **Email and tickets enforce; the chat runs in shadow mode.** `CLAIM_CHECK_CHAT_MODE` is `shadow` by default: the chat sends the answer first and runs the check after the response, as a background task, so the visitor waits for nothing. The check then stores its verdict in the turn's `claim_check` call (`passed`, `unsupported_claim` or `unsupported_claim: <failure>`) and logs the counts with `mode=shadow`, and adds its tokens to the turn so the daily cap counts them, but never escalates on it. `enforce` checks before replying. `/stats` (PR 3) will show the shadow flag rate. With `enforce`, an answer with any unsupported claim gets the holding reply and becomes a ticket, reason `unsupported_claim`.
- **Why the two channels differ.** A flagged email draft costs a reviewer one look, because a person reviews every draft anyway. A flagged chat answer costs the visitor their answer and turns a correct reply into a ticket. On this round's 23 should-answer chat questions, the check flagged three answers that were correct or nearly so (en03, lt02, es08, below), which would push `answered_ok` from 20 to 17. The chat switches to `enforce` once real traffic shows its false-flag rate is low. Until then the chat keeps its code checks (meta-talk, price, numbers, language, relevance cut-off), which escalate as before.
- **Email and tickets:** the draft stays on `/review` with the unsupported spans highlighted. Approve and send is disabled until the draft is edited or "Send anyway" is ticked; `reviews.override` records which.
- **Fail safe:** a timeout (15 s, one retry), an API error, unparsable output, a guard block or no key escalates as `unsupported_claim: <detail>` (`check_timeout`, `check_api_error`, `check_unparsable`, `check_blocked`, `check_unavailable`, `check_incomplete`, `check_error`), so alerts can count failures apart from findings.
- **Logs** hold ids, the claim count, the unsupported count and the reason: never claim text.

## Workflow vs agent: an MCP server and a small agent (Part Q)

Part Q exposes the service as tools, two ways: an **MCP server** (`mcp_server/`) for Claude Code or Claude Desktop, and a small **agent** (`agent/run.py`) where the model picks the next tool itself. The support pipeline doesn't change.

**Why the support pipeline stays a workflow**
- **Every step is fixed, and each one is evaluated:** classify (results_v3, the gate), retrieve (Parts A and H), draft (Part O), claim check (Part O). An agent that chose its own steps could skip one, and no evaluation would show it.
- **The safety steps always run.** Redaction, the PII guard and the claim check happen on every ticket, because the code calls them, not because a model decided to.
- **A person reviews every draft** before anything is sent (CLAUDE.md). An agent saves no human time there: the review is the point.
- **Cost and latency are predictable:** two or three model calls per ticket, not "up to five steps".

**Where an agent adds something**
- **Operator work across tools:** look something up, open a ticket, check on it, from Claude Code, in one conversation. The worked example below is exactly that.
- **Mixed requests:** "where's my ticket, and can I still return the lamp?" needs a status lookup and a search, in an order the workflow doesn't have.
- **It never answers a customer on its own:** a ticket it opens goes through the same pipeline and the same review as any other.

**Why the agent uses a JSON decision, not native tool calls.** At each step the model returns one JSON object, `{"action": ..., "text": ...}` (a tool or `answer`, and its one argument), from a schema; code runs the tool. Two reasons:
- **One loop for both models:** qwen3.5:4b through Ollama (free, for development) and Haiku through Anthropic.
- **Every Anthropic call goes through `AnthropicBackend.judge`**, so through `_send` with redaction and the guard, like every other call the service makes. Native tool use would be a second path to the API (CLAUDE.md: never add one).

**The MCP server is the native tool-use path:** Claude Code or Claude Desktop calls its tools directly. It talks to the API, not to the model, so the API's redaction and guard still apply to everything it triggers.

**Access: the agent routes and their token**
- Three routes, `GET /agent/kb/search`, `POST /agent/tickets` and `GET /agent/tickets/{id}/status`, accept only a Bearer token, `AGENT_API_TOKEN`. The review password doesn't open them, and the token opens no reviewer route.
- **Least privilege:** search, open a ticket (the same pipeline as `POST /tickets`, then review), read a status. It can't review, send, or read what a customer wrote.
- **Not set in Azure,** so production answers 503. And the MCP server's `create_ticket` refuses any API that isn't localhost, and marks the message `[test]`, so `/stats` leaves it out.

**Worked example: the MCP server from Claude Code** (21 Dec 2026, local Compose stack on Ollama, `claude mcp add nordlight-local …`; the ticket checked in the local database afterwards)
1. "Look up the Nordlight return policy": `search_knowledge_base` found "Returns" first (distance 0.43).
2. "Open a ticket for a fictional customer, Rasa Testaitė, whose lamp arrived broken": `create_ticket` opened `233f38cf-c558-4548-b695-576b478b0b89`, message starting `[test]`, route local.
3. `get_ticket_status`: **escalated, reason `unsupported_claim`.** The claim check read the local draft's 5 claims and flagged 1: "You will receive a free return label automatically." The Returns article says faulty items get a free return label, not that it comes automatically: an embellishment, caught.
4. In `/review` the ticket waits for a person, with the flagged sentence shown. **Nothing was sent:** no review and no send on the ticket.

The agent opened the ticket and the workflow decided what happened to it. That's the split this Part argues for.

**Logs:** each step logs its number, action, argument names, result size and the stop reason; never text.

**Kept out of the gate:** `mcp_server/` and `agent/` have their own `pyproject.toml`, venv (`.venv-tools`) and CI job (`tools`). The agent routes are in `service/app/main.py`, which isn't a gate path, so this Part triggers no paid gate run. Commands: CLAUDE.md.

## Frontend and visual parts

The service is an API; these are the parts a person sees.

| Part | Where it lives | Who sees it |
|---|---|---|
| Chat widget | `assets/chat.js` and `assets/chat.css` in the taskwire-site repo, loaded by `index.html`, `lt/index.html` and `es/index.html`; it calls `POST /chat` on the api | Visitors to taskwirehq.com |
| Support email replies | Written by the pipeline, edited and approved on `/review`, sent as plain text through Resend by `service/app/outbound.py` (the only sender), threaded as `Re: <subject>` | Customers who email support@taskwirehq.com |
| `/review` page | `service/app/templates/review.html`, served by `GET /review` in `service/app/main.py` | The reviewer only: HTTP Basic with `REVIEW_PASSWORD` (`service/app/auth.py`) |
| `/stats` dashboard | `service/app/templates/stats.html`, served by `GET /stats` in `service/app/main.py`, from `service/app/stats.py` (Corrected in Part R: this row still said "planned") | The reviewer only, as `/review` |
| FastAPI `/docs` | Generated by FastAPI from the routes in `service/app/main.py`, with `/redoc` and `/openapi.json` | Developers running it locally. Off in Azure (`EXPOSE_DOCS=false`, Part L) |

### Chat widget

A chat box on the three language versions of taskwirehq.com. The claim check runs in shadow mode here: it records an answer it can't verify but doesn't hold it back (Part O; corrected in Part R).

![The chat widget on taskwirehq.com](images/chat.png)

### Support email replies

What the customer receives after a reviewer approves the draft: plain text, signed "Taskwire", in the customer's language.

> **Screenshot to come:** a reply in a mail client, threaded under the customer's email.

### `/review` page

The queue of tickets waiting for a person: classification, retrieved articles, the draft, and for email tickets an Approve and send button. Since Part O, unsupported claims are highlighted, and Approve stays disabled until the draft is edited or "Send anyway" is ticked.

![The review page with a flagged claim, test ticket](images/review.png)

### `/stats` dashboard

Part O PR 3, behind the review password (`app/stats.py`, `app/templates/stats.html`). The last 30 days, one section per prompt version (the triage prompt for form and email, the answer prompt for the chat):
- volume by channel and language (an item is a form or email ticket, or a chat turn);
- answered vs escalated, with reason labels (`app/reasons.py`);
- reviewer overrides: edited, rejected, sent anyway past a failed claim check;
- p50 and p95 latency per channel (`percentile_cont`);
- estimated cost per conversation (a ticket or a chat), from stored tokens at list prices;
- the chat's shadow claim-check flag and failure rates, and the latest 50 flagged sentences of our replies, with code's reason and the article named.

No customer text is shown.

**Real traffic by default; `/stats?all=1` shows everything.** Test traffic is:
- anything created before `STATS_REAL_SINCE` (default 21 Dec 2026, so the launch tests and the 20 Dec drills are out);
- tickets from the operator's own addresses (`ALERT_TO`, plus `STATS_TEST_EMAILS`: settings, never in the repository), and the turns of a chat whose ticket is one of them;
- any message starting with `[test]` or `Alert drill`. **Start a test message with `[test]`.**

**Reviews count against the same items:** tickets created in the 30 days, by the version their items carry (a form or email ticket's own; a chat ticket's latest turn's), with test traffic left out in the same way. Fixed 21 Dec 2026: reviews had been counted by review date and by the ticket's own version. Chat tickets carry the answer prompt's version, while their items are turns, so versions such as `4d179de3` and `9682bd9f` showed 0 items but 38 reviews.

**"No version"** groups chat turns stored before 20 Dec 2026, 20:11 UTC (migration 008 added the column) and capped turns (no model call, so no prompt).

![The stats page, test tickets](images/stats.png)

### FastAPI `/docs`

Interactive API documentation: every route, its request and response models, and "Try it out". Open it at http://127.0.0.1:8000/docs after `uvicorn app.main:app --reload`.

## Repo layout

```
README.md
workflows/support-triage.json
workflows/kb-loader.json
eval/
  dashboard.py
  run_eval.py
  run_retrieval_eval.py
  run_answer_eval.py                      # Part I: answer quality (answer, judge, report)
  prompts/judge.txt                       # Part I: the judge's prompt
  data/
    answers.csv                           # Part I: 30 chat questions, en/lt/es
    classify_prompt.txt
    retrieval_cases.csv
    retrieval_cases_{en,lt,es}.csv
    tickets.csv
  results/
    retrieval_results.csv
    retrieval_results_<model>_<lang>.csv
    retrieval_results_service_<lang>.csv   # Part G: pgvector through the service
    results_v1.csv
    results_v1.md
    results_v2.csv
    results_v2.md
    results_v3.csv
    results_v3.md
    results_v4_service.csv / .md          # Part G: local service
    results_v4_cloud.csv / .md            # Part G: cloud service, run 1
    results_v4_cloud_run2.csv             # Part G: cloud service, run 2
    answers_v1.csv / .md                  # Part I: answers, code checks, judge verdicts, report
    answers_v1_labels.csv                 # Part I: human labels and adjudication
  tests/
    test_console.py
    test_report.py
    test_retrieval_eval.py
    test_answer_eval.py
    test_gate.py                          # Part K: the gate's checks; the baseline matches its sources
  gate.py                                 # Part K: one run against baselines.json
  baselines.json                          # Part K: the gate's baseline and tolerances, with reasons
.github/workflows/                        # Part K: ci, eval-gate (+ eval-run), eval, claude-review
kb/taskwire/                              # Part I: Taskwire's KB, from docs/taskwire-site-copy.md
service/Dockerfile                        # Part J: the API image (built from the repo root)
docker-compose.yml                        # Part J: api + db, ollama under the local profile
mcp_server/                               # Part Q: the MCP server (own pyproject.toml), tests
agent/                                    # Part Q: the agent, its scenarios, evaluate.py, results/ (own pyproject.toml)
.dockerignore                             # Part J: allowlist, service/ and kb/ only
```
