# Decisions

[← README](../README.md)

Twelve decisions, three from each of four parts of the work: what was chosen, why, and what it costs. The six decisions made before v2's first line of code are in [how-it-works.md](how-it-works.md#architecture-v2).

## Part L: Azure

**1. The database has no public address.**
- **Why:** the usual shortcut, "allow Azure services", lets in every Azure tenant's addresses, and Container Apps on the Consumption plan has no stable outbound address for a narrower rule.
- **Cost:** about €0.46 a month for private DNS, and no `psql` from a laptop, so the knowledge base is loaded by a job inside Azure. The choice is fixed when the server is created.

**2. The api can't change its own schema.**
- **Why:** it connects as `nordlight_app`, which can read and write the app's tables but not create, alter or drop anything. Only an init container gets the admin login, and it runs the migrations before the api starts.
- **Cost:** a second login to manage, and a 13-minute outage on 16 Dec 2026. The role setup ran an `ALTER ROLE` that Azure's admin may not run, and tests with a superuser hadn't shown it. They now also run as a non-superuser.

**3. GitHub deploys with a short-lived token, and a rollback is a deploy of an older image.**
- **Why:** there is no stored Azure password to leak. The deploy identity can update the api and nothing else, and each deploy checks that it can't list secrets.
- **Limit:** whoever can change the api's image can run code that reads its secrets, so the real boundary is who can merge to `main`.
- **Cost:** a rollback can't go back past the newest migration. The floor is in [operations.md](operations.md).

Details: [Azure](operations.md#azure-part-l).

## Part N: the email channel

**4. The copy to a person's inbox doesn't depend on the api.**
- **Why:** the Email Worker forwards each email to Gmail alongside its call to the api, so an api outage can't lose a customer's message. If both fail, the sender's mail server tries again.
- **Cost:** a second copy of personal data outside the database, which has to be deleted by hand.

**5. A reply is saved before it is sent.**
- **Why:** the reviewer's decision and the exact email are stored in one transaction before Resend is called, so a crash leaves a visible row, not a lost reply. An unclear result is retried with the same idempotency key, so the customer doesn't get it twice.
- **Cost:** a "sending problems" list to maintain. "Sent" means accepted by Resend: a later bounce isn't shown yet.

**6. Incoming email is signed, and its limits are counted in Postgres.**
- **Why:** the endpoint is public and every accepted email costs model calls. An HMAC signature with a 5-minute window rejects anything the Worker didn't send. In-memory limits would reset each time the api scales to zero.
- **Cost:** the signature exists in JavaScript and Python, held together by one shared test vector.

Details: [the email channel](how-it-works.md#the-email-channel-part-n).

## Part O: the claim check

**7. The model proposes evidence, and code gives the verdict.**
- **Why:** a second model call must quote the article sentence behind each claim. Code then checks that the quote really is in that article, so the checker can't pass a claim on an invented quote.
- **Cost:** roughly $0.0007 per reply, more than the draft itself. Correct sentences are sometimes flagged when they paraphrase.

**8. It blocks email drafts, but only watches the chat.**
- **Why:** a wrong flag on an email costs a reviewer one look. In the chat it takes a correct answer away from the visitor: enforced on the test questions, answers dropped from 20 to 17 of 23.
- **Cost:** an unsupported chat answer can still reach a visitor. The verdict is recorded, and the chat switches to blocking once real traffic shows few false flags.

**9. The bar is set before the run, and a change that misses it is reverted.**
- **Why:** it's easy to excuse a result after seeing it. The fix for drafts that name their sources was tried twice, missed its bar, and the prompt went back to the previous version.
- **Cost:** the problem is still open. Those drafts are caught and a person writes the reply.

Details: [how it works](how-it-works.md#the-claim-check-part-o-pr-1), [measurements](evaluation.md#the-claim-check-measured-part-o-pr-1), [draft quality](evaluation.md#draft-quality-part-o-pr-2).

## Part Q: MCP server and agent

**10. The support pipeline stays a workflow, not an agent.**
- **Why:** each step is fixed and evaluated, and the safety steps run because code calls them. An agent that picks its own steps could skip one. The agent is for an operator's work across tools.
- **Cost:** a request that mixes a status question with a policy question isn't handled in one go.

**11. The agent returns one JSON decision instead of using native tool calls.**
- **Why:** the same loop runs on a free local model and on Claude, and every Claude call still goes through the one function that redacts and checks personal data.
- **Cost:** no parallel tool calls, and a loop of our own to test. The MCP server covers native tool use.

**12. The agent gets its own narrow key.**
- **Why:** its token can search, open a ticket and read a status. It can't review, send, or read what a customer wrote. It isn't set in production, and the MCP server refuses to open tickets on any API that isn't local.
- **Cost:** the agent can only be shown locally.

Details: [workflow vs agent](how-it-works.md#workflow-vs-agent-an-mcp-server-and-a-small-agent-part-q), [scores](evaluation.md#the-agent-measured-part-q).
