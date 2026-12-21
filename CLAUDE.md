# Nordlight support assistant

Work is planned in "Nordlight to production: build guide", Parts A–R.
Each task is one Part. Its "Done when" line is the acceptance test: don't call a Part done until that check passes.

# Commands
- Venv (repo root): `source .venv/bin/activate`
- Install (repo root): `pip install --group service/pyproject.toml:dev`. `service/pyproject.toml` is the service's only dependency list; there is no requirements.txt.
- Side tools (Part Q): `mcp_server/` and `agent/` have their own `pyproject.toml`, kept out of `service/pyproject.toml` (a gate path), in a second venv: `python3.12 -m venv .venv-tools && .venv-tools/bin/pip install --upgrade pip && .venv-tools/bin/pip install --group service/pyproject.toml:runtime --group mcp_server/pyproject.toml:dev --group agent/pyproject.toml:dev`. Tests: `cd mcp_server && ../.venv-tools/bin/pytest -q`, same in `agent/`; ruff: `.venv-tools/bin/ruff check mcp_server agent`. CI job `tools`
- MCP server (Part Q): `python mcp_server/server.py` (stdio; needs `NORDLIGHT_AGENT_TOKEN` = the API's `AGENT_API_TOKEN`; create_ticket refuses any non-local API). Agent: `python agent/run.py --name … --email … "[test] …"`. Agent scenarios: `cd agent && python evaluate.py --backend ollama --out agent_ollama_vN` (free); `--backend anthropic` costs tokens (Haiku, under $0.01): ask first
- Run the API: `cd service && uvicorn app.main:app --reload`, then open http://127.0.0.1:8000/docs
- Tests (no model needed, must stay under 10 s): `cd service && pytest -q`
- One test file: `pytest service/tests/test_redact.py -q`
- Lint: `ruff check service eval`
- Coverage: `pytest --cov=app` (80%+ for `pipeline/`)
- Old evaluation tests: `pytest eval/tests -q` (includes the v3 prompt-hash check)
- Classifier evaluation (needs Ollama running): `python eval/run_eval.py` (calls Ollama directly; it has no `--target` option)
- Pipeline parity / service evaluation (Parts E, G; needs Ollama + DB; writes 20 tickets to the `nordlight_eval` DB, never the dev one; drafting off unless `--with-drafts`): `cd service && python -m scripts.pipeline_parity [--backend anthropic]` → results_v4_service / results_v4_cloud. `--backend anthropic` costs tokens: ask first
- Database (Part C): `docker compose up -d db` (host port 5433). Migrate: `cd service && python -m app.db.migrate` (the app also migrates at start-up)
- Load the KB (re-runnable): `cd service && python -m scripts.load_kb [--collection nordlight]`
- Retrieval parity with Part A, per language (needs Ollama + bge-m3; uses `nordlight_eval`): `cd service && python -m scripts.retrieval_parity [--lang en|lt|es|all]`
- Classifier parity with results_v3 (Part D; needs Ollama + qwen3.5:4b): `cd service && python -m scripts.classify_parity`
- Vector vs hybrid retrieval (Part H; needs Ollama + bge-m3; uses `nordlight_eval`): `cd service && python -m scripts.retrieval_compare [--lang en|lt|es|all]`. The service's mode is `RETRIEVAL_MODE` in `app/kb`
- Answer-quality evaluation (Part I; needs Ollama + DB; uses `nordlight_eval`, collection `taskwire`): `python eval/run_answer_eval.py answer [--backend anthropic|ollama] [--version v1]`, then label `eval/results/answers_<v>_labels.csv`, then `judge`, then `report`. `shadow --version vN` re-scores a stored run as the chat's claim-check shadow mode (free, no model call) `answer --backend anthropic` (the default) and `judge` (Opus) cost tokens: ask first. `judge` refuses until the labels are filled
- Classify smoke test (one fictional ticket per brand through Haiku; costs tokens, under $0.001: ask first; the gate and every deploy run it): `cd service && python -m scripts.classify_smoke [--brand taskwire]`
- Claim check on fixed cases (Part O; Haiku, costs tokens: ask first; ~$0.03 a run): `cd service && python -m scripts.claim_check --runs 3 --out claims_vN` (`--only C04,C05` for a subset; `CLAIM_CHECK_MODEL=claude-sonnet-5-5` to try Sonnet, 20x the price). Standing rules: `service/prompts/rules_<brand>.txt`, read by the draft prompt and the check
- Evaluation gate (Part K): `python eval/gate.py --self-check --judge` checks the baseline against its sources (free). In CI, eval-gate.yml runs the cloud evaluations on model-side PRs and `gate.py` compares with `eval/baselines.json`; a deliberate change updates the baseline and its source results file in the same PR. `eval.yml` is the same by hand (Actions → Evaluations); it costs tokens (~$0.19), so ask first
- Live model tests (real Ollama/Anthropic calls, cost tokens): `cd service && NORDLIGHT_LIVE=1 pytest -m live -q`. The flag is read from the shell only, never `.env`; without it they're skipped
- Database tests only: `cd service && pytest -m db -q` (need `TEST_DATABASE_URL`; skipped without it, failed instead if `NORDLIGHT_REQUIRE_DB=1`)
- Run everything (Part J): `docker compose up --build` (API on 127.0.0.1:8000). On this Mac, Ollama runs natively, not in Docker: `http://host.docker.internal:11434`. Linux/CI: `DOCKER_OLLAMA_URL=http://ollama:11434 docker compose --profile local up`
- Load the KB inside the container: `docker compose exec api python -m scripts.load_kb [--collection taskwire]`
- Email channel (Part N): Worker tests `node --test infra/email-worker/test.mjs` (name the file: a folder runs nothing useful). Taskwire's email drafts: `cd service && python -m scripts.draft_check --brand taskwire [--backend anthropic]` (anthropic costs tokens: ask first). Set-up and switching off: `docs/operations.md` "Running the email channel"
- Azure (Part L): region **northeurope** (Sweden Central had no B1MS capacity in any zone, 8 Dec 2026; one region for everything, set in `main.bicepparam`); infra `infra/deploy.sh <api-sha> <embed-sha> [pg-zone]` (user runs it: prompts for secrets, what-if first); lint `az bicep build --file infra/main.bicep`; KB `az containerapp job start -n load-kb -g rg-nordlight-prod`; api deploys via `deploy.yml` on merge, rollback = dispatch Deploy with `image_tag`; embed image tested by `embed-check.yml` (amd64 runner, never under emulation locally)

# Rules the code doesn't show
- v1 is history: `workflows/` and `eval/results/results_v1-3.*` are never edited. v2 lives in `service/`.
- The classify prompt is v3, hash 98522427. Changing it needs a new evaluation run and a new results file.
- In cloud mode, redaction and the PII guard run before every Anthropic API call. Code that skips them is wrong. They live inside `AnthropicBackend._send`; never add another path to the API.
- Tests never call a real model or API: `tests/conftest.py` makes real HTTP transports raise. Use `httpx.MockTransport` / `httpx2.MockTransport` fakes, or mark a test `live`.
- No `temperature`/`top_p`/`top_k` on Anthropic calls: API version 2026-10-21 (anthropic 2.x) rejects them.
- Model output that doesn't parse fails closed: sensitive, high urgency, complex, so a person gets it.
- Nothing reaches a customer without review, except grounded FAQ chat answers on taskwirehq.com.
- Never send anything to production (chat, email, any API call that creates data) without asking the user first, even for clean-up or a screenshot.
- Only `app/outbound.py` sends email, and only the reviewer's routes call it. Never call it from an intake route or a job.
- Schema changes are new numbered files in `service/migrations/`. Never edit one that has been applied: `schema_migrations` stores checksums and start-up refuses an edited file.
- Test data is fictional: no real names, emails or order numbers in fixtures.
- Secrets live in `.env` (gitignored) and Container Apps secrets. Never in code, logs or commits.

# Gotchas
- Ollama: temperature goes inside `options`; send `think: false` for qwen3.5:4b.
- `pip install --group` needs pip 25.1+. The Dockerfile (Part J) and CI (Part K) must run `pip install --upgrade pip` before it.
- The service package is `app`; the eval dashboard is `eval/dashboard.py` (renamed from `eval/app.py` so the two never clash).
- `kb/nordlight/` is a copy of the v1 articles in `workflows/kb-loader.json`; a test checks they match until the KB is rewritten (deferred from Part H).
- Changing `chunk_article`'s output means changing `CHUNKING` in `app/kb`: it's part of `content_hash`, so `load_kb` re-embeds. Forget it and the old chunks stay.
- `infra/email-worker/index.js` may export only the handler: the Workers runtime refuses to start if the entry file exports plain values. Logic goes in `handler.js`.
- The signature is in both `infra/email-worker/sign.js` and `app/channels/email.py`: change both, and `vector.json`.
- Azure Postgres: add `VECTOR` to `azure.extensions` before `CREATE EXTENSION vector`.
- Known misses are documented, not hidden: ticket 3's route, and the "Rūtos" guard gap (`xfail`).
