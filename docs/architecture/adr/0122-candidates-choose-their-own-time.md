# ADR-0122: Candidates choose their own time, and interviews go into calendars

- **Status:** Accepted (C9, audit items Q109 and Q40); adds to 0020, 0022 and 0082
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: "Can a candidate book their own interview time?" and "Do interviews get into calendars?" Neither was possible: a recruiter set one window for everyone, and the email said it in words.

## Context

- An interview has a window: the candidate starts at any moment of it. The interviewer is software, so a window needs nobody's diary, and for most jobs it stays the simplest offer.
- Some companies want fixed times: to have a person at hand for live help, to spread the load, or because their candidates expect an appointment.
- Everything that already works with the window (reminders, expiry, late starts, reports) should work for a chosen time too, without a second set of rules.

## Decision

1. **When scheduling, a recruiter picks one of two:** one window for everyone, as before, or times to choose from. The second makes a *booking page* for that job: days, hours and people per time, shown as the times they come to before anyone gets them, with single times to leave out or add.
2. **A chosen time becomes the interview's window.** Until then the window is how long the candidate may still choose, and the interview can't be started: the desktop app says "Choose your time first" and where. Nothing else had to learn about bookings.
3. **A place is a row that can exist once.** Whoever wants a time waits for that time's row and takes a free seat number; `(slot_id, seat)` is unique, and so is the interview, so the database refuses a double place even if a later change forgets to wait. When eight people press the same button, as many get in as there are places and the rest are told and shown what is left (tested with one and three places).
4. **The candidate can move their time or give it up** until a set moment before it (two hours unless changed). After that they ask the company, as before. Moving takes the new place and frees the old one in one transaction, so nobody ends up with neither.
5. **"None of these suits me" is an answer.** The recruiter sees it with the candidate's own words, adds a time, and those who said it get an email about the new one.
6. **A recruiter can take back only a free time.** To move somebody they reschedule that interview, which writes to the candidate and frees the place.
7. **Times are shown in the reader's time zone,** which the candidate can change. Hours are written down by the clock of the offer's zone, so 10:00 stays 10:00 when the clocks change.
8. **A calendar entry is a file and two links.** Emails about a known time carry an `.ics` file with a fixed identity and a rising sequence number, so a move replaces the entry and a cancellation removes it. Google and Outlook links and the same file are on the candidate's page and in the recruiter's list. A window of more than a day is entered as free time, not as busy for days.
9. **No access to anybody's calendar.** Reading a recruiter's Google or Microsoft diary needs an app registration, wide permissions and a review by each vendor, for an interview at which no recruiter has to be present.

## Consequences

- Recruiters see on the job's Interviews tab how the times fill up, who still has to choose and who can't.
- A candidate who never chooses is reminded like anyone else, and the interview expires when no time is left.
- An entry a candidate added by a link or by hand isn't moved or removed by us; only entries made from the emailed file follow a change. The email says the new time in words in any case.
- Since [ADR-0152](0152-a-notification-centre.md) the calendar entry is also a form of the message itself, in reminders too, so Gmail and Outlook show it as an invitation.
- Calendar programs differ in how they show an attached file. The file follows RFC 5545 and 5546 and is tested as text; it has not been opened in real Outlook and Google accounts yet.
- An ATS can't offer times through the public API yet; it still sets a window.

## Alternatives considered

- **A calendar service (Calendly, Cal.com):** candidate data at one more vendor, and a second place where an interview's time lives.
- **Counting free places in a column:** needs a lock around every booking to be right, and is wrong the moment one path forgets it.
- **One private link per time in the email:** mail scanners open every link, which would book times nobody chose.
