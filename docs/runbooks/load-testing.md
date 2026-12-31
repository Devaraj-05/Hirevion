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
- **Measured again after the pauses were fixed.** The same day `hv load-resumes` found that Python's garbage collection stopped a process for 0.2 to 0.3 s about every twenty seconds (ADR-0132). Without those pauses all twelve steps gave the same figures within the usual spread, so the candidate's page and the dashboard are slow because of their queries.
- **This PC is the limit from two workers on.** The load generator, Postgres and the API share eight processors. A production server with its own database has to be measured by itself.

## Measuring further

- **The database pool:** each process uses SQLAlchemy's default (5 connections, 10 more on demand, closed when returned). At 10 users, a pool of 20 reached about 35 requests/s, against about 32 with the default, so the pool isn't the limit on this PC. Size it in the cloud plan, against a real database server.
- **Live interviews:** the voice agents' capacity is measured with the interview simulator (`uv run hv interview-sim`), and `max_sessions` limits each agent (`interview_session/agent_load.py`).

## Interviews at once

`uv run hv load-interviews` answers "how many interviews can run at once, and what does each one need?" (audit Q154). It starts its own stack on free ports (containers `hv-audit-load-*`, the API, the background worker that sends an interviewer again to whoever waits for one, and the agents), makes the interviews, plays the candidates, checks every number and removes everything again, also after an error or Ctrl+C. It never calls a real AI or speech vendor and costs nothing. There are two kinds of run, and every result says in its first line which one it is. **Never compare or add up numbers of the two kinds.**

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
- The notes and logs of the last run stay in `.ci-local/load-interviews`: what each interviewer said and took as an answer, what each candidate saw and said, and the transcripts. A failed check is read from there.

**On Windows the interviews of a worker are threads of one process; on Linux, in production, each has a process of its own.** So the memory an interview needs is higher in production, and a worker there isn't held back by Python's one core at a time. Measure memory once more in staging.

### Results on the development PC (2026-12-31)

**Conversation only: 10, 25 and 50 at once, every check passed.** Each candidate answered for three minutes, one in five lost the connection and came back.

| | 10 at once | 25 at once | 50 at once |
|---|---:|---:|---:|
| Finished, with a goodbye | 10 | 25 | 50 |
| Answers: whole / lost, cut or doubled | 138 / 0 | 345 / 0 | 690 / 0 |
| Next question decided: half within / 95% within | 2.1 / 3.7 s | 2.1 / 3.6 s | 2.1 / 3.3 s |
| Database connections, at most | 21 | 37 | 65 |
| Database commits a second | 15 | 25 | 42 |
| PostgreSQL | 0.03 cores, 166 MB | 0.06 cores, 252 MB | 0.11 cores, 373 MB |
| Valkey | 0.01 cores, 5 MB | 0.02 cores, 7 MB | 0.03 cores, 9 MB |
| The background worker, which scores what is finished | 0.06 cores | 0.07 cores | 0.10 cores |
| The whole PC | 23% busy | 28% busy | 39% busy |

The reply time doesn't grow with the number, so neither the database nor Valkey is a limit here. Most of the 2.1 seconds are the usual delays of a recogniser and an AI, which the test plays.

**With sound: this PC holds two interviews well, and is full at four.** More would measure the PC and not the product. Much of the work is Windows carrying the sound's packets into Docker's virtual machine and back: with three interviews the kernel alone took 57% of the processors. A Linux server doesn't have that work.

| | 2 at once | 4 at once |
|---|---:|---:|
| Finished, with a goodbye | 2 | 4 |
| First sound after an answer: half within / 95% within (limit 2.5 s) | 0.94 / 1.86 s | 1.28 / 3.21 s |
| Answers: whole / with words missing | 25 / 0 | 21 / 3 |
| Questions with a gap in the voice | 1 of 20 (0.4 s) | 11 of 15 (0.5 s at most) |
| Each interview, in the agent | 0.37 cores, 35 MB | 0.53 cores, 30 MB |
| LiveKit | 0.14 cores, 44 MB | 0.26 cores, 52 MB |
| The whole PC | 53% busy, 95% at most | **93% busy** |
| Checks | all but the gap in the voice | the times and the sound failed, because the PC was full |

