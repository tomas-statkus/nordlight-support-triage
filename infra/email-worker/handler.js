// support@taskwirehq.com (Part N). Cloudflare Email Routing hands each email to this Worker, which
//   1. forwards a copy to Tomas's verified address, so no email depends on the api working;
//   2. posts the raw email, signed, to the api's /inbound/email, where it becomes a ticket for /review.
//
// If only the api fails, Tomas gets a notice through the Formspree form the chat notices use, with no
// personal data in it. If both fail, the Worker throws: Cloudflare then answers the sending server with a
// temporary error and it tries again later. The api recognises a repeated email by its Message-ID.
//
// Settings: API_URL and FORMSPREE_URL in wrangler.jsonc; INBOUND_HMAC_SECRET and FORWARD_TO are secrets
// (wrangler secret put). It logs outcomes only, never an address, a subject or text.

import { signedHeaders } from "./sign.js";

export const MAX_BYTES = 1024 * 1024; // the api refuses more; the text comes before any attachment
export const ATTEMPTS = 3;
const ATTEMPT_MS = 120_000; // a cold api plus its embedding model took about 80 s (README, Part L)
const PAUSE_MS = 5_000;

/** The email's first MAX_BYTES bytes. The stream can be read once, so retries reuse this copy. */
export async function readCapped(stream, limit = MAX_BYTES) {
  const reader = stream.getReader();
  const chunks = [];
  let size = 0;
  let truncated = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const room = limit - size;
    if (value.length > room) {
      chunks.push(value.subarray(0, room));
      size = limit;
      truncated = true;
      await reader.cancel();
      break;
    }
    chunks.push(value);
    size += value.length;
  }
  const raw = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    raw.set(chunk, offset);
    offset += chunk.length;
  }
  return { raw, truncated };
}

/** Posts the email until the api answers. A 4xx won't change on a retry, except 429. */
export async function postToApi(env, envelope, raw, { pauseMs = PAUSE_MS } = {}) {
  let last = "not tried";
  for (let attempt = 1; attempt <= ATTEMPTS; attempt++) {
    if (attempt > 1) await new Promise((resolve) => setTimeout(resolve, pauseMs));
    try {
      const response = await fetch(`${env.API_URL}/inbound/email`, {
        method: "POST",
        headers: await signedHeaders(env.INBOUND_HMAC_SECRET, envelope, raw), // a fresh timestamp each time
        body: raw,
        signal: AbortSignal.timeout(ATTEMPT_MS),
      });
      if (response.ok) {
        const { outcome } = await response.json();
        console.log(`api: ${outcome} (attempt ${attempt})`);
        return true;
      }
      last = `HTTP ${response.status}`;
      if (response.status < 500 && response.status !== 429) break;
    } catch (error) {
      last = error.name;
    }
    console.warn(`api attempt ${attempt} failed: ${last}`);
  }
  console.error(`api: gave up, ${last}`);
  return false;
}

async function notify(env) {
  try {
    const response = await fetch(env.FORMSPREE_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        _subject: "Taskwire email: one is missing from /review",
        message: "An email to support@ was forwarded to you, but the api didn't take it. Answer it from the forwarded copy.",
      }),
    });
    if (!response.ok) console.error(`notice refused: HTTP ${response.status}`);
  } catch (error) {
    console.error(`notice not sent: ${error.name}`);
  }
}

export async function handle(message, env, options) {
  const { raw, truncated } = await readCapped(message.raw);
  const envelope = { from: message.from ?? "", to: message.to ?? "", truncated };
  // Side by side: the copy to Gmail doesn't wait for a cold api.
  const [forwarded, posted] = await Promise.all([
    message.forward(env.FORWARD_TO).then(
      () => true,
      (error) => {
        console.error(`forward failed: ${error.name}`);
        return false;
      },
    ),
    postToApi(env, envelope, raw, options),
  ]);
  if (!posted && !forwarded) throw new Error("neither forwarded nor stored: the sender should retry");
  if (!posted) await notify(env);
}
