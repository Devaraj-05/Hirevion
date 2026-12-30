# Accessibility

Hirevion holds itself to WCAG 2.2, levels A and AA (PRD §94). The checks below run on every page. No rule is switched off.

## The automatic checks

| Part | Command | What it opens |
|---|---|---|
| Web app and candidate portal, with nothing in them | `cd recruitment-platform && pnpm playwright test e2e/pages.spec.ts` | Every page on disk, light and dark, and at 320 px wide (400 % zoom). A page missing from the list fails the first test. |
| Web app with real records | the API running, then `HV_E2E_API=1 pnpm playwright test e2e/auth/accessibility.spec.ts` | Every page and tab of a recruiter, an organisation admin and a super admin, light and dark, at 200 % and 400 % zoom; every dialog, opened and closed with the keyboard |
| Candidate desktop app | `cd ai-interviewer-desktop && pnpm e2e:pages` | Every screen with its states, every step before the interview, every state of the interview, light and dark, in the smallest window and at 200 % of it |
| Phone page | `cd third-eye && pnpm e2e --grep accessible` | The guide, filming, no network, no code, an old code; as an iPhone, a Pixel and Firefox for Android |

Each check uses axe-core for the rules a program can judge, and our own checks for these:

- nothing has to be scrolled sideways;
- a dialog keeps the keyboard, closes with Escape, and gives the focus back;
- sign-in works without a mouse;
- the code editor lets the keyboard out (Escape, then Tab);
- a dropped connection is said to a screen reader.

A program finds about a third to a half of the real problems. A person has to find the rest.

## The check by a person, with a screen reader (about 40 minutes)

Do it before each major release. You need Windows, [NVDA](https://www.nvaccess.org/) (free) and headphones. Turn the monitor off for part 2 if you can.

**1. Recruiter, in the browser**

1. Start NVDA, open the sign-in page and sign in with the keyboard only.
2. Press `H` through the Jobs page. The headings should tell you what is on the page.
3. Open a job. Go through the ranking table with `Ctrl+Alt+arrow keys`. Each cell should be read with its column's name.
4. Open a candidate. The score, the reasons and the quotes should make sense when only heard.
5. Reject somebody, then cancel. The dialog's title should be read when it opens, and you should be back on the button when it closes.

**2. Candidate, in the desktop app**

1. Sign in, then listen to the Terms. Each thing recorded, and each checkbox, should be read with what it is for.
2. Go through the camera, sound and system checks. Each result should be read by itself, without you looking for it.
3. Start the interview. The question should be read once when it changes, and never over the interviewer's voice in a way that hides it.
4. In the coding question, type a line, leave the editor with Escape and Tab, and submit.
5. Turn the Wi-Fi off for ten seconds. You should hear that the connection dropped and that it is back.
6. End the interview.

**3. Write down**

For each problem: the page, what you did, what you heard, and what you expected. A step you couldn't finish without sight blocks the release.

## Known limits

- The eye check asks the candidate to look at five points on the screen. A person who can't do that asks for an adjustment (`relaxed_gaze`) before the interview, or skips it with the button on the same step.
- The phone's place is found by its picture. The page describes it in words as well, but a blind candidate may need somebody's help. The adjustment `third_eye_waiver` removes this step.
- The recordings of interviews have a transcript, not captions in the video.
