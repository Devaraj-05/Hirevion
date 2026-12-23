# ADR-0128: Consent is asked for each purpose, and is as easy to take back as to give

- **Status:** Accepted (C9, audit items Q149 and Q165); amends ADR-0022 (the portal's requests) and replaces the single checkbox of 2026-11-15
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: the candidate ticked one "I agree to the Terms and Conditions" box, and the server stored it as ten separate consents. The policies had no version, so nobody could say which text a candidate had read.

## Context

- India's Digital Personal Data Protection Act 2023 asks for consent that is free, specific, informed, unconditional and unambiguous, limited to the data the purpose needs, and as easy to withdraw as to give (s. 6). The 2025 Rules add an itemised notice that can be understood by itself (rule 3). [docs/legal/consent-and-dpdp.md](../../legal/consent-and-dpdp.md) lists what applies when, and what a lawyer has to answer.
- PRD §83 lists ten things an interview may collect. The AI's scoring of the answers wasn't on the list, though it is what a candidate is most likely to object to.
- Some things an interview can't do without: it can't be held without a microphone. Others are a convenience: the transcript is enough to assess somebody, and the voice recording only lets a person listen again.
- A separate box for each of eleven items would be ticked without reading.

## Decision

1. **Three purposes, eleven items.** Holding and assessing the interview (microphone, transcript, code, AI scoring), checking that it is fair (camera, checks of the computer, what was noticed), and keeping recordings for the reviewers (screen, camera). The candidate agrees to each purpose by itself. Every item is named, with what it is for. No box is ticked in advance.
2. **What the interview doesn't need is the candidate's own choice, with its own box.** The voice recording is optional unless the organisation decides otherwise, and so is the phone camera where the interview says "optional". An organisation can make the screen and camera recordings optional too (`recording.optional`).
3. **A "no" is carried out, not just stored.** It changes that interview's own policy before it starts, so the recorder, the server, the assembly and the proctoring all read the same answer. The desktop never starts a refused recorder. Nothing is scored lower for it; the recruiter sees that the candidate said no.
4. **Every policy has versions.** `docs/policies/versions.json` lists them with a fingerprint of each text and says what changed; a test fails when a text changes without a new version. Earlier texts stay readable in the portal. A consent keeps the version of each policy and the words that were shown.
5. **A change that matters is asked again.** If a policy changed materially between the answer and the start, `POST /start` refuses with `consents-missing`, and the desktop shows the terms again.
6. **Taking it back is one step in the portal, "Your consent".**
   - Before the interview, an optional item is switched off. A needed one means that the interview can't start until the candidate agrees again.
   - After the interview, recordings and their still pictures are deleted at once, unless a legal hold applies. The AI doesn't evaluate the interview again. Everything else opens a request that a person of the organisation answers.
   - While the interview runs, the candidate ends it first.
7. **Each answer and each withdrawal goes into the audit log's hash chain,** and is a row that is never changed.

## Consequences

- Old consents are kept as `combined`: one box for everything. They can be taken back item by item.
- The transcript, the scores and the profile have no automatic end date. The policies said they had one; they now say what the product does. Adding one is a decision for the owner.
- The policy texts are drafts until a lawyer has read them. The product shows them as drafts.
- Requests of the kind `consent_withdrawal` are now opened by the withdrawal itself. The portal's request form no longer offers the kind, because it made taking consent back something to ask for.

## Alternatives considered

- **Eleven boxes.** More specific on paper. In practice people tick a long list without reading it, and most items make no sense without the others of their purpose.
- **One box and a link.** What there was. It is neither specific nor, for the recordings, free.
- **Relying on "purposes of employment" (s. 7(i)) instead of consent.** The section speaks of employment; whether it covers applicants is for a lawyer. Recordings and AI scoring would need a clear answer first.
- **Deleting everything at once on withdrawal.** An application somebody is deciding on would vanish without anybody knowing. A person answers for what isn't a recording.
