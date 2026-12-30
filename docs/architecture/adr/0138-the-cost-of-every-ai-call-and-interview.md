# ADR-0138: The cost of every AI call, and of each interview

- **Status:** Accepted; amends ADR-0058
- **Date:** 2026-12-23
- **Sub-project:** SP-22 (C9 audit, Q159 and Q161)

## Context

The audit found two gaps. Some calls had no price, so they were free as far as a budget could see: NVIDIA's models, and any model somebody configured without adding it to the price file. And the budget looked only at calls that passed through `Recorder.call`, not at the speech of an interview, which is most of an interview's cost. Nobody could say what one interview costs (PRD §74, §101).

## Decision

**Every call gets a cost, and says what the cost is based on.** `ai_invocations` keeps `cost_basis` with each cost:

| Basis | Meaning |
|---|---|
| `list` | the vendor's own published price |
| `estimate` | somebody else's price for the same model. NVIDIA publishes none, so its models carry OpenRouter's |
| `set` | this deployment's own price, from its invoices (`HV_AI_PRICES`) |
| `unpriced` | no price is known. The cost stays empty, and `assumed_usd` holds what the call would cost at the dearest rates in the book |

- `price_version` says which price list was used. The file's `version` changes with every price; own prices add a short hash of themselves.
- **An unpriced call is never free.** It counts against the budget with its assumed cost, is named on the AI settings page, turns Platform → Health yellow, and raises an alert (`hv_ai_unpriced_total`).
- A test fails when a model that this repository's configuration can choose has no price.

**The budget counts everything in the month**: calls, embeddings, page reading, evaluation, and the interview's hearing and voice by the minute and character.

- Reaching it stops new AI work with a message that says so. It **never stops a running interview**: the calls and the speech of a live conversation skip the check and are still counted. An interview that ran over the budget is a small loss; a candidate cut off in the middle isn't.
- The organisation's administrators get an email at 50%, at their own share (80% unless they chose another) and at 100%. Each is sent once a month for one budget. A raised budget can warn again.

**An interview's cost is calculated from what it used**, in eight parts:

| Part | Measured | Priced by |
|---|---|---|
| Questions, conversation, evaluation | tokens of the calls that name the interview | the model's price |
| Voice | characters spoken | the speech vendor's price |
| Hearing | minutes heard | the speech vendor's price |
| Call | minutes in the call | estimate: LiveKit Cloud's price for the same minutes; we run LiveKit ourselves |
| Recording | recorded minutes | estimate: as above |
| Storage | the files' size × the months each is kept by the retention rules | estimate: Azure Blob Storage, Central India |

- A worker writes it to `interview_costs` when the interview ends, and again for two days while late evaluations come in. The row stays after retention has deleted the files, so an average doesn't change afterwards.
- Administrators see it on the interview's evaluation page, as an average per job and month in Analytics, and in a CSV file. The file names the interview and the job, never the candidate. It needs `admin.usage.view`.
- Costs are kept in US dollars. An organisation may choose its currency with a rate and the rate's date; both are shown beside every amount. The rate is typed by an administrator: no outside service is asked.

Resume screening isn't part of an interview's cost. It happens for people who are never interviewed, and is on the AI settings page.

## Consequences

- An amount is as good as its price. The parts marked as estimates need the owner's invoices: put the real prices into `HV_AI_PRICES`. A vendor's free credits aren't taken off.
- Costs are never recalculated when a price changes: each keeps the version it was made with.
- The live calls skip the budget check, so an organisation can pass its budget by the interviews already running.
- `docs/evals/2026-12-23-interview-cost.md` works one interview through.
