# D7-6 Support tools (SP-23, PRD Phase 11)

**Why:** master plan §14 SP-23 asks for session diagnostics, a desktop log-bundle upload with the
candidate's consent, and a support flow. Nothing of it was built, and nobody had postponed it.

**Done when:**
1. A candidate can report a technical problem from the desktop app and from the browser version.
   They see the exact text that would be sent, agree to it, and get a reference to quote.
2. The people who may manage the interview are told, and see the report with its log.
3. The same people see one technical history of the interview: checks, connection, recording,
   phone camera, AI services, help. It holds no answer, no score, no name and no proctoring event.
4. That history can be saved as a file for Hirevion's support, with nothing in it that names the
   candidate.
5. Before signing in, the same text can be copied into an email.

**Rules**
- What is sent is what was shown: the page sends the text it displayed. The app removes personal
  data before showing it, and the server does so again.
- A report belongs to its interview: export, erasure and legal holds cover it (ADR-0056).
- A report goes 30 days after it was sent, unless a legal hold keeps it.
- It is support, not part of the interview: nothing here reaches a score, a report or proctoring.
- Hirevion's own staff see no organisation's data. The organisation sends the file if it wants to.

**Steps**
1. `problem_reports` (migration 0069) and its model.
2. `hirevion_core.support.reports`: send, list, read the log, close; retention; notification.
3. `hirevion_core.support.diagnostics`: the technical history from what is already stored.
4. API: the candidate's route (interview token) and the team's (`interviews.manage`), registered in
   the authorisation matrix and the tenant sweep; the API client regenerated.
5. Web app: "Technical details" on an interview, the reports in it, the file; the notification.
6. Desktop: a bounded local log with personal data removed, and the form in the help panel.
7. The browser version: the same form, with its own log.
8. ADR-0174, a runbook for support, STATUS and PENDING_TASKS.