**Not measured: 10, 25 and 50 with sound.** They need machines like production's. In staging: `uv run hv load-interviews --interviews 10,25,50` on a Linux machine with Docker, before the first large customer. The made-up candidates need as much as the agents: about 0.9 cores for each interview, so 10, 25 and 50 want some 10, 24 and 48 cores.

The runs found, and we fixed on the same day:

- an agent of ten places got only seven interviews (below, "Places, not processors");
- the end of a long answer was left out when its last transcript was slow (ADR-0113);
- and three mistakes of the test itself: a stand-in recogniser that cut sentences in the middle, candidates who answered before it was their turn, and no background worker, without which nobody sends an interviewer again.

## How large must it be?

What to have running for a number of interviews at the same time. "As measured" comes from the runs above: the processor from two interviews with sound, the connections from 50 interviews without. Everything else is a setting of ours or a vendor's published number, each with its source below the tables; nothing here has been tried on the cloud's machines yet.

| Interviews at once | 10 | 25 | 50 | 100 | 200 |
|---|---:|---:|---:|---:|---:|
| Interview agent workers of 10 places, one of them spare | 2 | 4 | 6 | 11 | 21 |
| Processor for them, as reserved (3 cores each) | 6 | 12 | 18 | 33 | 63 |
| Processor for them, as measured (0.4 cores an interview) | 4 | 10 | 20 | 40 | 80 |
| Memory for them, as reserved (4 GB each) | 8 GB | 16 GB | 24 GB | 44 GB | 84 GB |
| Memory for them, as measured | not yet: on Windows the interviews share one process, on Linux each has its own | | | | |
| Vision agents, if every interview has a third eye (4 places each) | 3 | 7 | 13 | 25 | 50 |
| Processor for them (0.4 cores an interview, [ADR-0043](../architecture/adr/0043-third-eye-vision-agent.md)) | 4 | 10 | 20 | 40 | 80 |
| LiveKit's recorder: cores it sets aside for the sound | 10 | 25 | 50 | 100 | 200 |
| … and for the third eye's picture as well | 20 | 50 | 100 | 200 | 400 |
| LiveKit servers of 4 cores, for safety never fewer than two | 2 | 2 | 2 | 3 | 5 |
| LiveKit's processor, as measured (0.07 cores an interview) | 1 | 2 | 4 | 7 | 14 |
| Database connections at the very most (15 an interview, 15 for each API and worker process) | 210 | 435 | 810 | 1,575 | 3,090 |
| Database connections, as measured (about 1.1 an interview, and 10; 100 and 200 are calculated) | 21 | 37 | 65 | 120 | 230 |
| Azure database that allows them | D4ds_v5 | D4ds_v5 | D4ds_v5 | D4ds_v5 | D8ds_v5 |

What to know about it:

- **Places, not processors, are what runs out.** A worker takes 10 interviews (`HV_AGENT_MAX_SESSIONS`) and refuses the next. Until 2026-12-31 it got only 7 of them: LiveKit's server offers nothing to a worker above 70% load, and ours reported the share of its places. A full worker now reports 65% (`interview_session/agent_load.py`); the vision agents' places had the same fault. LiveKit's own rule is 10 to 25 conversations on 4 cores and 8 GB [1].
- **Production starts with 20 places and grows to 60** (`infra/k8s/base/agents.yaml`: 2 to 6 workers). It grows when the workers use more than half of the 3 cores each reserves. At the measured 0.4 cores an interview that is about 4 interviews on each worker, long before the places run out. Ten interviews use about 4 cores, one more than a worker reserves: production's agent machines have 8, for one interview agent and one vision agent (4 places, 1.6 cores).
- **The recorder may be the first limit.** LiveKit's recorder counts one core for each sound recording and one for each picture track, and refuses what no longer fits in 80% of its processors [2, 3]. Production runs two recorders and nothing adds more. On 8-core machines that is about 12 interviews with sound alone, or 6 with a third eye. The audio-only cost can be set lower (`sdk_audio_room_composite_cpu_cost`; LiveKit's example says 0.5). Measure it, then set it, or add recorders.
- **A local PostgreSQL allows 100 connections** by default, Azure's D4ds_v5 1,718 and D8ds_v5 3,437, 15 of which are Azure's own [4]. Each interview has a connection pool of its own (5, and up to 10 more while busy).
- **LiveKit itself is hardly the limit:** its own test had 10 speakers and 3,000 listeners on 16 cores at 80% [5], and ours took 0.07 cores an interview. Two servers are for when one fails.

