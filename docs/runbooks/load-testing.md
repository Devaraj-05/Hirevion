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

## Results with 50,000 candidates (2026-12-31)

The same PC with nothing else running, but a database of 50,000 made-up candidates and the mixed day (`--mix mixed`: reading, searching, the bell, and people who write notes). Each step ran for 30 seconds, and no request failed. All times are in milliseconds. "Median route" is the middle one of all pages measured.

| Workers | Users | Requests/s | p50 (median route) | p95 (median route) | p50 analytics | p95 analytics | Slowest other page (p95) |
|---|---|---|---|---|---|---|---|
| 1 | 3 | 28.9 | 90 | 145 | 73 | 105 | candidate, 245 |
| 1 | 5 | 30.1 | 146 | 257 | 116 | 477 | candidate, 415 |
| 1 | 10 | 26.2 | 339 | 586 | 259 | 1,758 | candidate, 866 |
| 1 | 20 | 27.6 | 650 | 984 | 562 | 763 | candidate, 1,787 |
| 2 | 3 | 32.9 | 77 | 120 | 58 | 1,168 | dashboard, 244 |
| 2 | 5 | 38.8 | 113 | 189 | 78 | 1,303 | dashboard, 300 |
| 2 | 10 | 43.4 | 211 | 324 | 185 | 295 | candidate, 632 |
| 2 | 20 | 37.9 | 411 | 930 | 316 | 875 | candidate, 1,490 |
| 4 | 3 | 33.8 | 71 | 122 | 51 | 1,278 | candidate, 270 |
| 4 | 5 | 39.9 | 111 | 172 | 80 | 1,593 | dashboard, 316 |
| 4 | 10 | 47.1 | 170 | 300 | 157 | 297 | candidate, 626 |
| 4 | 20 | 54.4 | 345 | 532 | 293 | 362 | dashboard, 1,008 |

A "user" here asks for the next page as soon as the last one has come, without a pause. Real people read what they opened, so each of them stands for many colleagues at work.

What the numbers say:

- **How many people one process serves:** about 30 requests/s, as with the small database. Somebody who opens a page every ten seconds makes about 0.3 requests/s (a page asks two or three things), so one process carries roughly 100 recruiters at work at the same time, and four on this PC about 150, with p95 near 300 ms. That is a calculation from the requests, not a run with 100 people.
- **The budget isn't quite kept with 50,000 candidates.** With three users who never stop, a candidate's page and the dashboard take 220 to 270 ms at p95 against a budget of 200. Nothing fails under load; pages get slower.
- **Analytics comes from the store.** Counting takes between 1 and 2 seconds with this much data, and happens once a minute as long as nobody changes anything. A step of 30 seconds asks 16 to 42 times, so one or two counts decide its p95; the p50 shows what people usually wait.
- **The run found a mistake in the store.** Every note somebody wrote threw the figures away, although no figure counts notes: the p50 was 827 ms with one worker and three users, and 2,745 ms with twenty. Leaving notes out (ADR-0137) also gave the other pages room: 15 to 32% more requests/s in every step.
- **This PC is the limit from two workers on.** The load generator, Postgres and the API share eight processors. A production server with its own database has to be measured by itself.

## Measuring further

- **The database pool:** each process uses SQLAlchemy's default (5 connections, 10 more on demand, closed when returned). At 10 users, a pool of 20 reached about 35 requests/s, against about 32 with the default, so the pool isn't the limit on this PC. Size it in the cloud plan, against a real database server.
- **Live interviews:** the voice agents' capacity is measured with the interview simulator (`uv run hv interview-sim`), and `max_sessions` limits each agent (`interview_session/agent_load.py`).

## Interviews at once

`uv run hv load-interviews` answers "how many interviews can run at once, and what does each one need?" (audit Q154). It starts its own stack on free ports (containers `hv-audit-load-*`), makes the interviews, plays the candidates, checks every number and removes everything again, also after an error or Ctrl+C. It never calls a real AI or speech vendor and costs nothing. There are two kinds of run, and every result says in its first line which one it is. **Never compare or add up numbers of the two kinds.**

