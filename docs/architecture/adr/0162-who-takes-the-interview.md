# ADR-0162: Who takes the interview: photos that a person compares

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 124
- **Wire format:** [interview-session.md](../../api/contracts/interview-session.md), "Who takes the interview"

## Context

- Nothing showed that the person who took an interview was the person who applied. A stand-in is a common fraud in remote interviews.
- A photo of a face and of an ID is sensitive. Software that compares faces makes a biometric template, is wrong more often for some groups than for others, and would decide about a person. We don't want any of it.
- **Aadhaar has rules of its own.** UIDAI's [do's and don'ts for offline verification](https://www.uidai.gov.in/images/DosandDon_ts_for_Offline_Verification_Seeking_entities.pdf) (circular of October 2022) ask to offer other IDs, to refuse nobody who doesn't show an Aadhaar card, not to take the card as proof of identity without checking its signed QR code, and not to collect or store the number; in a stored copy it must be masked so that nobody can get it back. The [Sharing of Information Regulations](https://www.uidai.gov.in/images/The_Aadhaar_Sharing_of_information_regulation_2016.pdf) (5 and 6) add purpose, consent, encryption and no longer than needed.

## Decision

- **A person compares; software never does.** There is no face matching, no template and no score, and the notice, the settings and the evaluation page say so. A test lists the only modules that may read the pictures or the outcome; scoring, reports, agents and AI calls aren't among them.
- **Off until the organisation chooses it:** off, a photo, or a photo and an ID (Settings → Proctoring). An interview keeps the choice it was scheduled with. It can't be switched on without the encryption key.
- **Two consents of their own,** `identity_photo` and `identity_document`, both optional. Saying no, or one button in the app ("Show who I am another way"), lets the interview start; the evaluation page then tells the team to make sure another way, and that this says nothing about the candidate.
- **The server holds the start** until the photos are there, refused, or the other way is chosen, so a changed app can't leave them out.
- **The app checks light, sharpness, glare and that one face is there,** on the candidate's computer. It says what to do and lets them take the photo again. After two tries they may send a photo the checks don't like: a camera, a skin tone or a head covering must not keep anybody out.
- **The number is covered before the photo leaves the computer.** The candidate draws boxes over it, by pointer or keyboard, and they are painted into the picture. Nothing reads the ID. An Aadhaar card isn't offered unless the organisation allows it, is then last in the list, and the server refuses it uncovered.
- **Three stills** from the camera that is on anyway: near the start, in the middle, near the end (renewed every five minutes in the second half, so an interview that ends early has one).
- **The outcome is a note:** same person, not sure or different person, with how and why. It changes no score, no status and no message. It can be recorded again; the audit log keeps each one.
- **Encrypted twice.** The pictures go through the API, never by a storage link, are stripped of what a camera writes beside them (place, time, device), and are sealed with AES-256-GCM under `HV_IDENTITY_PHOTOS_KEY` before they are stored. The storage's own encryption comes on top.
- **Kept for days.** They go 7 days after the comparison (the organisation may choose 1 to 30), 30 days after the interview if nobody compared them, and at once when the consent is taken back. A legal hold keeps them. What the person recorded stays.
- **Every look is in the audit log.** The page opens the pictures only when asked, which also keeps a face away from the scores.

## Consequences

- An app from before this can't take the photos, so an interview that asks for them doesn't start in it. Raise the lowest accepted app version (ADR-0115) before switching it on.
- The notice changed (`NOTICE_VERSION` 2026-12-24) and so did the privacy and retention policies: candidates who agreed before are asked again.
- The limits for sharpness and glare are starting values, measured on made-up pictures. They need a look with real webcams and cards.
- A person can be wrong too, and a good fake ID passes. This finds the ordinary stand-in; it isn't identity verification as banks do it.
- A copy of the person's data (a subject access request) has the check's records but not the pictures; the candidate can ask for them while they exist.
- Losing or changing the key makes the kept pictures unreadable. They live for weeks at most.
