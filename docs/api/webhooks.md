# Webhooks

Written for: developers whose system should hear about what happens in Hirevion.

A webhook is an HTTPS request we send to an address of yours the moment something happens: an interview is completed, a report can be read, a candidate is selected. An administrator adds the address under **Settings → Webhooks**, chooses the events and gets a signing secret, shown once. The [public API](public-api.md) is for reading; webhooks tell you when to read.

## A request

```http
POST /in HTTP/1.1
content-type: application/json
user-agent: Hirevion-Webhooks/1
webhook-id: 019b4a6e-7c1d-7e55-9a57-0d4b3a9f2c11
webhook-timestamp: 1798016400
webhook-signature: v1,K5oZfzN95Z9UVu1EsfQmfVNQhnkZ2pj9o9NDN/H/pI4=

{"data":{"application_id":"…","candidate_id":"…","interview_id":"…","job_id":"…","status":"completed"},"timestamp":"2026-12-23T09:00:00+00:00","type":"interview.completed"}
```

| Field | What it is |
|---|---|
| `type` | The event, from the table below. |
| `timestamp` | When it happened. |
| `data` | Ids, states and times. Never a name, an email address, an answer or a score: read those through the public API with a key that may. |

New fields can appear in `data` at any time; ignore those you don't know. A field that is there keeps its name and meaning.

## Events

| Event | When | `data` besides the ids |
|---|---|---|
| `candidate.created` | A candidate is added. | |
| `application.created` | A candidate is added to a job. | |
| `application.status_changed` | Their status for a job changes, by a person or because the interview moved on. | `status`, `from_status` |
| `screening.completed` | A resume has been screened for a job, again too. | |
| `candidate.shortlisted` | The status becomes `shortlisted`. | `status`, `from_status` |
| `candidate.selected` | A person selects the candidate. | `status`, `from_status` |
| `candidate.rejected` | A person rejects the candidate. | `status`, `from_status` |
| `interview.created` | An interview is set up. It may not have a time yet. | `status` |
| `interview.scheduled` | It has a time, or a new one. | `status`, `starts_at`, `expires_at` |
| `interview.started` | The candidate starts. | `status` |
| `interview.completed` | It is completed. | `status` |
| `interview.abandoned` | It broke off and wasn't finished. | `status` |
| `interview.cancelled` | It is cancelled. | `status` |
| `interview.expired` | Its time passed without it. | `status` |
| `evaluation.completed` | It has been evaluated. | `status`, `evaluation_id` |
| `report.ready` | Its report can be read. | `status`, `evaluation_id` |
| `webhook.test` | An administrator pressed **Send a test event**. | `webhook_id` |

The ids are `candidate_id`, `application_id`, `job_id` and `interview_id`, as far as the event has them: the same ids the public API uses.

A change of status is sent as `application.status_changed` and, for the three decisions, as its own event too. Choose one or the other.

## Check the signature first

Anyone can send a request to your address. The signature proves that it is ours, wasn't changed and isn't an old one sent again. It follows the open [Standard Webhooks](https://www.standardwebhooks.com/) scheme, so you can use one of its libraries, or a few lines of your own:

1. Take the body as the raw bytes you received, before anything parses it.
2. Refuse a `webhook-timestamp` more than five minutes away from now.
3. Join `webhook-id`, `webhook-timestamp` and the body with dots, and make the HMAC-SHA256 of it. The key is what follows `whsec_` in your secret, decoded from base64.
4. Compare its base64 with each signature in `webhook-signature` (separated by spaces, each after `v1,`), in constant time. One match is enough.

Python:

```python
import base64
import hashlib
import hmac
import time


def is_ours(secret: str, headers, body: bytes) -> bool:
    sent_at = headers.get("webhook-timestamp", "")
    if not sent_at.isdecimal() or abs(time.time() - int(sent_at)) > 300:
        return False
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers.get('webhook-id', '')}.{sent_at}.".encode() + body
    wanted = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    return any(
        hmac.compare_digest(f"v1,{wanted}", one)
        for one in headers.get("webhook-signature", "").split(" ")
    )
```

Node.js:

```js
import { createHmac, timingSafeEqual } from "node:crypto";

export function isOurs(secret, headers, body) {
  const sentAt = headers["webhook-timestamp"] ?? "";
  if (!/^\d+$/.test(sentAt) || Math.abs(Date.now() / 1000 - Number(sentAt)) > 300) return false;
  const key = Buffer.from(secret.replace(/^whsec_/, ""), "base64");
  const wanted = createHmac("sha256", key)
    .update(`${headers["webhook-id"] ?? ""}.${sentAt}.`)
    .update(body) // the raw bytes, not the parsed JSON
    .digest();
  return (headers["webhook-signature"] ?? "").split(" ").some((one) => {
    const given = Buffer.from(one.replace(/^v1,/, ""), "base64");
    return one.startsWith("v1,") && given.length === wanted.length && timingSafeEqual(given, wanted);
  });
}
```

Never write the secret into your code or a log. If it leaks, make a new one under **Settings → Webhooks → New secret** and choose to stop the old one at once.

**Changing the secret without losing a request:** choose how long the old secret stays good (one, three or seven days). Until then each request carries two signatures, one with each secret. Put the new secret in your system during that time.

## Answer quickly

- Answer with any `2xx` status within 15 seconds. Put the event in a queue of yours and do the work afterwards.
- What you write in the answer isn't read.
- Every other answer counts as a failure, redirects included: we don't follow them, so give us the final address.

## When it doesn't arrive

An event that fails is tried again after about 30 seconds, 5 minutes, 30 minutes, 2, 5, 10 and 24 hours: 8 tries in about 42 hours. If you answer `429` or `503` with `Retry-After`, we wait at least that long, up to a day.

- **Twice:** you may get the same event more than once, for example when your answer was lost on the way. Its `webhook-id` stays the same: remember the ids you have handled, and answer `2xx` to one you know.
- **Order:** events can arrive in another order than they happened. Use `timestamp`, or read the current state through the public API.
- **Turned off:** if an event has failed all 8 times and nothing has arrived for a day, we turn the webhook off and email the organisation's administrators. `410 Gone` turns it off at once. What happens while it is off is not sent later: read what you missed through the public API.

**Settings → Webhooks → What was sent** lists each event of the last 30 days with your system's answer, and can send one again.

## What your address needs

- `https://` with a valid certificate, reachable from the internet. We refuse addresses inside private networks, and check that again at every connection.
- No user name or password in it. A token in the query is possible, but the signature is the better proof.

**Send a test event** shows at once what your system answered. It works for a webhook that is turned off too.