| | `--sound` (the default) | `--no-sound` |
|---|---|---|
| Name in the results | **with sound** | **conversation only** |
| Real | LiveKit, the interview agent as production starts it (voice detection, turn taking, its speech plugins and their fallback), the API, PostgreSQL, Valkey | The interviewer's conversation, lock, clock and nudges, the API, PostgreSQL, Valkey |
| Stand-ins | The speech vendors: they take a vendor's time, and one transcript in ten comes 4 to 8 seconds late, as in the live run of 2026-11-15. The AI: the mock, with a model's delays | The AI, as on the left. There is no LiveKit, voice or recogniser: the time people speak is waited out |
| Reply time | From the candidate's last sound to the interviewer's first | From the last word to the next question's text |
| Good for | How many interviews an agent holds, and what each needs | Whether the database and Valkey hold many interviews |

The candidates sign in and start like the desktop app, one a second. They speak made-up sentences into a microphone track, sometimes pause in the middle of an answer, one in five loses the connection and comes back, and at the end they ask to stop. Each word carries a mark in its sound, and the recogniser's stand-in reads the marks out of the sound that reaches it: a word lost on the way is missing from the transcript, and is reported as a cut or missed turn.

```bash
uv run hv load-interviews --interviews 10,25,50 --report with-sound.md --json with-sound.json
uv run hv load-interviews --interviews 10,25,50 --no-sound --report conversation.md
```

- `--interviews`: the levels. They run from the smallest up, and the run ends at the first one that the PC can't hold.
- `--minutes` (3): how long each candidate answers. A level takes that, plus about a second for each interview and three to five minutes for starting, the goodbye and the extra interview.
- `--sessions` (10): how many interviews one agent worker takes. There are as many workers as the level needs.
- **It stops by itself** when less than 1.2 GB of memory is free, and says at which level. The levels after it are listed as "not run".
- **One interview more:** with sound, when every candidate has been greeted, another one starts. With a place free it must get its interviewer at once, from any worker. With none free it must be told that it waits, and get its interviewer when a place is free.
- The report has the figures and a list of checks; the command exits 1 when one fails. The last check, "This PC kept up with the test itself", tells a slow product from a full PC: if it fails, run the level again on a quiet PC before you believe the times.
- The notes and logs of the last run stay in `.ci-local/load-interviews`.

**On Windows the interviews of a worker are threads of one process; on Linux, in production, each has a process of its own.** So the memory an interview needs is higher in production, and a worker there isn't held back by Python's one core at a time. Measure memory once more in staging.

Results: to be measured (10, 25 and 50 at once).

## How large must it be?

What to have running for a number of interviews at the same time. "To be measured" waits for the levels above. Everything else is a setting of ours or a vendor's published number, each with its source below the tables; nothing here has been tried on the cloud's machines yet.

| Interviews at once | 10 | 25 | 50 | 100 | 200 |
|---|---:|---:|---:|---:|---:|
| Interview agent workers of 10 places, one of them spare | 2 | 4 | 6 | 11 | 21 |
| Processor for them, as reserved (3 cores each) | 6 | 12 | 18 | 33 | 63 |
| Processor for them, as measured | to be measured | to be measured | to be measured | from 50 | from 50 |
| Memory for them, as reserved (4 GB each) | 8 GB | 16 GB | 24 GB | 44 GB | 84 GB |
| Memory for them, as measured | to be measured | to be measured | to be measured | from 50 | from 50 |
| Vision agents, if every interview has a third eye (4 places each) | 3 | 7 | 13 | 25 | 50 |
| Processor for them (0.4 cores an interview, [ADR-0043](../architecture/adr/0043-third-eye-vision-agent.md)) | 4 | 10 | 20 | 40 | 80 |
| LiveKit's recorder: cores it sets aside for the sound | 10 | 25 | 50 | 100 | 200 |
| … and for the third eye's picture as well | 20 | 50 | 100 | 200 | 400 |
| LiveKit servers of 4 cores, for safety never fewer than two | 2 | 2 | 2 | 2 | 2 |
| LiveKit's processor, as measured | to be measured | to be measured | to be measured | from 50 | from 50 |
| Database connections at the very most (15 an interview, 15 for each API and worker process) | 210 | 435 | 810 | 1,575 | 3,090 |
| Database connections, as measured | to be measured | to be measured | to be measured | from 50 | from 50 |
| Azure database that allows them | D4ds_v5 | D4ds_v5 | D4ds_v5 | D4ds_v5 | D8ds_v5 |

What to know about it:

