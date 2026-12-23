# ADR-0127: Outgoing webhooks

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 164
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented". It reverses the decision of 2026-10-25 not to build PRD §77's webhooks.
- **For the receiving side:** [docs/api/webhooks.md](../../api/webhooks.md).

## Context

- PRD §77 names nine events and asks for HMAC signatures, a timestamp, replay protection, retries and delivery logs. The audit adds a secret that can be changed without losing a request, resending, a test button, turning off an address that never answers, and protection against requests into our own network.
- The parts that existed: organisation API keys and the read-only public API ([ADR-0063](0063-public-api-and-api-keys.md)), sealed credentials ([ADR-0064](0064-ats-integrations.md)) and an HTTP transport that only connects to public addresses.

## Decision

### Events

- **Sixteen events:** the PRD's nine, plus `application.created`, `application.status_changed`, `screening.completed`, `interview.scheduled`, `interview.abandoned`, `interview.cancelled` and `interview.expired`. A receiver could otherwise not tell that an interview it waits for will never be completed.
- **Ids, states and times only.** No name, address, answer, score or reason. The receiver reads those with an API key, whose scopes the administrator chose, so a webhook can't widen what a system may see.
- **`report.ready` goes out with `evaluation.completed`,** because a report is made from the evaluation when someone opens it. Both are kept, since the PRD names both.

### Writing them down

- **`announce()` runs in the transaction of the change** and adds one row per address that wants the event to `webhook_deliveries`. An event is sent exactly when its change is kept.
- **It isn't sent through the general outbox and Valkey.** A delivery has its own times, attempts and answer, which the log shows; a stream entry has none. The table is an outbox of its own, read by a worker with row locks.
- **Nothing is stored** when no address wants the event.

### Sending

- **The worker claims a delivery, commits, sends, then writes down the answer.** No transaction is open while another company's system answers. A claim ends after 90 seconds, so a crash means a second attempt, never a lost event.
- **Eight tries in about 42 hours,** each spread by 10 percent. `Retry-After` on a 429 or 503 is respected, up to a day.
- **At most ten events of one address in a round,** so that a slow one doesn't hold up the others.
- **Only HTTPS to public addresses,** checked when it is saved and again at each connection, without redirects or the server's proxy settings. The answer's body is never read, so the log can't be used to look at anything.

### Signing

- **The open Standard Webhooks scheme:** `webhook-id`, `webhook-timestamp` and `webhook-signature`, HMAC-SHA256 over all three parts. Receivers find ready libraries for it. Our own format would have made every customer write their own check.
- **The secret** is 32 random bytes, shown once and sealed under `HV_INTEGRATIONS_KEY`.
- **A new secret** can leave the old one signing too for one, three or seven days, or stop it at once when it has leaked.

### Turning off

- **`410 Gone` turns the address off at once.** So does an event that failed all eight times, if nothing has arrived for a day. One bad event at a system that works doesn't.
- **The administrators get an email** with the address's host, never the whole address, which may hold a token.
- **What happens while it is off isn't sent later.** A system that has been away for a week should read the current state, not a week of old events.

### Managing

- **Settings → Webhooks** (`admin.webhooks.manage`). Adding, changing, removing and a new secret need a confirmed password, because they decide where the organisation's events go. Everything is audited.
- **A test event** is sent at once and once, and the page says what came back. It doesn't count towards turning an address off.
- **The log** keeps 30 days: ids only, removed by the retention sweep.

## Consequences

- A deployment needs `HV_INTEGRATIONS_KEY`. If the key is lost, every webhook needs a new secret; the page says so for each.
- Events can arrive twice or in another order. The guide tells receivers how to handle both.
- An organisation that only allows requests from known addresses needs a fixed outgoing address from the deployment. That isn't part of this decision.
- `HV_INTEGRATIONS_ALLOW_PRIVATE` now also lets webhooks reach local addresses. It stays for development only.
