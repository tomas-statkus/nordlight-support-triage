// The signature the api checks (service/app/channels/email.py, signature()). vector.json is checked on
// both sides, by test.mjs here and by service/tests/test_email.py there.

const encoder = new TextEncoder();

/** The fields must be percent-encoded already, so none can contain the newline that separates them. */
export async function signature(secret, { timestamp, from, to, truncated }, raw) {
  const head = encoder.encode(`v1\n${timestamp}\n${from}\n${to}\n${truncated}\n`);
  const message = new Uint8Array(head.length + raw.length);
  message.set(head);
  message.set(raw, head.length);
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, [
    "sign",
  ]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, message));
  return Array.from(mac, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function signedHeaders(secret, { from, to, truncated }, raw, now = Date.now()) {
  const fields = {
    timestamp: String(Math.floor(now / 1000)),
    from: encodeURIComponent(from),
    to: encodeURIComponent(to),
    truncated: truncated ? "1" : "0",
  };
  return {
    "Content-Type": "message/rfc822",
    "X-Inbound-Timestamp": fields.timestamp,
    "X-Inbound-From": fields.from,
    "X-Inbound-To": fields.to,
    "X-Inbound-Truncated": fields.truncated,
    "X-Inbound-Signature": await signature(secret, fields, raw),
  };
}
