# The desktop app, reviewed brutally

- **Date:** 2026-12-22
- **Asked for by:** the product owner: "review the desktop application brutally, utter brutality", then improve it from the findings.
- **Reviewed:** the candidate's Windows app as it stood after C8-42 (`main` at `9fe8381`), every screen, light and dark, 1920×1080 down to 800×600.
- **How:** the running interface in Chromium with the native side faked. The Windows build itself could not be made on this PC (no C++ build tools).
- **Outcome:** every finding below is fixed in C8-43, unless its row says otherwise. The decision is [ADR-0104](../architecture/adr/0104-spoken-answers-only-and-the-workplace-look.md).

## Verdict

It worked, and it looked like a demo of an AI product, not software a company would put its name on. A nervous person about to be recorded was met by a glowing ball. Decoration was the loudest thing on nearly every screen, while the things a candidate needs (what is recorded, who can help, what happens next) were hidden or missing.

## 1. The look: made by a generator, and it showed

| # | What was wrong | What replaced it |
|---|---|---|
| L1 | **The voice bubble.** A blue-violet sphere with a highlight, a halo and three rings: the stock picture of "AI". It said nothing the words beside it didn't. | Gone. Each voice has a row with its name, its state in words and a four-bar meter that moves with the real sound. |
| L2 | **The logo.** A gradient waveform on a glossy white tile, with "AI INTERVIEW" in capitals. It named a technology, not a company. | A flat "H" and the name Hirevion, with the hiring company beside it. The same mark is the Windows icon. |
| L3 | **Blue-to-violet everywhere.** Three radial glows behind the interview, violet for the candidate, blue for the AI, a gradient between them. The most worn-out palette there is. | White and two greys, with one deep blue that means "press this" or "speaking now". |
| L4 | **Fake sound.** Two decorative waves and a strip of bars along the bottom of the card, drawn whether or not they told the candidate anything. | Gone. Nothing moves unless a real sound moves it. |
| L5 | **Everything was a floating card.** 20 and 22 px corners, glass, a shadow under each, a gap round every one, even round the top bar. The gaps took the space the words needed. | Panes that meet at a hairline, edge to edge. A shadow only under a dialog. |
| L6 | **Everything was a pill.** Buttons, clock, states, badges. When all of it is a pill, nothing says which one can be pressed. | Square 4 px buttons. A state is plain words. |
| L7 | **The font.** The system default at tight tracking, so it looked like no one chose it. | IBM Plex Sans, and Plex Mono for code: drawn for long reading at work. |
| L8 | **The icons.** The outline set that ships with every generated interface, at mixed sizes. | Microsoft's Fluent icons, the ones the candidate's own computer uses. Each sits beside words. |

## 2. The interview screen: half empty, and still hard to read

| # | What was wrong | What replaced it |
|---|---|---|
| S1 | The question floated in the middle of a half-empty card, tied to nothing: not to the orb above, not to the captions below. | The question starts high on the reading side and shares one left edge with both voices. |
| S2 | Four tiny icons with green dots were the only sign that recording worked. The candidate had to know that a face in brackets meant face tracking. | A list in words: Microphone, Screen, Face tracking, Connection, each with its state. |
| S3 | "CONFIDENTIAL • INTERVIEW SESSION" was printed across the candidate's own face. It protected nothing: the recording never carried it. | Gone. Under the picture: "Your camera" and "Recording". |
| S4 | A solid red button, the brightest thing on the screen, invited a nervous person to end their only attempt. | An outlined button. Solid red is kept for the confirmation. |
| S5 | The candidate's own words had no fixed place, so a caption's arrival moved things. | Both voices keep their place and their lines, spoken or not. |
| S6 | The code box looked like a comment field, without line numbers. | Line numbers, a monospaced font, the time for the question, the saved state and Submit in one frame. |

## 3. Broken promises

| # | What was wrong | What replaced it |
|---|---|---|
| P1 | When the voice was lost, the screen said "reconnecting" and never stopped. | It says what happened, tries again by itself, and always has "Try again". If the interview is over, it says so. |
| P2 | When the voice failed, a voice interview turned into a typing test. | Typed answers are gone, everywhere. |
| P3 | A coding question silenced the conversation. What the candidate said while coding was never read by the reviewer. | They explain aloud as they write, and the review reads it with the code. |
| P4 | The app searched the computer for running programs, then asked for consent. | The Terms come first. Nothing is looked at before them. |
| P5 | The Terms opened with a red shield and a threat to end the application. What is recorded hid behind a link. | Neutral rules, then everything recorded, and for how many days, on the page. |
| P6 | Looking up to think for 3 seconds earned a telling-off. | 10 seconds, when the server itself takes note. |

## 4. Nobody to ask

| # | What was wrong | What replaced it |
|---|---|---|
| H1 | No help on any screen. | Help in every bar: what to do when stuck, and the company's own address. |
| H2 | No way back from a forgotten password. | "Forgot your password?" says how to get a new one. |
| H3 | An adjustment could be asked for only by someone refusing the Terms: "Can't agree?" | "Need an adjustment?" on the interview's card, before any step. |
| H4 | The preparation was a stack of folding cards. Opening one could push its own heading under the bar. | The steps stay in a list at the side, and one step has the page. |
| H5 | The end was a tick and "The company will be in touch". Which company? | It thanks the candidate by name, names the job and the company, and says what happens next and that people decide. |
| H6 | A button that couldn't be pressed was a pale version of itself, and still looked pressable. | Plain grey. |

## 5. Found while checking the new screens

Fixed before this was merged:
- A question that fitted scrolled, or had its last line faded, by a fraction of a pixel (seen at 1920×1080).
- "Starts in 71 h 59 min" now says "Starts in 3 days".
- Help told the candidate to reply to an email that is sent from a no-reply address. It now says to contact the person who invited them.

## Still open

- **On Windows itself:** the app has to be built and tried on a real machine: the native window, both cameras, real sound and the new icon.
- **People:** no candidate has used the new screens. Watch two or three do a full interview.
- **The recruiter's web app** still has the waveform mark and its own findings (C8-44).
- **Candidates who can't speak** can't take the interview. The company needs another way for them.

## How the new screens were checked

- The interview in 15 states, at five window sizes from 1920×1080 to 800×600 (1366×768 in both themes, the others in one): no question cut, nothing outside the window, no text under 12 px, no WCAG 2.2 AA failure found by axe.
- Every other screen, light at 1280×800 and dark at 911×512 or 800×600, with the same checks.
- A lost voice, its retries and a spent reconnect, played through in the running interface.
