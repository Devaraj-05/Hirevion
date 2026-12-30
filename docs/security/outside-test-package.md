# Hirevion: package for an outside security test

This is what a testing firm needs to quote for, plan and carry out a security test of Hirevion. Nothing in it is secret; keys and passwords are handed over separately.

- **What we tested ourselves:** [internal-test.md](internal-test.md), with every finding and what became of it
- **How we think about threats:** [threat-model.md](threat-model.md), one section for each part of the product

## 1. The product in short

Hirevion is a recruitment platform for companies. It reads resumes against a job, holds a spoken interview led by an AI, watches the interview for signs of cheating, and gives a recruiter an evaluation. A person makes every decision about a candidate.

It holds resumes, contact details, voices, video of faces and screens, and evaluations of people. **A leak between two client companies, or of a candidate's recording, is the worst thing that can happen.**

| Part | Technology | Who uses it |
|---|---|---|
| Recruiter web app and candidate portal | Next.js, one app on two hosts | Recruiters, administrators, candidates |
| API | Python, FastAPI | All parts |
| Interviewer (voice) and camera watcher | Python, LiveKit Agents | Runs on the server |
| Interview app | Windows desktop app (Tauri: Rust and a web view) | Candidates |
| Interview in a browser | The same screens on a page of their own | Candidates on Mac, Linux or ChromeOS |
| Second camera | A web page on the candidate's phone | Candidates |
| Code runner | Containers without a network | Runs candidates' code |
| Data | PostgreSQL, Redis-compatible store, blob storage | The services |

**Outside services:** an AI provider, Deepgram and ElevenLabs for speech, an email provider, optionally a text message provider, and the client's own applicant tracking system, sign-in service and webhook address.

## 2. Where the trust boundaries are

1. **Between client companies.** All of them share one database. PostgreSQL's row-level security separates them on every table, and the services use a role that can't switch it off ([ADR-0009](../architecture/adr/0009-tenancy-and-data-foundations.md)).
2. **Between roles in one company.** Each route names the permission it needs. Recruiters can be limited to a team's jobs or their own ([ADR-0014](../architecture/adr/0014-organizations-and-access.md)).
3. **Between candidates and recruiters.** They use different hosts, cookies and tokens. A candidate's tokens are bound to a key on their own device ([ADR-0018](../architecture/adr/0018-desktop-device-keys-and-tokens.md), [ADR-0021](../architecture/adr/0021-candidate-desktop-auth.md)).
4. **Between a candidate's computer and the server.** The computer isn't trusted. The server decides what is allowed and records what it can't verify ([ADR-0115](../architecture/adr/0115-the-server-checks-the-app.md)).
5. **Between what people write and the AI.** Resumes, spoken answers and code are data, never instructions ([ADR-0030](../architecture/adr/0030-interview-engine.md), [ADR-0031](../architecture/adr/0031-evaluation-and-governance.md)).
6. **Between a stranger's code and everything else** ([ADR-0141](../architecture/adr/0141-candidates-code-is-run-in-a-sandbox.md)).
7. **Between us and addresses that clients type in,** for webhooks, sign-in services and tracking systems ([ADR-0127](../architecture/adr/0127-outgoing-webhooks.md), [ADR-0129](../architecture/adr/0129-connection-tests-and-current-ats-apis.md)).

## 3. Scope

**In scope**

- The web app on both hosts, the careers pages and the API with all its routes. The API describes itself in `packages/api-client/openapi.json`.
- Sign-in: password, two-step codes, passkeys, OpenID Connect, SAML, SCIM and API keys.
- The Windows app: its installer, updater, stored secrets, links that open it, and its bridge between web view and Rust.
- The browser interview, the phone's camera page, and the tokens for the media server.
- The code runner, tried from inside a coding answer.
- Prompt injection through resumes, job descriptions, spoken answers, code and candidates' questions.
- The cloud setup in `infra/`, read as code, or in the test subscription once it exists.

**Out of scope**

- The outside services themselves. Please don't attack them through us.
- Denial of service by volume. A single request that costs far too much is in scope.
- Tricking our staff, and physical access.
- Real candidates' data. The test copy holds made-up people only.

**What we most want answered**

1. Can one company see, change or infer anything of another?
2. Can a candidate reach another candidate's interview, recording or evaluation, or their own evaluation before it is released?
3. Can a candidate change their own score, by what they say, write, upload or send?
4. Can code in an answer leave the sandbox, or see another candidate's code?
5. Can a recording, resume or ID photo be opened without a permission and a trace in the audit log?
6. Can someone take over an account through sign-in, reset links, invitations or a client's sign-in service?

## 4. A copy to test on

Use a copy of your own, never a client's. It needs a Windows 11 PC with 16 GB of memory, Docker Desktop, Python with `uv`, Node with `pnpm`, and Rust for building the desktop app.

```bash
git config core.hooksPath .githooks
uv sync && pnpm install
uv run hv init-env                  # makes .env with fresh local secrets
uv run hv up                        # database, storage, mail, media server, virus scanner
uv run hv hosts && uv run hv trust-ca
uv run hv migrate && uv run hv storage-init
uv run hv seed-identity --second    # two companies with one person per role
uv run hv api                       # in one terminal
pnpm --filter @hirevion/recruitment-platform dev   # in another
```

Every email lands in a local mailbox at `https://mail.hirevion.localhost`. The AI and speech services need keys of their own; we give the firm test keys with a spending limit. The full guide is [local-dev.md](../runbooks/local-dev.md).

**Accounts.** All use the password in `HV_SEED_PASSWORD`, in the `.env` that `init-env` made.

