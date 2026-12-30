# ADR-0137: The analytics are kept for a minute, and never shared with somebody who sees less

- **Status:** Accepted
- **Date:** 2026-12-30
- **Sub-project:** C9 (audit completion), question 153; adds to [ADR-0067](0067-load-testing-and-performance-budgets.md)
- **Request:** the product owner, 2026-12-22: "first complete all the 68 partially implemented".

## Context

- The analytics page counts about twenty figures from the whole organisation's data each time somebody opens it. It was the slowest page in the load test of 2026-12-02, and the first to miss its budget.
- The figures depend on who reads them: a recruiter may be limited to their own jobs or teams, a reviewer sees only their interviews, and some people see no candidates or no proctoring.
- People expect a change they have just made to be in the figures.

## Decision

- **A copy is kept in Valkey for 60 seconds**, as the finished answer, for the analytics page and for "Do the scores match what happened?".
- **The key holds everything the figures depend on:** the organisation, what the reader may see, their scope and teams, every filter, and the minutes used for the time saved. People who see the whole organisation share a copy. Anybody with a limit has their own. The permission and the scope are read from the database for every request, also when a copy is given.
- **A change made by a person shows at once.** The key also holds the number of the last entry in the organisation's audit log that isn't about looking at something (viewed, exported, downloaded, searched, opened, signing in) and isn't a note: no figure counts notes, and people write them all day (2026-12-31, found by the load test). Every change of a person writes such an entry in the same transaction, so nothing else has to remember to clear the cache. The number is read before the figures are counted: a change in between makes the copy stale, not wrong.
- **What the workers do by themselves shows within a minute:** a screening or an evaluation that ends, a proctoring event.
- **The page says when the figures were counted** (`counted_at`).
- **Without Valkey the figures are counted each time,** as before.
- **An export is always counted fresh.** It is audited and may be kept as evidence.

## Consequences

- A busy organisation, where somebody changes something every few seconds, gains less. The queries have to be good enough by themselves; [the load-testing runbook](../../runbooks/load-testing.md) has the measurements.
- The copies hold names of recruiters and titles of jobs for a minute, in the store that also holds sessions.

## Alternatives

- **Clearing the cache where data changes.** About fifty places would have to remember it, and a forgotten one shows wrong figures without anybody noticing.
- **Materialised views.** They can't follow the reader's scope or the filters, and refreshing one works through all organisations.
- **A longer life.** Five minutes would save little more, because most of the gain comes from several people and page changes within the same minute.
