# AI customer support, in production

[![CI](https://github.com/tomas-statkus/nordlight-support-triage/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/tomas-statkus/nordlight-support-triage/actions/workflows/ci.yml)

A support assistant that answers website chat and drafts email replies from a company's own help articles. A person approves every email before it is sent.

**Try it:** ask the chat on [taskwirehq.com](https://taskwirehq.com), or email [support@taskwirehq.com](mailto:support@taskwirehq.com). The first chat answer can take over a minute, because the service sleeps when nobody uses it.

Taskwire is my own business and the live user. Nordlight Home, the other brand in this repo, is a fictional shop used for testing.

```mermaid
flowchart TB
    V["Website chat"] --> API
    API --> C["Claude Haiku<br/>redacted text only"]
    E["Customer email"] --> W["Cloudflare Email Worker<br/>signs each email"] --> API
    P["Reviewer<br/>/review and /stats"] --> API
    GH["GitHub Actions<br/>CI + evaluation gate"] -- "deploys" --> API
    subgraph AZ["Azure"]
        API["api<br/>FastAPI"]
        DB[("Postgres<br/>+ pgvector")]
        EM["embed<br/>bge-m3"]
    end
    API <--> DB
    API <--> EM
    API --> RS["Resend<br/>approved replies only"]
```

![The chat on taskwirehq.com answering a question](docs/images/chat.png)
*The live chat, with a real answer.*

| `/review`: a claim no article supports is flagged | `/stats`: volume, reasons, latency, cost |
|---|---|
| ![Review page with a flagged claim](docs/images/review.png) | ![Stats page](docs/images/stats.png) |

*Both from a local copy with fictional test tickets.*

## Results

**On test sets** (fictional tickets, questions and replies, run through the service's own code):
- **Routing:** 19 of 20 tickets took the right route in both runs, and none of the 6 sensitive ones reached a model lane. An earlier tuning round used these same tickets, so expect a little less on new ones.
- **Finding the right article:** in the top 3 for 18 of 18 questions in each of English, Lithuanian and Spanish.
- **Chat answers:** 30 of 31 test questions were answered or passed to a person as expected.
- **Claim check:** on 69 fixed test cases, it caught 32 of 37 bad replies and wrongly flagged 2 of 32 good ones.
- **Model cost:** about $0.001 per ticket, including the claim check.

**In production** (my own timing runs, not customer traffic):
- **Speed:** 1.2 s median for a chat answer once awake, and about 80 s for the first one after the service has slept.
- **Real usage:** collecting since 21 Dec 2026.

How each number was measured: [docs/evaluation.md](docs/evaluation.md).

## What's automatic, and what a person approves

- **Email:** the assistant drafts and a person approves, edits or rejects. Nothing is sent without that click.
- **Chat:** answers based on the help articles are shown at once, and anything else goes to a person. A second model call checks each answer's claims, but for now it only records its verdict (shadow mode).
- **Operations:** alerts and the evaluation gate run on their own. The gate blocks a merge if a prompt or model change makes the results worse.

## Highlights

- **[Evaluation gate in CI](docs/evaluation.md#ci-ai-review-and-the-evaluation-gate-part-k):** changes to prompts, models or articles are re-evaluated and compared with a recorded baseline.
- **[Claim check](docs/how-it-works.md#the-claim-check-part-o-pr-1):** each claim in a reply needs an exact quote from a help article, and code verifies the quote.
- **[Personal data redaction](docs/how-it-works.md#model-layer-part-d):** it runs before every Claude call, followed by a second check that blocks the call. The [known gaps](docs/known-issues.md) are listed.
- **[Least-privilege database role](docs/operations.md#azure-part-l):** the api can't change its own schema, and the database has no public address.
- **[Deploys without stored passwords](docs/operations.md#azure-part-l):** GitHub signs in to Azure with OIDC, and the rollback has been tested in both directions.
- **[MCP server and agent](docs/how-it-works.md#workflow-vs-agent-an-mcp-server-and-a-small-agent-part-q):** the service as tools for Claude Code, plus the case for keeping the support pipeline a fixed workflow.

## Run it locally

Needs Docker and [Ollama](https://ollama.com), running, with about 5 GB for the two models. First run `cp .env.example .env` and set these four lines in `.env` (letters and digits only in the passwords; the last line stops your copy from sending notices to my contact form):

```
MODEL_BACKEND=ollama
POSTGRES_PASSWORD=choose1
REVIEW_PASSWORD=choose2
FORMSPREE_FORM=off
```

```bash
ollama pull qwen3.5:4b && ollama pull bge-m3
docker compose up --build -d
docker compose exec api python -m scripts.load_kb
curl -u me:choose2 http://127.0.0.1:8000/tickets -H 'Content-Type: application/json' \
  -d '{"customer_name": "Test Person", "customer_email": "test@example.com", "message": "How long do I have to return a lamp?"}'
```

The ticket takes about a minute on a laptop. Its draft is then at http://127.0.0.1:8000/review (any user name, your `REVIEW_PASSWORD`), marked for checking because the claim check needs an `ANTHROPIC_API_KEY`. On Linux, use the [bundled Ollama](docs/how-it-works.md#docker-and-compose-part-j) instead.

## More

- [How it works](docs/how-it-works.md): each part of the service, settings and repo layout
- [Evaluation](docs/evaluation.md): every measurement, including the ones that failed
- [Decisions](docs/decisions.md): twelve choices, why I made them and what they cost
- [Operations](docs/operations.md): deploys, incidents, rollback, alerts, backups, budget
- [Known issues](docs/known-issues.md): what's planned, open and fixed
- [v1](docs/v1.md): the n8n workflow this grew from

Code comments that say "README, Part X" mean the section with that part's name in these pages.

Built by Tomas Statkus · [LinkedIn](https://www.linkedin.com/in/tomas-statkus/) · [GitHub](https://github.com/tomas-statkus)