| Company | Accounts |
|---|---|
| Acme Talent (dev) | `org-admin@`, `recruiter@`, `hiring-manager@` and `interviewer@acme.example.test` |
| Globex Hiring (dev) | the same four names `@globex.example.test` |
| The platform itself | `super@hirevion.example.test` |

- Administrators need a two-step code: `uv run hv totp org-admin@acme.example.test`.
- `uv run hv test-interview` makes a candidate with an interview and prints how to sign in.
- `uv run hv interview-sim --persona strong` holds a whole interview by itself, so that there is something to attack.
- `uv run hv reset-limits` clears the limits on sign-in attempts. `uv run hv audit-tail` shows the audit log.

## 5. Rules

- **When:** the dates and hours agreed in writing. Tell us before anything that may stop the copy for others.
- **Where:** only the copy and addresses named in the agreement.
- **Data:** if real personal data turns up, stop there, don't copy it, and tell us the same day.
- **Serious findings:** report anything of high or critical severity by phone or encrypted mail within one working day, without waiting for the report.
- **Traces:** list the accounts, files and changes you made, and remove them.
- **Afterwards:** delete our code, keys and data within 30 days and confirm it in writing.

**Contact:** `[name, phone and encrypted mail of the person responsible: to be filled in by the owner]`

## 6. What we want to receive

- A summary of one page that a client may read.
- Each finding with its severity (CVSS 4.0), where it is, steps to repeat it, its effect in this product, and what to do.
- A list of what was tested and what wasn't, against OWASP ASVS 5.0 level 2, the OWASP API Security Top 10, and the OWASP Top 10 for LLM applications.
- One retest of the fixed findings within 90 days, and a letter that says what was tested, when, and the result after the retest.

## 7. Risks we know and accept

A finding that only repeats one of these isn't news. A way around the control beside it is.

| Risk | Why it is accepted, and what limits it |
|---|---|
| A changed desktop app can lie about the candidate's computer | No software on someone else's computer can prevent it. The server checks the app's fingerprint and shows a doubt to the recruiter (ADR-0115). |
| The browser interview sees less than the desktop app | Stated to the recruiter, who has to allow it for each interview (ADR-0164). |
| A good fake ID passes a person's eye | The photos are compared by a person, not by software (ADR-0162). |
| The interviewer's AI may be talked into an odd sentence | It can't change a score, a status or its own rules. What it says is checked before it is spoken (ADR-0030). |
| The installer isn't signed with a public certificate yet | The certificate has to be bought first. The build refuses to release without one (ADR-0163). |
| ElevenLabs keeps what it processes, except on an enterprise plan | Needs an agreement before real candidates, or the other voice (ADR-0113). |

Each section of the [threat model](threat-model.md) lists its own remaining risks.

## 8. Answers for a client's security questionnaire

These are true on 23 December 2026. Check them again before sending them to a client.

| Question | Answer |
|---|---|
| Do you hold a certificate (ISO 27001, SOC 2)? | No. |
| Has an outside firm tested the product? | Not yet. This package is for the first test. |
| Is the product in use with real candidates? | No. |
| Where is data kept? | Planned for Azure, Central India. The setup is written as code and not yet running. |
| Is data encrypted on the way? | Yes, TLS everywhere outside the local network of the services. |
| Is data encrypted where it is stored? | By the storage provider. Interview ID photos, clients' secrets, candidates' protected details and backups are encrypted again by us, with separate keys. |
| How are clients kept apart? | By row-level security in the database, checked by automated tests on every table and every route. |
| Which ways to sign in are there? | Password with a two-step code, passkeys, OpenID Connect, SAML. Administrators must use a second step. |
| Can accounts be managed from our directory? | Yes, through SCIM 2.0. |
| How long does a session last? | 30 minutes without activity, 12 hours at most. |
| Is there an audit log? | Yes. Entries are chained, so a change or a gap shows. Administrators can read and export it. |
| How are passwords kept? | As Argon2id hashes, and new ones are checked against known leaks. |
| How long is data kept? | Set by each client for each kind of data, and deleted automatically. Transcripts and evaluations are kept until the candidate or the client asks for their deletion. |
| Can a person's data be exported and deleted? | Yes, both, with a record of it. |
| Is client data used to train AI? | No, by us. The agreements with the AI and speech providers have to be concluded before real use. |
| Does software decide about people? | No. It recommends; a person decides, and can see the reasons. |
| Are backups tested? | Yes. Each day's backup is restored automatically and compared. |
| How are weaknesses in libraries found? | By scanners before each release: code, dependencies, licences, container images and secrets. |
| Is there a way to report a weakness? | `[security address: to be filled in by the owner]` |

## 9. Text for asking for a quote

> We are looking for a security test of a recruitment platform before its first use with real candidates. It consists of a web app with about 500 API routes, a Windows desktop app (Tauri), a browser version of the interview, a phone page and a sandbox that runs candidates' code. Interviews are led by an AI, so prompt injection is part of the test.
>
> We would like a grey-box test with source code and accounts for every role in two companies, against OWASP ASVS 5.0 level 2, the OWASP API Security Top 10 and the OWASP Top 10 for LLM applications. All data in the test copy is made up.
>
> Please send us:
>
> 1. the number of days you suggest for each part, and the price, with one retest;
> 2. who would carry out the test, with their experience in multi-tenant web apps, Windows apps and AI products;
> 3. an anonymised example report;
> 4. whether you are empanelled by CERT-In;
> 5. your earliest start, and how long the report takes;
> 6. your confidentiality and liability terms.
>
> The full scope, the architecture, the rules and our own test results are attached.
