# ADR-0152: A notification centre

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), questions 115 and 108
- **Request:** the product owner, 2026-12-22: every audit item is to be finished. It reverses the decision of October 2026 not to build notifications.

## Context

- What a recruiter must know was spread over pages. Only a candidate asking for help was shown everywhere ([ADR-0116](0116-live-help-from-a-person.md)), and a few things sent an email each.
- [ADR-0127](0127-outgoing-webhooks.md) already announces sixteen events in the transaction of each change.

## Decision

### Who is told

- **Fifteen kinds,** each with the permissions that may know of it (`notifications/kinds.py`).
- **Only people who may see the thing are told:** by permission and by scope, when it happens and again whenever the list, the count or an email is made. Who loses a job loses what they were told about it.
- **The people of the job are told,** its recruiter, its hiring manager and the interview's reviewers. Where there is nobody, up to three administrators are. Whoever did something isn't told of it.

### What is kept

- **Ids, a count and a few harmless words.** Names are read when the list is. A candidate who is erased takes their notifications along.
- **Repeats are counted while the first is unread:** "12 resumes screened", one row per person, kind and subject. A unique index holds that when two workers write at once.
- **30 days once read, 90 days at the most,** removed by the retention sweep. Anyone can delete theirs earlier.
- **Telling never undoes the change.** It is written in the change's transaction behind a savepoint; a failure is logged.

### How

- **In the app, by email at once, in one daily summary, or not at all,** chosen per kind. Without a choice, what waits for a person is emailed at once, what can wait comes in the summary, and mere news stays in the app.
- **Quiet hours** (21:00 to 08:00 unless changed) hold emails back, in the person's own time zone or the organisation's. A candidate asking for help, no time that suits, a stopped connection, the AI budget and a sign-in from a new device don't wait.
- **An email waits two minutes,** so that what happens together arrives together; more of the same comes after an hour at the earliest; what was read meanwhile is left out.
- **The five emails that existed** (help, no time suits, webhook stopped, a failing integration, budget) keep their own words and now follow the person's choice.
- **The bell asks every 30 seconds,** marked as a background read, so an unattended browser is still signed out. Nothing pops up over the page. Only live help interrupts.
- **A decision that waits** is mentioned three days after the interview and then once a week. A data request is mentioned once, ten days before its 30 days are over.
- **A new device** is a browser and system the person hasn't used lately, without versions. The first sign-in isn't one.

### The calendar entry in interview emails (question 108)

- **Every interview email carries one:** invitation, change, reminder, booking and cancellation, with one UID and a growing sequence, so each replaces the last.
- **It is a third form of the message** (`text/calendar` with its method, inside `multipart/alternative`) **and a file.** Gmail and Outlook show the first with their own buttons ([MS-STANOICAL](https://learn.microsoft.com/en-us/openspecs/exchange_standards/ms-stanoical/9d214cb7-ca3e-4dbf-8bb8-6ca47a83ce82)); others open the file. This changes the form described in [ADR-0122](0122-candidates-choose-their-own-time.md).
- **It says what the candidate needs** and links to their page.

### For candidates

- **They see their news too,** on the portal's first page: invitations, new times, reminders, emails from the team, answers to their requests and calls for help, a released report. Each line is read from what happened itself, for sixty days; only until when they looked is stored. It never says what was decided or answered.

## Consequences

- A grouped notification points at the latest of its things. If that candidate is erased, the group goes too.
- Polling is a small query per open window every 30 seconds, answered by a partial index. A push connection would be faster and needs a new server part; live help has its own faster poll.
- The entry follows RFC 5545 and 5546 and is read by a strict parser in the tests. It hasn't been opened in real Gmail and Outlook accounts yet.
