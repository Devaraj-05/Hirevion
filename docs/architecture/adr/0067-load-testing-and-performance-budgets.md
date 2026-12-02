# ADR-0067: Load testing and performance budgets

- **Status:** Accepted (D7-2)
- **Date:** 2026-12-02
- **Sub-project:** D7-2 (SP-23: production hardening, capacity)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **Master plan §14 SP-23** asks for "load and capacity tests (`mock` profile)" and "performance budgets". §13 sets p95 UI interactions under 200 ms. PRD §100 sets normal UI interaction at "<100–200 ms" and a growth path from 10 to 10,000+ concurrent interviews, with the API scaled independently.
- **The plan's testing section named k6.** k6 isn't installed on the development PC, and CLAUDE.md §5 forbids unnecessary dependencies. The CLI already depends on httpx and asyncio, which can drive a closed-loop load.
- **Cloud-scale tests** (1,000 → 10,000+) belong to the Cloud Migration Plan. This part measures one instance locally.

## Decision

- **`uv run hv load`** (`tools/devcli/src/hirevion_devcli/load.py`):
  - **Sign-in:** once, as a seeded recruiter. Sign-in is rate limited per address, so many sign-ins from one machine would measure the limiter. The session and CSRF cookies are sent by hand because they are `Secure` and the API may be plain HTTP locally.
  - **Load:** `--users` closed-loop virtual users, each sending its next request when the last answers, for `--duration` seconds after a 1-second warm-up. Requests come from a weighted mix of the recruiter app's reads: session, dashboard, the job, candidate, interview and question lists, templates and analytics.
  - **Report:** p50/p95/p99, maximum and status codes per route, and throughput. `--json` writes it.
  - **Budget:**
    - p95 ≤ 200 ms for UI reads;
    - a report's own budget, 500 ms for `/analytics`, which computes the §106 KPIs in about 20 aggregate queries;
    - at most 1% errors.
    
    A breach exits 1 and names the route.
  - **The instance under test** runs without reload, on `HV_AI_PROFILE=mock`, with `HV_API_IP_RATE_LIMIT` raised: every virtual user shares one address, and the global per-address limit (600 a minute) would otherwise be what's measured.
- **The budget gate:** one worker process, 3 concurrent busy users, 30 seconds, within budget. It needs a running stack, so it is a local gate (`docs/runbooks/load-testing.md`), not a CI job.
- **Measured on the development PC** (8 logical processors; Postgres and Valkey in Docker Desktop; synthetic data; 2026-12-02):
  - **One process:** within budget up to 3 users (32 requests/s). It levels off near 35–40 requests/s, bound by its own CPU: about 30–40 ms of Python work per request, per cProfile. Up to 50 users there were no errors, only queueing.
  - **Four processes:** about 65 requests/s, near what this PC's Docker Postgres serves (about 1,500 simple queries/s over 10 connections, about 1 ms per round trip).
  - **Sizing rule:** one API process per 30 requests/s of recruiter reads at p95 ≤ 200 ms. Scale the API horizontally; it keeps no state of its own.

## Consequences

- A change to a hot path can be checked against the budgets with one command, and the runbook records the baseline to compare with.
- `/analytics` is the first route to break its budget (at 5 users per process). Caching its figures briefly is the next step if dashboards are opened often.
- Not measured here, left to the Cloud Migration Plan: the database pool against a real server, WebSocket fan-out at scale, and media (LiveKit) capacity. The voice agent's per-worker limit stays `max_sessions` (`agent_load.py`), sized with the interview simulator.
