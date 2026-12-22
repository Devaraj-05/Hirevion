# ADR-0115: The server asks the app what it is, and compares what it says with what arrives

- **Status:** Accepted (C9, audit item Q127); amends ADR-0018 and ADR-0021
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: the proctoring checks run in the desktop app on the candidate's computer, and nothing told the server whether that app was ours or a changed copy that reports that all is well.

## Context

- The app signs its requests with a key that belongs to the device (ADR-0018). That proves which computer is speaking, not which program.
- The server already watches three things without the app's word: LiveKit's view of the camera and microphone, recordings that stop arriving, and missing heartbeats or event numbers.
- Nothing that runs on somebody else's computer can prove what it is. Windows has no service a small vendor can use to attest a running desktop program to its server. So a check can make cheating harder and leave a trace; it can't make it impossible.

## Decision

### What the app is

1. **The server asks and the app answers.** The server gives a number that is good once, for three minutes, for one interview and one device key. The app signs, with the device's key: that number, its version, the SHA-256 of its own program file, what Windows says of that file's signature, whether a debugger is attached, which WebView2 override variables were set at launch (names only), and the computer's own clock.
2. **It is asked before the interview, at Start, and every ten minutes during it.** During the interview the number comes with a heartbeat's answer.
3. **The server compares the fingerprint with the release registry.** The super admin registers the SHA-256 of each release's installed program file (`hv release-fingerprint`). A published release's fingerprint is final.

   | Answer | Means |
   |---|---|
   | `verified` | a published release, with the fingerprint registered for it |
   | `outdated` | older than its channel allows |
   | `unknown_build` | a version that isn't published, or has no registered fingerprint |
   | `altered` | a known version with another fingerprint, or a broken Windows signature |
   | `unanswered` | asked during the interview, and no answer within two minutes |

4. **A production server begins an interview only with `verified`.** No setting weakens that. Development and test servers record the answer and begin anyway, because developers run their own builds. `HV_APP_CHECK` chooses for the servers in between.
5. **The candidate is told before the steps, not after them.** An outdated app leads to the update page. A copy that isn't verified leads to a page that says to install the app again from the invitation, and who to write to.
6. **A begun interview is never ended over this.** Nor is a rejoin refused. What was found is kept for a person.

### What the app says

7. **The server compares the app's story with what arrives** (`proctoring/crosscheck.py`), and raises each finding once an interview:
   - the app says it numbered more events than it ever sent, and never sends them when asked;
   - the camera recording holds the same segment twice (a camera never delivers the same ten seconds twice);
   - the app says it checks the open programs, and never sent the list;
   - more displays are connected than are recorded;
   - the program file changed between two answers.
8. **The phone camera that never shows the candidate is a finding.** Until now "left view" needed the candidate to have been seen first, so a phone facing a wall raised nothing. After a minute of readable pictures without anybody in them, the vision agent reports it.
9. **The recruiter reads it in words.** The Proctoring tab and the report say whether the app was the one we released, how often it was asked and what stood out, and each finding is called by what was found. The page says that a very skilled person could still fool the check.

## Consequences

- **A changed copy of the app is noticed, and a production server doesn't begin with it.** Somebody who writes a new program that knows the right fingerprint and the whole protocol can still lie about itself. They would also have to make up a process list, a screen recording, camera segments and event numbers that agree with each other and with what LiveKit and the phone show.
- **A release without a fingerprint can't begin an interview in production.** Registering it is part of publishing (runbook, "Publish a development release"). The registry page marks a release that has none.
- An app from before this decision never answers. During an interview that is recorded once as `unanswered`; in production it can't begin, so the channel's oldest allowed version must be raised first.
- The recorder lists the displays when it starts. A display plugged in later is therefore reported as not recorded, which is true.
- The check reads the program file once per launch (tens of milliseconds) and adds one small request every ten minutes.

## Alternatives considered

- **Attestation by the TPM.** It can prove which boot chain and key a computer has, not which program is asking, and many candidates' computers would fail it.
- **A kernel driver that guards the app,** as games use. It needs Microsoft's signing programme, runs with full rights on a candidate's own computer, and isn't something to ask of a job applicant.
- **Ending the interview when the check fails.** A false alarm would cost a candidate the job. People decide.
