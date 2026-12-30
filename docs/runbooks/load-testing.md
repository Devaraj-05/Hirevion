# Load testing and performance budgets

`uv run hv load` measures one API instance on the `mock` AI profile (SP-23, ADR-0067). It signs in once as a seeded recruiter. Then a number of virtual users each send the next request as soon as the last one answers, picked from a weighted mix of the recruiter app's reads:

| Route | Weight | Budget (p95) |
|---|---|---|
| `GET /auth/session` | 3 | 200 ms |
| `GET /dashboard` | 2 | 200 ms |
| `GET /jobs?limit=25` | 3 | 200 ms |
| `GET /candidates?limit=25` | 3 | 200 ms |
| `GET /interviews?limit=25` | 3 | 200 ms |
| `GET /questions?limit=25` | 1 | 200 ms |
| `GET /interview-templates` | 1 | 200 ms |
| `GET /analytics` (a report: the §106 figures, counted at most once a minute) | 1 | 500 ms |

These are the lists, `--mix reads`. **`--mix mixed` is a working day**: the same reads, and also a job, its ranking, a candidate's whole page, four searches, the unread count that every open page asks for, and one written note in about thirty requests. It opens the jobs and candidates it finds after signing in, so it needs data (below).

The budgets come from PRD §100 ("normal UI interaction: <100–200 ms") and master plan §13 ("p95 UI interactions under 200 ms"). The command also fails when more than 1% of requests fail. It prints each route's p50, p95, p99, maximum and status codes, and `--json` writes the report.

## Running it

1. The stack is up (`uv run hv up`), the database is migrated (`uv run hv migrate`) and the seeded users exist (`uv run hv seed-identity`).
2. Start **one** API instance without reload, on the mock profile, with the per-address limit raised. Every virtual user shares 127.0.0.1, and the global limit (600 requests a minute per address) would otherwise be what's measured:

   ```bash
   HV_AI_PROFILE=mock HV_API_IP_RATE_LIMIT=1000000 \
     uv run python -m uvicorn hirevion_api.main:app --host 127.0.0.1 --port 8010 --no-access-log
   ```

   On this PC, Postgres and Valkey listen on 15432 and 16379, so also set `POSTGRES_PORT=15432 VALKEY_PORT=16379`. Add `--workers 4` to measure several processes.
3. For numbers that mean something, fill the database first: `uv run hv load-data` writes 20 made-up companies with 50,000 candidates, their screening, their history, 5,000 finished interviews with evaluations and events, and 150,000 AI calls. The development company, where the load test signs in, gets 30% of them. It takes a minute or two, refuses in production, and refuses to run twice (`hv reset` starts from nothing). `--organizations`, `--candidates` and `--interviews` change the amounts. No address in it can be delivered.
4. `uv run hv reset-limits`, then:

   ```bash
   uv run hv load --json load.json
   ```

   The defaults are the budget gate below: the instance on port 8010, 3 users, 30 seconds. It exits 0 within budget and 1 otherwise, naming each breach, and says so when answers were 429 (the limiter was measured). `--users`, `--duration` and `--base-url` change the run; `--budget-p95-ms` changes the UI reads' budget, while report routes keep their own. `--seed` sets each virtual user's sequence of requests, so a run can be repeated.

## The budget gate

**One worker process, 3 concurrent busy users, 30 seconds: within budget.** Run it after a change that touches a hot path (authentication, sessions, the list endpoints, the database layer). Three closed-loop users with no pause between requests are far more than three people: a recruiter clicking through the app sends a request every few seconds, so this is the load of dozens of active recruiters on one process.

## Results on the development PC (2026-12-02)

The PC has 8 logical processors, with Postgres and Valkey in Docker Desktop and the load generator on the same machine. The dev database holds synthetic data: 54 jobs, 238 candidates, 37 interviews and 120 questions. Each step ran for 30 seconds after a 1-second warm-up, with no errors.

| Workers | Users | Requests/s | p50 (median route) | p95 (median route) | p95 analytics | Within budget |
|---|---|---|---|---|---|---|
| 1 | 1 | 18.6 | 43 ms | 68 ms | 334 ms | yes |
| 1 | 2 | 30.1 | 52 ms | 99 ms | 307 ms | yes |
| 1 | 3 | 32.2 | 75 ms | 133 ms | 436 ms | yes |
| 1 | 5 | 42.5 | 92 ms | 173 ms | 526 ms | no (analytics) |
| 4 | 5 | 37.1 | 112 ms | 207 ms | 539 ms | no |
| 4 | 10 | 54.0 | 128 ms | 321 ms | 891 ms | no |
| 4 | 20 | 64.7 | 265 ms | 463 ms | 1,601 ms | no |

What the numbers say:

- **One process is bound by its own CPU.** Under cProfile at 10 users, the process was busy rather than waiting for the database: about 30–40 ms of Python work per request (SQLAlchemy, Pydantic, FastAPI) on its one core. It levels off near 35–40 requests/s. Beyond that, extra users only queue: up to 50 users there were no errors, just longer waits.
- **More processes help, up to this PC's limit.** Four workers reach about 65 requests/s. That is close to what this PC's Docker Desktop Postgres serves: about 1,500 simple queries/s over 10 connections, with a round trip of about 1 ms, and a request makes several queries. The load generator shares the same processors. A production host with Postgres on its own server will scale further; the Cloud Migration Plan measures that (§100's 1,000 → 10,000+ interviews).
- **Analytics was the slowest route.** It counted everything on every request, and was the first route to break at 5 users. Since 2026-12-30 the figures are counted once and kept for a minute, or until something changes in the organisation (ADR-0137).
- **Capacity rule of thumb** for sizing: one API process per 30 requests/s of recruiter reads at p95 ≤ 200 ms. Scale the API horizontally (PRD §100: "scale independently"); the API keeps no state of its own.

## Measuring further

- **The database pool:** each process uses SQLAlchemy's default (5 connections, 10 more on demand, closed when returned). At 10 users, a pool of 20 reached about 35 requests/s, against about 32 with the default, so the pool isn't the limit on this PC. Size it in the cloud plan, against a real database server.
- **Live interviews:** the voice agents' capacity is measured with the interview simulator (`uv run hv interview-sim`), and `max_sessions` limits each agent (`interview_session/agent_load.py`).
