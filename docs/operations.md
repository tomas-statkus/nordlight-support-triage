# Operations
[← README](../README.md)

- **Rollback floor:** `35c3f63`. [Rolling back](#azure-part-l) says why and how.
- **Incidents:** [16 Dec 2026, the api couldn't restart](#azure-part-l) (about 13 minutes down) and [19 Dec 2026, the Anthropic credit ran out](#incident-19-dec-2026-the-anthropic-credit-ran-out).
- **Alerts, backups, budget:** [Alerts](#alerts-part-o-pr-3); backups and both budgets are under [Azure](#azure-part-l).

## Azure (Part L)

The service runs in Azure Container Apps with nothing on the laptop. The infrastructure is Bicep in `infra/`, deployed by hand with `infra/deploy.sh` (what-if first). Merges to `main` deploy the api image through `deploy.yml`.

**What runs where.** Everything is in one resource group, `rg-nordlight-prod`, in **North Europe** (Ireland, EU).
- **Why not Sweden Central, the first choice:** on 8 Dec 2026 Postgres B1MS failed there with `RegionalAllocationFailed` ("We do not have sufficient capacity for the requested compute size in this region"). It failed with Azure picking the zone, and again in zones 1, 2 and 3. `list-skus` still listed B1MS as offered, because it doesn't show free capacity.
- **The whole deployment moved, not just the database:** splitting regions would put the database away from the apps, adding latency and cross-region traffic.
- **One region enforced in code:** `main.bicepparam` sets `location`, and `deploy.sh` refuses a resource group anywhere else.
- **The zone retries stay possible:** `deploy.sh` takes an optional Postgres zone as its third argument, for the next capacity shortage.
- **Postgres is in zone 1 of North Europe.** Azure picked it on the first attempt, and every later `deploy.sh` run passes `1` explicitly, since a server's zone can't be changed after creation.
- **Lesson: don't recreate a just-deleted resource group under the same name.** After `az group delete` returned, the deletion of its child resources was still finishing in the background. The new group's private DNS VNet link had the same resource ID as the old one. About 10 minutes after the delete returned, Azure DNS's own service deleted the new link, and the activity log shows it doing so. Without the link, nothing on the VNet can resolve the Postgres hostname. Re-running `deploy.sh` recreated it.
  - **Recovery:** wait about 15 minutes, or use a new group name.
  - **After any recreate:** check that the zone still has 1 link (`az network private-dns zone show … --query numberOfVirtualNetworkLinks`).

| Resource | Settings | Cost per month |
|---|---|---|
| PostgreSQL Flexible Server | Burstable B1MS, PG 16, 32 GB storage with auto-grow off, no HA, backups for 7 days without geo-redundancy. `VECTOR` is allow-listed in `azure.extensions`, TLS 1.2+ is required, and access is private only | **€0 for 12 months.** The free tier covers 750 h of B1MS and 32 GB each of storage and backup, and it counts *provisioned* storage, hence exactly 32 GB. From month 13 it's about €15 |
| Container Apps environment | workload profiles, Consumption only, on the VNet | €0 (no charge for the environment) |
| `api` | `ghcr.io/tomas-statkus/nordlight-api:<sha>`, 0.25 vCPU / 0.5 GiB, 0–1 replicas, external HTTPS ingress | **€0** within the monthly free grant (180,000 vCPU-s, 360,000 GiB-s, 2M requests). At zero replicas nothing is billed |
| `embed` | `ghcr.io/tomas-statkus/nordlight-embed:<sha>`: Ollama on CPU with only bge-m3 baked in. 1 vCPU / 2 GiB, 0–1 replicas, **internal** ingress | €0 within the same grant. A wake (~5 min including the 120 s cooldown) uses ~300 vCPU-s and ~600 GiB-s, so about 500 wakes a month are free once `api` has had its share |
| Job `load-kb` | the api image, run by hand | seconds of the grant |
| Log Analytics | 30-day retention, capped at 0.1 GB a day | €0: the first 5 GB a month are free, and the cap keeps it under ~3 GB |
| VNet and its two delegated subnets | | €0 |
| Private DNS zone for Postgres | | **~€0.46**, the only paid item |
| Deploy identity, federated credential, custom role | | €0 |
| GHCR, both images public | | €0 |

**The subscription is a Free Trial** (`quotaId` `FreeTrial_2014-09-01`, checked 19 Dec 2026). Azure disables a Free Trial subscription when the trial ends unless it is upgraded to pay-as-you-go, and a disabled subscription stops every resource here. The 12-month free services, Postgres B1MS among them, continue after the upgrade. Measured on 19 Dec 2026: €1.14–1.31 so far in December (VNet €1.15, DNS €0.15, everything else €0), Azure's forecast for the month €2.75.

**Azure budgets: two.** Azure emails at each threshold and never stops anything; both cover Azure only.
- **"Taskwire", €10 a month, at billing-account scope**, alerts at 50%, 80% and 100%, starting 1 Dec 2026. Created by hand in the portal, not in Bicep. The billing profile's currency is EUR, so this is €10, not $10. It covers every subscription on the billing account. (A check on 19 Dec looked only at the subscription and resource-group scopes and wrongly found no budget.)
- **`budget-monthly`, €4 a month, on `rg-nordlight-prod`** (`infra/modules/budget.bicep`, Part O PR 3), alerts at 80% and 100%: December's forecast plus about 30%. Kept: it is tighter, scoped to this deployment, and lives in code, so a redeploy recreates it. The €10 one is the ceiling for the whole account. Anthropic spend has the org limit ($10 a month, prod and dev together) and the api's own estimate ([Alerts](#alerts-part-o-pr-3)).

**Backups** (read from the server, 19 Dec 2026): `psql-nordlight-dpvcdi2czt2la`, Standard_B1ms, PG 16, automatic backups kept **7 days**, **geo-redundant backup disabled** (a region-wide loss loses the data), earliest restore point 2026-12-12T17:47Z. **No restore has been tested.** A restore creates a new server (`az postgres flexible-server restore --source-server … --restore-time …`), which would then need the VNet, DNS link and api secrets pointed at it.

**Decisions**
- **Postgres is private.** It has no public endpoint; only the Container Apps subnet reaches it. The alternative, public access with "allow Azure services", admits every Azure tenant's IP addresses, and Consumption apps have no stable outbound IP that a narrower rule could name, short of a ~€30/month NAT gateway. Private access costs €0.46/month, and there's no `psql` from the laptop, so `load_kb` runs as a Container Apps job. The choice is fixed when the server is created.
- **The api connects as a least-privilege role; only its init container gets the admin.** `nordlight_app` has DML on the app's tables, read-only `schema_migrations`, and no CREATE, ALTER or DROP (`service/app/db/roles.py`; `tests/test_roles.py` checks each). The api revision's init container `migrate` runs `python -m app.db.migrate --app-role` with the admin's URL (secret `migration-database-url`): it applies pending migrations, then creates or updates the role with `app-db-password`. The api container and the `load-kb` job only get `database-url`, the app role's URL. Starting as the app role works when nothing is pending, because the runner checks for `schema_migrations` before `CREATE TABLE IF NOT EXISTS`; Postgres refuses that statement to a role without CREATE even when the table exists. If a migration is pending, the api refuses to start. `deploy.yml` sets the same image on both containers, so migrations always match the code. If the init container fails, the new revision never serves and the previous one keeps serving. `deploy.yml`'s wait then stops at once on the revision's `runningState` Failed, after three polls of Degraded, or when an init container has restarted twice, and prints the state. The last check is needed because a looping init container leaves the revision `Activating` and `Healthy`, as seen live on 16 Dec 2026. This failure path is **tested with fixtures only** (`infra/tests/test_deploy_lib.sh`; the replica fixtures copy the live API's shape), not with a live failing revision.
- **Incident, 16 Dec 2026, about 13 minutes down (21:44 to 21:57 UTC):** after `deploy.sh` added the init container, the api could not start again from zero replicas. The first start created `nordlight_app`, and every later start ran an `ALTER ROLE` naming `NOSUPERUSER`, which Postgres 16 refuses to Azure's non-superuser admin. The db tests had run as a superuser. Fixed in #28, which sets attributes only at creation, with a test that runs as a non-superuser database owner, as on Azure. Lesson: the first start of a revision is not its only start, and a deploy check passes on it. A second start (scale to zero, or `az containerapp revision restart`) is part of the check after a change to the init container. To check the role after a deploy, look for `0 applied` and `app role nordlight_app ensured` in the init container's log (`az containerapp logs show -n api -g rg-nordlight-prod --container migrate --type console`).
- **The database passwords exist only in Azure.** Bicep generates both, the admin's and the app role's (`newGuid`), never outputs them, and writes them to the server and to the secrets in one deployment, so they can't drift apart. The init container sets the app role's password on every new revision. Every `deploy.sh` run rotates it. A changed `DEPLOY_ROTATION_ID` makes the api start a revision that reads the new secret. The connection uses `sslmode=verify-full`, so the server's certificate and hostname are checked, not just encrypted to. The CA bundle is named explicitly: `sslrootcert=/etc/ssl/certs/ca-certificates.crt`, Debian's bundle in the image.
  - **Why not `sslrootcert=system`:** psycopg's binary wheel bundles its own OpenSSL, whose default store is `/usr/lib/psycopg-openssl`. That directory doesn't exist in the image, so libpq trusted nothing, and the first cloud start failed with "certificate verify failed".
  - **The CI check:** CI reads the path from `infra/main.bicep` and loads that file inside the built image, then requires DigiCert Global Root G2, the root Azure Postgres's certificates chain to.
- **The deploy identity is least-privilege for deploying, not a secret boundary.**
  - **How it logs in:** GitHub's OIDC token for the `production` environment becomes the `id-nordlight-deploy` managed identity, so no password is stored.
  - **What its role allows:** the custom role "Nordlight api deployer" can read and update the api app, read its revisions and join the environment.
  - **What it can't do:** delete anything, or touch `embed`, the job, the database or any other resource. It has no `listSecrets`, so it can't read secret values through the API. Each deploy checks that `listSecrets` is refused with an authorization error, and any other error fails the deploy.
  - **What it can still reach:** setting the api's image means deploying code that can read the secret-backed environment values (the Anthropic key, the database URL, the review password) at run time.
  - **The real boundary:** who can push to `main` (pull requests only, CI and the gate required), plus the `production` environment's rule that only `main` may deploy. The federated credential trusts that environment, so the rule also stops a manual run from another branch getting a token.
  - **How the image changes:** a JSON merge PATCH of the template, which carries secret names, never values.
- **The embed image has no GPU libraries.** The stock `ollama/ollama` image is ~4.9 GB, ~4.4 GB of it CUDA, MLX and Vulkan. `embed/Dockerfile` keeps the binary, the top-level CPU libraries and the bge-m3 blob on the same Ubuntu 24.04 base, and fails the build if bge-m3's digest isn't the one `eval/baselines.json` pins. `embed-check.yml` runs it on an amd64 runner at the Container Apps limits and gates on `retrieval_parity`. It also checks every chunk's vector against stock Ollama, image size and peak memory.
- **The public URL shows little.** `/health` returns three fields. `/docs`, `/redoc` and `/openapi.json` are off (`EXPOSE_DOCS=false`), and uvicorn sends no `server` header. Every ticket route needs the review password, and auth runs before any embedding or model call, so an anonymous request never wakes `embed` or spends tokens.

**Measured** (first deploy, filled in when measured; no estimates here)

| | |
|---|---|
| embed image size (CI runner) | 1110 MB compressed, the size that is pulled (Azure's pull log agrees: 1,109,393,408 bytes); ~1.33 GB unpacked. The stock `ollama/ollama` is ~4.9 GB. embed-check run 48097989509 |
| embed peak memory at 2 GiB / 1 vCPU (CI runner) | 1260 MiB of 2048, no OOM, after embedding every KB chunk and the 54 retrieval cases. Model load plus the first embedding took 1.6 s. Run 48097989509 |
| embed, one ~40k-character input (CI runner, 2 GiB / 1 vCPU) | The service's request: **2048 tokens embedded** (Ollama truncates silently), 24.3 s, peak 1339 MiB. With `num_ctx` and `num_batch` at 8192: 8192 tokens, **232.9 s**, peak **1675 MiB**, no OOM. It fits in memory, but a full 8k embedding is about twice the 120 s embed timeout. Run 48100237638 |
| fully cold ticket: both apps at zero | **79.4 s** and **81.8 s**, HTTP 201 (10 Dec 2026, two samples). The first was `embed`'s **first-ever start**, so its image wasn't on any node; `api`'s wasn't cached either (it pulled in 10.7 s). Image pulls are 47 s of the 79: `api` 28 s from scheduled to ready (pull 10.7 s), about 4 s of pipeline work before the first embedding, `embed` 41 s from scheduled to Ollama listening (**pull 36.5 s**), 3 s for the model load and first embedding, then about 3 s to the response. The knowledge base was still empty. The second ran 40 min later, after `load-kb`, with both apps back at zero: both images were pulled again (`api` 11.5 s, `embed` 33.6 s), so a cold ticket should be expected to include the full pulls. From ContainerAppSystemLogs and console logs; system-log timestamps are batched, so each step is ±1–2 s |
| warm ticket: both apps awake | **3.2 s**, HTTP 201 (10 Dec 2026, one sample), sent 22 s after the previous ticket, so both apps were already up. The embedding took 0.2 s; the Haiku classify and draft calls take nearly all the rest. Image `2c248cf`, with the KB loaded. The ticket before it was half-cold, **47.6 s**: `api` was already awake, but `embed` scaled from zero and pulled its image again (35.3 s). From the api and embed console logs |
| cold `GET /health`, api and embed at zero: the init container's cost | **Before** (no init container): **31.96 s**, HTTP 200 (16 Dec 2026, 20:14:42 UTC, image `6a45de2`, one sample). **After** (init container `migrate` runs first, exit 0 in this start's log): **30.37 s**, HTTP 200 (16 Dec 2026, 22:02:29 UTC, image `3cf05f6`, one sample). No measurable cost: the 1.6 s difference is within one-sample noise, since migrating with 0 pending and ensuring the role are a few queries, and the image is pulled once for both containers. `/health` doesn't call embed, so this is the api's own cold start |

**Deploying**
1. Infrastructure: `infra/deploy.sh <api-sha> <embed-sha>`. It prompts for the Anthropic key, `REVIEW_PASSWORD`, `RESEND_API_KEY`, `INBOUND_HMAC_SECRET` and (Part O PR 3) the alert email without echoing them, then shows what-if. Enter the same values on every run: each run writes all five. The alert email becomes the api's `ALERT_TO` secret and the Azure budget's contact; it's a `@secure()` parameter, so it isn't kept in the deployment history.
2. The api: merge to `main`. Once only: in GitHub, create the environment `production` with **deployment branches: `main` only** (see the deploy identity above), add its secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`, and set the repository variable `AZURE_DEPLOY_ENABLED=true`. After CI passes, `deploy.yml` builds, pushes and deploys `:<sha>`, then waits for `/health` to be all ok. Last, it runs the deployed image on the runner for `python -m scripts.classify_smoke`: one fictional ticket per brand through Haiku (under $0.001 a deploy), because `/health` never calls the model. It uses the repository's `ANTHROPIC_API_KEY`, on the same org balance as production's key, which this job can't read. A failure fails the run, so GitHub alerts, but the new revision stays live: the step is no rollback trigger, so a rollback still deploys while the API is down.
   - **The OIDC subject must match GitHub's exactly.** This repo presents GitHub's immutable subject, with owner and repo IDs: `repo:tomas-statkus@122392826/nordlight-support-triage@1470609076:environment:production`. The first pipeline deploy failed at `azure/login` with AADSTS700213 because the credential expected the name-only form. `githubOidcSubjectPrefix` in `main.bicepparam` holds the prefix. `deploy.sh` compares it with `gh api repos/tomas-statkus/nordlight-support-triage/actions/oidc/customization/sub --jq .sub_claim_prefix` and refuses a mismatch. The credential stays one exact subject, never a wildcard. The IDs also mean a renamed, or deleted and re-created, repo with the same name gets no token.
3. The embed image: `embed-image.yml` pushes it when `embed/` changes on `main`. Roll it out with `deploy.sh`.
4. The KB: **after every api deploy that changes `kb/`**, run the `load-kb` job for that collection **with the live api image**. Part O's first PR is one: it adds the "no service in Spanish" line to `kb/taskwire/10-countries-and-languages.md`, so run it with `--collection=taskwire`; until then the live chat answers without that line and es02 escalates. The job keeps the image of the last `deploy.sh` run, which can be older than the KB in the live api image. Pass the image, the command and its environment on every start; no Bicep change is needed (Part M2):
   ```
   TAG=$(az containerapp show -n api -g rg-nordlight-prod --query "properties.template.containers[0].image" -o tsv)
   EMBED=https://$(az containerapp show -n embed -g rg-nordlight-prod --query properties.configuration.ingress.fqdn -o tsv)
   az containerapp job start -n load-kb -g rg-nordlight-prod --image "$TAG" --container-name load-kb --command python scripts/load_kb.py --args=--collection=taskwire --env-vars DATABASE_URL=secretref:database-url OLLAMA_URL="$EMBED" OLLAMA_EMBED_MODEL=bge-m3 PYTHONPATH=/srv/service
   ```
   `--args=--collection=nordlight` for Nordlight. Why it looks like this: az reads any value starting with `-` as one of its own options (`unrecognized arguments: -m …`), so the command runs the script by path, with `PYTHONPATH` set so it can import `app`, and the one argument is glued on with `=`. The environment is passed again because a start with overrides may replace the container's own. If it doesn't arrive, the job prints `Not set: …` and writes nothing. Check the run: `az containerapp job execution list -n load-kb -g rg-nordlight-prod -o table`, then the execution's console log line `taskwire: N added, N re-embedded, N unchanged, N deleted`.

**Rolling back.** Not to an image from before the database-role PR (see Known gaps). Not to an image older than the newest applied migration either: its init container refuses to start ("008_reasons_alerts_stats.sql was applied but its file is gone", `app/db/migrate.py`). **Rollback floor: `35c3f63`** (PR 3, #43; deploy run 50673995188, 20 Dec 2026, revision `api--0000035`). Its init container applied `008` ("1 applied: 008_reasons_alerts_stats.sql", 20:11:12 UTC), so `8372e07` and older can't be rolled back to: fix forward instead. (The floor before it was `8372e07`, migration `007`.) Move this floor with every deploy that applies a migration. Each deploy's job summary, and its log, names the image it replaced. Run Actions → Deploy → Run workflow with `image_tag` set to that SHA (or `gh workflow run deploy.yml -f image_tag=<sha>`).

**Rollback tested again before PR 3** (19 Dec 2026), from the live README image `d7b767b` (#42) back to the floor `8372e07` and forward, with `gh workflow run deploy.yml -f image_tag=<full sha>`:

| Direction | Run | Run time (UTC) | Revision | Checks |
|---|---|---|---|---|
| `d7b767b` → `8372e07` (rollback) | 50493448607 | 13:31:43 → 13:33:59, **2 m 16 s** | `api--0000033` | `/health` all ok; smoke: nordlight ok (delivery, 1174 in / 90 out tokens), taskwire ok (other, 1174 / 78) |
| `8372e07` → `d7b767b` (forward) | 50493736837 | 13:34:43 → 13:36:06, **1 m 23 s** | `api--0000034` | `/health` all ok; smoke: nordlight ok (1174 / 91), taskwire ok (1174 / 81) |

The init container logged "0 applied" on both (and on `api--0000032` before them): both images include `007`. The deploy step's new output, "operation InProgress/Succeeded", confirms Container Apps returns the `Azure-AsyncOperation` header the fail-fast check (#41) follows.

**Rollback tested** (10 Dec 2026, both directions, through `deploy.yml` dispatch). A = `1151cc1` (#16), B = `f8f5bcc` (#19, deployed by the pipeline on merge).

| Direction | Run | Dispatch → run done | Image change → new revision at 100% traffic | Result |
|---|---|---|---|---|
| B → A (rollback) | 48651355566 | 21:26:28 → 21:27:39 UTC, **71 s** | 21:26:45 → 21:27:36, **51 s** | `api--0000004` runs A at 100%, `/health` all ok |
| A → B (roll forward) | 48651667982 | 21:28:10 → 21:29:27 UTC, **77 s** | 21:28:25 → 21:29:19, **54 s** | `api--0000005` runs B at 100%, `/health` all ok |

Both runs also confirmed that the deploy identity gets an authorization error on `listSecrets`. After each run I checked from outside the pipeline: `az containerapp show` reported the expected image as latest-ready, and `/health` returned exactly the three ok fields. A rollback is a new revision with the old image, not a revision switch (single-revision mode). The old image has to still be in GHCR. Nothing in this repo deletes `:<sha>` tags; a future cleanup policy must keep the tags still in use.

**Rule: always pass `infra/deploy.sh` the live api tag.** It always sets the api image to the tag it's given. After `deploy.yml` has deployed a newer image, re-running `deploy.sh` with an older SHA would quietly roll production back. Read the live tag first:
```
az containerapp show -n api -g rg-nordlight-prod --query "properties.template.containers[0].image" -o tsv
```
`deploy.sh` enforces this. Before any prompt it compares the tag you pass with the live image and refuses a different one, unless you add `--rollback` to change it on purpose. With no api app yet (first deploy), there's nothing to compare. The comparison is `api_tag_guard` in `infra/deploy_lib.sh`, tested by `infra/tests/test_deploy_lib.sh` in CI.

**Known gaps**
- **Fixed in the database-role PR, live once `deploy.sh` has run with it:** the app connected to Postgres as the admin. It now connects as `nordlight_app`, and only the init container gets the admin (see above).
- **No image rollback to before the database-role PR once `deploy.sh` has run.** Older images have no `--app-role`, so their init container fails. `deploy.yml` then stops at once, and the previous revision keeps serving. A pre-PR image would also fail to start as the app role, because it runs `CREATE TABLE IF NOT EXISTS` unconditionally. Fix forward instead.
- Basic auth has no rate limit. `REVIEW_PASSWORD` is 24+ random characters (`deploy.sh` refuses shorter), and Part O adds a limit.
- The `load-kb` job keeps the image tag of the last infra deploy, not the last api deploy. Since Part M2 every start passes `--image` with the live api tag (Deploying, step 4), so the job always runs the KB and code that are live.

## Alerts (Part O PR 3)

`app/alerts.py` emails the operator through Resend, from alerts@taskwirehq.com to `ALERT_TO` (a Container Apps secret set by `deploy.sh`, never in the repository). When Resend refuses or can't be reached, the alert goes to the Taskwire Formspree form instead, with Resend's status. A failed customer send goes to Formspree directly, since Resend may be the problem. Alerts carry ids, counts, statuses and error types, **never a customer's text, address or name** (a test sends a canary message through and looks for it). Each kind is sent at most once an hour (the cap and daily checks once per UTC day), tracked in `alerts_sent` so restarts don't repeat it; the next alert says how many were held back. Formspree's plan has a monthly submission limit (not checked for this PR), shared with the site's contact form and the chat notices; the throttle keeps alerts to a few.

| Alert | Fires when | Where it's raised |
|---|---|---|
| `app_error` | an unhandled exception (type, method, route) | the app's exception handler |
| `anthropic_error` | Anthropic refuses a call (4xx) or fails after the retry (429/5xx): status, model, Anthropic's error type and message | `AnthropicBackend._send` |
| `email_send_failed` | a reviewer-approved email failed or may not have gone (`unknown`): ticket, send id, status, `HTTP 422`-style error | `app/outbound.py` |
| `chat_daily_cap` | the first chat turn of the UTC day past `CHAT_DAILY_CAP_EUR` | `app/channels/chat.py` |
| `claim_check_failsafe` | any claim check in the last 24 hours that couldn't be done (timeout, api_error, unparsable, blocked, incomplete …), by count | daily check |
| `spend_over_70_percent` | this month's production spend estimate passes 70% of `MONTHLY_LIMIT_USD` ($10) | daily check |
| Azure budgets | Azure cost reaches 80% and 100% of €4 (resource group), and 50%, 80% and 100% of €10 (billing account) | Azure Cost Management |
| app down | `retention.yml`'s daily 03:17 UTC `/health` call fails five times: GitHub emails the user who last changed the workflow's schedule about the failed run | GitHub Actions |

**Drilled in production** (20 Dec 2026, after `deploy.sh` set `ALERT_TO` and the €4 budget):
- **`chat_daily_cap`, through Resend: drilled.** `CHAT_DAILY_CAP_EUR=0` on `api--0000039` (21:46), one fictional chat question at 21:47:05 was capped (ticket `a3faa5d0`), and the log shows "alert chat_daily_cap sent" in the same second, with no Formspree fallback. The cap was restored on `api--0000040` at 21:47:58 (about 1.5 minutes at 0).
- **`email_send_failed` and the Formspree fallback: covered by tests, not drilled in production.** `tests/test_email.py` checks that a refused (422) or unclear send raises one alert with ids and the status line only, and `tests/test_alerts.py` that it goes straight to Formspree, and that any alert falls back to Formspree when Resend refuses or can't be reached. A production drill would need an email ticket that isn't from the Worker and a send Resend reliably refuses; a send to an `example.test` address would most likely be accepted and bounce, hurting the sender's reputation without raising the alert.
- **Not drilled either:** `app_error`, `anthropic_error`, the daily check's two alerts, and the Azure budget's emails (covered by tests or by Azure).

**The daily check** runs with the retention purge: at start-up and from `/health`, at most hourly per replica, so `retention.yml`'s daily wake runs it on a scaled-to-zero api.

**The spend estimate covers production calls only.** It prices the tokens stored with tickets and chat turns at `app/cost.py`'s list prices. Evaluation, gate, CI smoke and claim-check script runs aren't in it, and chat turns are purged after 30 days, so it reads low. **The manual Console check before every paid run stays.**

## Incident, 19 Dec 2026: the Anthropic credit ran out

- **19 Dec 2026: the Anthropic credit balance ran out, and production's model calls failed for hours unnoticed.** Every call got HTTP 400, "Your credit balance is too low to access the Anthropic API". It failed safe: emails were escalated without a draft (ticket `a3312924`, the resent SEO test) and the chat gave its holding reply. Nothing showed it: `/health` doesn't call the model, the api logged a bare "HTTP 400 (BadRequestError)", and #38's deploy, the first call after it, went green. It was first mistaken for #38's brand-aware classify prompt; two local calls showed the same 400 for Nordlight's unchanged v3. Fixed: the log now carries Anthropic's error type and message (4xx only; they describe the request, never the ticket); the gate and every deploy make one fictional classify call per brand and fail on any error; a test checks each brand's rendered classify prompt. Still open: between deploys nothing alerts on failing calls. That is Part O PR 3's alert on failed-closed counts.

## Running the chat (Part M2)

**What is stored, and for how long** (the site's privacy notice says the same)
- `chat_turns`: every message, **redacted** (emails, card and bank account numbers, Lithuanian phone numbers and personal codes), the reply shown, token counts. **Deleted within 30 days.**
- An escalated conversation's ticket: the raw message, the conversation, the email if left. An inquiry, so **deleted within 12 months**.
- The visitor's IP address is used in memory for rate limiting and never stored by the app.
- **How deletion happens:** `app/retention.py` runs at start-up and from `/health` at most hourly (the readiness probe calls it every 10 s while a replica runs); `.github/workflows/retention.yml` wakes a scaled-to-zero api daily. Cut-offs are a day short of each promise.
- **On request:** wake the api (`curl …/health`), then `az containerapp exec -n api -g rg-nordlight-prod --command "python -m scripts.erase_chat --email <address> --dry-run"`, then without `--dry-run`. Until `/privacy/erase` (deferred from Part O PR 3; Known issues).

**Testing a site preview against production** (you run these; each makes a new api revision):
```
az containerapp update -n api -g rg-nordlight-prod --set-env-vars CHAT_PREVIEW_ORIGIN=https://<preview>.pages.dev
# … test the preview …
az containerapp update -n api -g rg-nordlight-prod --remove-env-vars CHAT_PREVIEW_ORIGIN
```
The same way, `CHAT_DAILY_CAP_EUR=0` shows the capped path without spending €2. Remove it after. `deploy.yml`'s image patch keeps env values, so a forgotten one stays until removed.

## Running the email channel (Part N)

**Retention:** email tickets, with their thread and sent replies, are deleted within 12 months, like chat tickets, and `scripts/erase_chat.py` covers them. Two copies are outside the database:
- **Gmail:** deleted by hand. Label the forwarded mail and clear it at least once a year.
- **Resend:** the processor for replies, with processing in the US whichever sending region is chosen ([regions](https://resend.com/docs/dashboard/domains/regions)). Sources read on 17 Dec 2026:
  - It keeps sent email for 30 days on our plan, and backups for 7 ([GDPR page](https://resend.com/security/gdpr), [quotas](https://resend.com/docs/knowledge-base/account-quotas-and-limits)). The [DPA](https://resend.com/legal/dpa) itself gives no 30 days: only as long as the account is active, then deletion within 90 days. Check the first two again before changing the privacy pages.
  - Transfers are covered by the EU-US Data Privacy Framework and the EU SCCs (DPA).
  - **An erasure request needs a step there too:** a sent email can't be deleted from the dashboard. Write to Resend from the account's address, say it's an erasure request, and give the email IDs, which are the `provider_id` values in `email_sends`. Read them before running `erase_chat.py`, which deletes them.

**Setting it up** (you run these; the order matters)
1. **Resend:** taskwirehq.com is Verified. Create an API key with *sending access*, limited to that domain.
2. **The privacy pages** are live (taskwire-site).
3. **Merge**, so migration 005 and the new api are live.
4. **The secrets in Azure:** make the shared secret with `openssl rand -hex 32` and keep it in the password manager. Then run `infra/deploy.sh <live api tag> <embed tag> 1` from an updated `main`; it asks for both.
5. **The Worker:**
   ```
   cd infra/email-worker
   npx wrangler@4.173.1 deploy
   npx wrangler@4.173.1 secret put INBOUND_HMAC_SECRET   # the same value
   npx wrangler@4.173.1 secret put FORWARD_TO            # a verified Email Routing destination
   ```
6. **Switch it on:** Cloudflare -> Email Routing -> Routing rules: `support` -> Send to a Worker -> `taskwire-support-email`.

**Switching it off:** point the `support` rule at Gmail. Mail keeps arriving and the api gets nothing.

**Measured** (filled in when measured; no estimates here)

| | |
|---|---|
| cold email: api starts waking -> ticket saved, both apps at zero | **79 s**, HTTP 200 on the Worker's first attempt (17 Dec 2026, 21:20:38 to 21:21:57 UTC, image `ccf9ce7`, one sample). `api` ready after about 18 s (pull 9.3 s); `embed` 39 s from scheduled to Ollama listening (pull 34.6 s). Not included: the time from pressing Send to the api starting to wake (Gmail, Cloudflare, the Worker). From ContainerAppSystemLogs and console logs; system-log timestamps are batched, so ±1–2 s |
| warm email | not measured yet |
| unsigned `POST /inbound/email` | **401** (17 Dec 2026, after `deploy.sh` added the secrets, revision `api--0000023`) |
| api env after `deploy.sh` | `RESEND_API_KEY` and `INBOUND_HMAC_SECRET` are secret references, not values; the init container logged `0 applied` once migration 005 was in |
| SPF, DKIM and DMARC of a reply in Gmail | all **PASS**; in the inbox, in the same thread (17 Dec 2026) |
| the customer's answer to that reply | joined the same ticket, no second one (17 Dec 2026) |
| an email about "automation" from a customer named Tomas | first try, before #33: **no draft** ("PII guard blocked the cloud call: name", see Known issues). After #33, the cold run above: `status=pending_review`, no escalation reason, so the draft was made (17 Dec 2026). The draft (ticket `e33cf658`) was read in `/review` and rejected, not sent |
| api log for an email | ids, route, status and reason only: no address, subject or text (checked in the live test's log lines, 17 Dec 2026) |
| forwarded copy, for an email from an address other than the `FORWARD_TO` one | arrived in Gmail (checked by hand) |

## Deploying the claim check (Part O, PR 1)

**Deploying this PR:** after the api deploy, run step 4 of Deploying (`load-kb --collection=taskwire`): the Taskwire KB has a new line.
