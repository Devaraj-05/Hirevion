# ADR-0174: A candidate reports a technical problem with the app's log, and the team sees an interview's technical history

- **Status:** Accepted (D7-6); completes SP-23 and PRD Phase 11 ("Support tooling")
- **Date:** 2027-01-01
- **Sub-project:** SP-23 (production hardening)

## Context

- Master plan §14 SP-23 asks for session diagnostics, a desktop log-bundle upload with the candidate's consent, and a support flow. None of it existed. ADR-0069 names it as the missing way to learn of crashes outside an interview.
- Live help (ADR-0116) is for a candidate who needs somebody now. It doesn't say afterwards what broke: the app's messages went to a console that nobody sees.
- What happened in an interview was stored in nine places (history, system checks, connections, recording, phone, AI calls, …), and nobody without access to the database could put them in order.
- A log can hold more about a person than they expect, and the candidate depends on the company that receives it. They have to be able to say no without any disadvantage.

## Decision

1. **The app keeps a small log on the candidate's own computer.** Codes and names of parts with the time in UTC, never what somebody said, typed or was asked. Every line passes the crash reports' scrubbing before it is written. The desktop app keeps the last 120 KB in a file in its own folder (`app-log.txt`), through a crash and for a week; the browser version keeps 60 KB in its own database. Nothing is sent by itself.
2. **"Report a technical problem" in the Help window shows exactly what would be sent.** The page displays the log, the app's version and the system, the candidate ticks one box and sends. The text that goes out is the text on the screen. The report records which version of the words they agreed to (`WORDS_VERSION`). They get a reference to quote (`IV-0042-1`) and the day it is deleted.
3. **The server cleans it again** and keeps the last 200,000 characters. An interview keeps 20 reports, five in ten minutes.
4. **The interview's hiring team reads it** (`interviews.manage`, their own interviews), told by the notification centre and one email that doesn't quote the candidate. Each look at a log is audited.
5. **"Technical details" is one history of the interview:** checks, connections, the interviewer's arrival, recording and its gaps, phone, AI services' speed and failures, help, reports. It is put together on request from what is stored anyway. An explicit list says which entries belong in it; a new kind stays out until somebody adds it. There is no answer, question, score, proctoring event or adjustment in it.
6. **It can be saved as a file for Hirevion's support:** the history and the logs the candidate agreed to pass on, without their name and without what they wrote. The organisation decides whether to send it. Hirevion's own staff can't open an organisation's interviews. Saving it is audited like a look at the logs.
7. **Before signing in** nobody knows which company a report is for. There the same text is shown to be copied into an email.
8. **A report is kept 30 days,** unless a legal hold keeps it. It belongs to its interview, so export and erasure cover it (ADR-0056).

## Consequences

- It never counts against the candidate: no score, report or proctoring rule reads it, and the form says so.
- A crash outside an interview becomes known only if the candidate reports it. That is the price of asking first. GlitchTip still gets crashes without any personal data where a build has a DSN (ADR-0027).
- What scrubbing doesn't recognise stays in the text. That is why the candidate sees it first.
- The table is `problem_reports` (migration 0069).

## Alternatives considered

- **Sending the log by itself after a crash.** Quicker for us, and exactly what the plan's "consented" rules out.
- **A zip file the candidate downloads and mails.** Nobody can read what is in it, and it can't be tied to an interview or deleted after 30 days. Before signing in, the text to copy does the same job in the open.
- **Remote access for Hirevion's staff.** It would open every organisation's interviews to people the candidate never heard of.
- **A ticket system.** The hiring team is the candidate's contact, and it has the interview in front of it. A file is enough for the few cases that need Hirevion.
