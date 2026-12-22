# Hirevion public API

Read jobs, applications, interviews and interview results from your own systems, such as an ATS or a data warehouse. The API answers in JSON over HTTPS at `/api/v1/public/…`. The OpenAPI document (`/api/v1/openapi.json`, tag `public`) has the full schemas.

## Authentication

An administrator creates a key in **Administration → API keys**, choosing its scopes and, optionally, an expiry. The key is shown once. Hirevion keeps only a fingerprint of it, so store it in your system's secret store.

Send it with every call:

```http
GET /api/v1/public/jobs HTTP/1.1
Host: app.example.com
Authorization: Bearer hv_0123456789ab_…
```

- **401 `invalid-api-key`:** no key, a wrong key, or a revoked or expired key. A key also stops working while its organisation is suspended. All of these get the same answer.
- **403 `insufficient-scope`:** the key is live but lacks the route's scope.

## Scopes

| Scope | Lets the key |
|---|---|
| `jobs:read` | list jobs |
| `candidates:read` | list a job's applications, with each candidate's name and email |
| `interviews:read` | list interviews and their status |
| `results:read` | read an interview's scores once it is evaluated |

Give each key the fewest scopes it needs.

## Rate limits

600 requests a minute per key. Every answer carries the `RateLimit-Policy` and `RateLimit` headers. Past the limit, the answer is 429 `rate-limited` with `Retry-After`.

## Paging

Lists return `{ "items": [...], "next_cursor": "…" }`, newest first. Pass `next_cursor` back as `cursor` to get the next page; the last page has `next_cursor: null`. Use `limit` (1–100, default 25) to set the page size.

## Calls

| Call | Scope | Notes |
|---|---|---|
| `GET /api/v1/public/jobs?status=open` | `jobs:read` | id, number, title, status, location, work model, employment type, times |
| `GET /api/v1/public/jobs/{job_id}/applications` | `candidates:read` | each application's stage and hiring status, rank and source, with the candidate's id, name and email; 404 `job-not-found` |
| `GET /api/v1/public/interviews?job_id=…&status=completed` | `interviews:read` | ids, status, window, started and completed times |
| `GET /api/v1/public/interviews/{interview_id}/result` | `results:read` | overall and communication scores and per-skill scores from the interview's evaluation; 404 `result-not-ready` until then. `overall_score` is null when too little of the interview was assessed to give one, and `withheld_reason` says why (`low_coverage`, `required_skill_not_assessed` or `too_few_answers`): treat it as "not enough to score", never as 0 |

Errors are RFC 9457 problems (`application/problem+json`) with a `code` field.

## Changes

The API is versioned in its path (`/api/v1`). Fields may be added within a version, so ignore fields you don't use. Removing or renaming a field needs a new version.
