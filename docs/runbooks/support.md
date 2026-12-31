# When something technical went wrong in an interview

For recruiters and administrators who help a candidate, and for Hirevion's support. How it is
built: [ADR-0174](../architecture/adr/0174-support-tools.md).

## The candidate needs help now

They choose **Help**, then **Ask for help**. You see a bar on every page. Answer there: the
interview waits meanwhile ([ADR-0116](../architecture/adr/0116-live-help-from-a-person.md)).

## The candidate reported a problem, or writes to you about one

1. Open **Interviews**, the row's menu, **Technical details**. A report's notification leads there too.
2. If they quote a number such as `IV-0042-1`: `IV-0042` is the interview, `1` is its first report.
3. Read the history from top to bottom. Most problems are one of these:

| What you see | What it usually means | What to do |
|---|---|---|
| *System check failed* just before the start | Camera, microphone, screen or network on their computer | Ask them to try another network or computer, and give them a new time. |
| *The connection was lost*, then *The candidate came back* or *The interview stopped early* | Their connection dropped. They can come back once, within two minutes. | If it wasn't their fault, invite them to a new interview. |
| *The AI interviewer was sent for again* | Our service was slow to join | If it happens twice, send the file to Hirevion's support. |
| Recordings: pieces that haven't arrived, or gaps | The upload is behind, or a piece was lost | Pieces still arrive while the app or the page is open on their computer. A gap can't be filled later. |
| *An AI service didn't answer*, several times | A provider had trouble | Give them a new time. Whoever runs the service sees its state on the dashboards ([observability.md](observability.md)). |
| *No sound from the microphone* | Muted, or the wrong microphone | Ask which microphone they used. |

4. Open the report's log if the history doesn't explain it. Each look is written to the audit log.
5. Choose **Mark as solved** when it is dealt with. It is deleted 30 days after it was sent in any case.

None of this says anything about how good the candidate is. Don't use it to decide about them.

## Asking Hirevion's support

1. In **Technical details** choose **Save the file**. It has the history and the logs the candidate
   agreed to pass on. The candidate's name, their message, their answers and scores are not in it.
2. Send it to your contact at Hirevion with the interview's number and what you expected to happen.

Hirevion can't look into your interviews. What isn't in your message, they don't know.

## The candidate can't even sign in

They choose **Help**, then **Report a technical problem**, copy the text and put it in an email to you.
The app keeps its log for a week on their computer, in `app-log.txt` in the app's own folder.

## For Hirevion's developers

- A line in the app's log starts with the time in UTC and the part: `api:` a call the server
  refused, with its code; `page:` an error of the page; `services:` monitoring or gaze; `app: panic`.
- `say!` in `src-tauri/src/app/journal.rs` writes a line. Codes and names of parts only.
- A new kind of history entry appears in the technical history only after it is added to `HAPPENED`
  in `hirevion_core/support/diagnostics.py`, and to the web app's texts (`technical.*`).
- What the candidate agrees to is `help.problem.agree`. When its meaning changes, raise
  `WORDS_VERSION` in `src/help/problem.ts` and `hirevion_core/support/reports.py` together.