**The vendors' limits on simultaneous use**, read on their own pages on 30 December 2026. Check them again, and the account's own numbers, before a large customer:

| Vendor, and what we use it for | One interview needs | Smallest plan's limit | Larger plans | Enough for |
|---|---|---|---|---|
| Deepgram Nova-3, live hearing [6] | 1 connection the whole time | Pay as you go: 150 | Growth: 225 (150 for Europe, Australia and India); Enterprise: from 300 | 100; ask for Enterprise before 150 |
| ElevenLabs Flash, the voice [7] | 1 only while sound is being made | Free 4, Starter 6, Creator 10 | Pro 20, Scale and Business 30, Enterprise more. Above it, requests wait in a queue | as many interviews as the limit, for certain: never more than one each at 2 and at 4 at once. How seldom they coincide depends on how fast the vendor makes the sound; look at the account's own graph |
| Deepgram Aura-2, the backup voice [6] | 1 while it speaks, only when ElevenLabs fails | 45 | Growth: 60 (45 for Europe, Australia and India); Enterprise: from 100 | 45, as above |
| ElevenLabs live hearing, the backup [7] | 1 the whole time, only when Deepgram fails | Free 6, Starter 9, Creator 15 | Pro 30, Scale and Business 45, Enterprise more | 45. **If Deepgram fails, more interviews than that lose their hearing** |
| OpenAI, the answers' analysis and follow-ups [8, 9] | 2 to 4 calls a minute | Build ($5 paid in): 5,000 calls and 2 million tokens a minute | Launch ($100): 10,000 and 10 million; Grow ($500): 30,000 and 180 million | 200 (800 calls a minute at most). No limit on calls at the same time is published |
| Gemini, where a route uses it [10] | the same | calls and tokens a minute and calls a day, by model and tier | the account's own page shows them | look it up for the account |
| OpenRouter, where a route uses it [11] | the same | Models marked `:free`: 20 calls a minute | Paid models: no limit of its own, but a cap on the money of calls under way | paid models only |

Sources, all read on 2026-12-30: [1] [LiveKit, self-hosted agents](https://docs.livekit.io/deploy/custom/deployments/); [2] [LiveKit Egress, `cpu_cost`](https://github.com/livekit/egress/blob/main/README.md); [3] [LiveKit Egress, the 80%](https://github.com/livekit/egress/blob/main/pkg/config/service.go); [4] [Azure Database for PostgreSQL, limits](https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/concepts-limits); [5] [LiveKit benchmark](https://docs.livekit.io/home/self-hosting/benchmark/); [6] [Deepgram, rate limits](https://developers.deepgram.com/reference/api-rate-limits); [7] [ElevenLabs, concurrency by plan](https://elevenlabs.io/docs/overview/models); [8] [OpenAI, rate limits](https://developers.openai.com/api/docs/guides/rate-limits); [9] [OpenAI, a small model's limits by tier](https://developers.openai.com/api/docs/models/gpt-5.4-nano); [10] [Gemini, rate limits](https://aistudio.google.com/docs/rate-limits); [11] [OpenRouter, limits](https://openrouter.ai/docs/api/reference/limits).
