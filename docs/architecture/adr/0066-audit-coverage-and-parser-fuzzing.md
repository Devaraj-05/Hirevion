# ADR-0066: PRD §97 audit coverage and parser fuzzing

- **Status:** Accepted (D7-1)
- **Date:** 2026-12-02
- **Sub-project:** D7-1 (SP-23: production hardening, security verification)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **PRD §97** lists 16 actions that must be audited. Master plan Appendix A puts the "audit-coverage test in SP-23"; the owning parts already audit each action, but nothing checked the list as a whole, and two actions (`job.jd_uploaded`, `template.updated`) were written without any test reading them back.
- **Master plan §14 SP-23** asks for "parser fuzzing". The parsers that read untrusted input are uploads (type checks, PDF/Word/text extraction, ZIP archives), logos, DPoP proofs from the desktop, ATS settings and base URLs, pagination cursors and CSV cells.
- **No new dependencies** (CLAUDE.md §5): `hypothesis` isn't installed, so the fuzzing uses the standard library's seeded `random`.

## Decision

- **Audit coverage** (`backend/core/tests/test_audit_coverage.py`):
  - a map from each PRD §97 line to the audit actions that record it, compared with the PRD's own list (a new PRD line fails the test until it is mapped);
  - each action must be written by the backend: the action argument of an audit writer (`audit.record`, the identity service's `_record`, `AuditEntry(action=...)`), or, for the interview's own events, the action argument of `lifecycle.record_event`/`transition` (`record_event` appends `interview.<action>` to the chain). A mention in a docstring or another call doesn't count;
  - each action must be named inside a test function that reads the audit log (its rows, `audit_logs`, a helper or the audit-log API); quoted in that test's SQL counts. A mention elsewhere in the module doesn't count.
  - The new assertions use one shared fixture, `audit_count(organization_id, action)`, in `backend/conftest.py`.
  - The interview's §97 items are its events: "Interview created" is `interview.created` and "Invitation sent" is `interview.invited` (and `interview.invitation.resent`). No second, duplicate entry is written.
  - New assertions: `resume.uploaded`, `screening.requested`, `interview.created`, `interview.invited`, `job.jd_uploaded`, `job.jd_applied` and `template.updated` are now read back by API tests.
- **Fuzzing** (`backend/core/tests/test_parser_fuzz.py`, `backend/api/tests/test_parser_fuzz_api.py`):
  - **Mutation fuzzing** of valid seeds (bit flips, inserted noise, cut, repeated and truncated slices) and **structured fuzzing** (random JSON settings, URLs built from hostile pieces, signed DPoP proofs with claims of any type).
  - **Property:** each parser answers or refuses with its own error (`DocumentRejected`, `AdapterError`, `DpopError`, the `invalid-cursor` problem), never another exception, and what it accepts keeps its promise:
    - an upload's type is the one its bytes show;
    - an accepted ATS URL is http(s) with a host, has no credentials, query, fragment, spaces or control characters, and only https unless private hosts are allowed;
    - vendor settings checked again stay the same (they are re-checked at every sync) and serialise as strict JSON;
    - an accepted DPoP proof has the right method, URL, key and a finite `iat` within ±60 s;
    - a CSV cell never starts like a formula.
  - **Repeatable:** a fixed seed in CI; `HV_FUZZ_SEED` and `HV_FUZZ_RUNS` explore further locally, and each failure names its seed and iteration. Each test runs in under a second.
- **Fixed, with regression tests:**
  - `dpop.check_proof` accepted `iat: NaN` (NaN compares false with everything, so the proof never went stale), and an integer too large for a float raised `OverflowError` (a 500). It now requires a finite number and refuses booleans.
  - `dpop` raised `ValueError` (a 500 instead of `401 dpop-invalid`) for an `htu` with a bracketed host or a port that doesn't parse; that is now a refusal.
  - `integrations.net.check_shape` raised `ValueError` (a 500) for the same malformed URLs, and accepted URLs with tabs or newlines (which `urlsplit` drops silently), port 0 or a port out of range. All are now `AdapterError`.

## Consequences

- PRD §97 can't lose an audited action, or gain one, without this test noticing.
- The fuzz tests run with the rest of the suite; a longer exploration is one environment variable away.
- Still open in D7: the load test on the mock profile, the backup/restore drill and runbook, the §96 dashboards and alerts, the §107 golden path on the mock and the §105 checklist status.
