# Policies (drafts)

> **Draft for legal review.** These texts describe how Hirevion handles data as built. They aren't legal advice and mustn't be published to candidates until counsel for each customer organisation (the data controller) and for Hirevion (its processor) has reviewed them.

PRD §83 asks for six documents. The candidate portal (SP-07b) and the desktop app (SP-08) link to them, and the interview notice (SP-09) itemises what each interview collects.

The texts are written for candidates: plain words, no internal references.

| Document | What it covers |
|---|---|
| [Privacy policy](privacy.md) | Who is responsible, what is collected and why, the AI's role, sharing, transfers, rights |
| [Recording policy](recording.md) | Screen, camera, audio and third-eye recording: when, where it's kept, who can watch |
| [Proctoring policy](proctoring.md) | The integrity signals collected, what they never decide, review and appeals |
| [Data retention policy](data-retention.md) | How long each kind of data is kept, and who sets it |
| [Data deletion process](deletion.md) | How a candidate asks for deletion, what happens, and what's kept |
| [Support and grievance contacts](support.md) | Where to ask for help, raise a concern or exercise a right |

**Conventions:**
- "The organisation" is the employer using Hirevion to hire; it decides why and how candidates' data is used (the data controller, or *data fiduciary* under India's Digital Personal Data Protection Act, 2023).
- "Hirevion" is the platform provider processing data on the organisation's behalf (the processor).
- Retention periods quoted are the product's defaults (PRD §84); each organisation may set its own (SP-22), and its own notice then applies.
- **Versions:** `versions.json` lists each policy's versions, newest first, with what changed and whether the change is `material` (it matters to what candidates agreed to). To change a text: copy the current file to `archive/<its version>/`, edit it, give it a new version line, and add the version with its `sha256`. A test fails when a text changes without a new version.
- **Asking again:** the interview records the versions the candidate was shown. A material change after that means they are asked again before the interview starts; any other change doesn't ask anyone again.
- The interview's own notice has its own version (`NOTICE_VERSION` in `hirevion_core.interview_session.briefing`).
