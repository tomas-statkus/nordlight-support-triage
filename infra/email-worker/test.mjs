// node --test infra/email-worker/test.mjs   (no dependencies, no network: fetch is replaced)
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { beforeEach, test } from "node:test";

import { ATTEMPTS, MAX_BYTES, handle, readCapped } from "./handler.js";
import * as entry from "./index.js";
import { signature } from "./sign.js";

const env = {
  API_URL: "https://api.example",
  FORMSPREE_URL: "https://formspree.example/f/x",
  FORWARD_TO: "tomas@example.com",
  INBOUND_HMAC_SECRET: "test-secret-test-secret-test-secret",
};
const RAW = "From: rasa.test@example.lt\r\nSubject: Hi\r\n\r\nHello";

let calls;
let answers;
beforeEach(() => {
  calls = [];
  answers = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    if (url === env.FORMSPREE_URL) return Response.json({ ok: true });
    const answer = answers.shift() ?? 200;
    if (answer instanceof Error) throw answer;
    return Response.json({ outcome: "created" }, { status: answer });
  };
  for (const level of ["log", "warn", "error"]) console[level] = () => {};
});

function email({ raw = RAW, forward = async () => {} } = {}) {
  const forwarded = [];
  return {
    from: "rasa.test@example.lt",
    to: "support@taskwirehq.com",
    raw: new Blob([raw]).stream(),
    forwarded,
    forward: async (to) => {
      forwarded.push(to);
      await forward();
    },
  };
}
const run = (message) => handle(message, env, { pauseMs: 0 });
const apiCalls = () => calls.filter((c) => c.url === "https://api.example/inbound/email");
const notices = () => calls.filter((c) => c.url === env.FORMSPREE_URL);

test("the signature matches the api's (vector.json)", async () => {
  const v = JSON.parse(await readFile(new URL("vector.json", import.meta.url), "utf8"));
  assert.equal(await signature(v.secret, v, new TextEncoder().encode(v.raw)), v.signature);
});

test("an email is forwarded and posted once, signed", async () => {
  const message = email();
  await run(message);
  assert.deepEqual(message.forwarded, ["tomas@example.com"]);
  assert.equal(apiCalls().length, 1);
  const { headers, body } = apiCalls()[0].init;
  assert.equal(new TextDecoder().decode(body), RAW);
  assert.equal(headers["X-Inbound-From"], "rasa.test%40example.lt");
  assert.match(headers["X-Inbound-Signature"], /^[0-9a-f]{64}$/);
  assert.equal(notices().length, 0);
});

test("a large email is cut at the cap and marked", async () => {
  await run(email({ raw: "x".repeat(MAX_BYTES + 5) }));
  const { headers, body } = apiCalls()[0].init;
  assert.equal(body.length, MAX_BYTES);
  assert.equal(headers["X-Inbound-Truncated"], "1");
});

test("an email of exactly the cap is not marked", async () => {
  const { raw, truncated } = await readCapped(new Blob(["x".repeat(10)]).stream(), 10);
  assert.equal(raw.length, 10);
  assert.equal(truncated, false);
});

test("a cold or failing api is tried again", async () => {
  answers = [new DOMException("slow", "TimeoutError"), 503, 200];
  await run(email());
  assert.equal(apiCalls().length, 3);
  assert.equal(notices().length, 0);
});

test("a refused signature is not retried, and Tomas is told without personal data", async () => {
  answers = [401];
  await run(email());
  assert.equal(apiCalls().length, 1);
  assert.equal(notices().length, 1);
  assert.doesNotMatch(notices()[0].init.body, /rasa|example\.lt|Hello/);
});

test("a failed forward alone is accepted: the ticket exists", async () => {
  await run(email({ forward: async () => { throw new Error("no"); } }));
  assert.equal(notices().length, 0);
});

test("when both fail the Worker throws, so the sender's server retries", async () => {
  answers = Array(ATTEMPTS).fill(503);
  await assert.rejects(run(email({ forward: async () => { throw new Error("no"); } })));
  assert.equal(apiCalls().length, ATTEMPTS);
});

test("the entry file exports only the handler: the runtime refuses anything else", () => {
  assert.deepEqual(Object.keys(entry), ["default"]);
  assert.deepEqual(Object.keys(entry.default), ["email"]);
});