- **Places, not processors, are what runs out.** A worker takes 10 interviews (`HV_AGENT_MAX_SESSIONS`) and refuses the next. LiveKit's own rule is 10 to 25 conversations on 4 cores and 8 GB [1].
- **Production starts with 20 places and grows to 60** (`infra/k8s/base/agents.yaml`: 2 to 6 workers). It grows when the workers use more than half of the 3 cores each reserves, which is 0.15 cores an interview at 10 interviews. If an interview needs less than that, full workers never ask for another one. The measured figure decides; the safe way is to grow by places taken.
- **The recorder may be the first limit.** LiveKit's recorder counts one core for each sound recording and one for each picture track, and refuses what no longer fits in 80% of its processors [2, 3]. Production runs two recorders and nothing adds more. On 8-core machines that is about 12 interviews with sound alone, or 6 with a third eye. The audio-only cost can be set lower (`sdk_audio_room_composite_cpu_cost`; LiveKit's example says 0.5). Measure it, then set it, or add recorders.
- **A local PostgreSQL allows 100 connections** by default, Azure's D4ds_v5 1,718 and D8ds_v5 3,437, 15 of which are Azure's own [4]. Each interview has a connection pool of its own (5, and up to 10 more while busy).
- **LiveKit itself is hardly the limit:** its own test had 10 speakers and 3,000 listeners on 16 cores at 80% [5]. Two servers are for when one fails.

**The vendors' limits on simultaneous use**, read on their own pages on 30 December 2026. Check them again, and the account's own numbers, before a large customer:

| Vendor, and what we use it for | One interview needs | Smallest plan's limit | Larger plans | Enough for |
|---|---|---|---|---|
| Deepgram Nova-3, live hearing [6] | 1 connection the whole time | Pay as you go: 150 | Growth: 225 (150 for Europe, Australia and India); Enterprise: from 300 | 100; ask for Enterprise before 150 |
| ElevenLabs Flash, the voice [7] | 1 only while sound is being made | Free 4, Starter 6, Creator 10 | Pro 20, Scale and Business 30, Enterprise more. Above it, requests wait in a queue | to be measured ("voice, speaking" in the report) |
| Deepgram Aura-2, the backup voice [6] | 1 while it speaks, only when ElevenLabs fails | 45 | Growth: 60 (45 for Europe, Australia and India); Enterprise: from 100 | to be measured, as above |
| ElevenLabs live hearing, the backup [7] | 1 the whole time, only when Deepgram fails | Free 6, Starter 9, Creator 15 | Pro 30, Scale and Business 45, Enterprise more | 45. **If Deepgram fails, more interviews than that lose their hearing** |
| OpenAI, the answers' analysis and follow-ups [8, 9] | 2 to 4 calls a minute | Build ($5 paid in): 5,000 calls and 2 million tokens a minute | Launch ($100): 10,000 and 10 million; Grow ($500): 30,000 and 180 million | 200 (800 calls a minute at most). No limit on calls at the same time is published |
| Gemini, where a route uses it [10] | the same | calls and tokens a minute and calls a day, by model and tier | the account's own page shows them | look it up for the account |
| OpenRouter, where a route uses it [11] | the same | Models marked `:free`: 20 calls a minute | Paid models: no limit of its own, but a cap on the money of calls under way | paid models only |

Sources, all read on 2026-12-30: [1] [LiveKit, self-hosted agents](https://docs.livekit.io/deploy/custom/deployments/); [2] [LiveKit Egress, `cpu_cost`](https://github.com/livekit/egress/blob/main/README.md); [3] [LiveKit Egress, the 80%](https://github.com/livekit/egress/blob/main/pkg/config/service.go); [4] [Azure Database for PostgreSQL, limits](https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/concepts-limits); [5] [LiveKit benchmark](https://docs.livekit.io/home/self-hosting/benchmark/); [6] [Deepgram, rate limits](https://developers.deepgram.com/reference/api-rate-limits); [7] [ElevenLabs, concurrency by plan](https://elevenlabs.io/docs/overview/models); [8] [OpenAI, rate limits](https://developers.openai.com/api/docs/guides/rate-limits); [9] [OpenAI, a small model's limits by tier](https://developers.openai.com/api/docs/models/gpt-5.4-nano); [10] [Gemini, rate limits](https://aistudio.google.com/docs/rate-limits); [11] [OpenRouter, limits](https://openrouter.ai/docs/api/reference/limits).
