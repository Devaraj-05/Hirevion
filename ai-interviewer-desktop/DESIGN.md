---
name: Hirevion Candidate App
description: A calm, light desktop app for taking a timed, recorded AI voice interview.
colors:
  ink: "#1d1d1f"
  surface: "#ffffff"
  surface-muted: "#eef1f7"
  surface-sunken: "#e7eaf2"
  hairline: "#e0e4ee"
  field-stroke: "#c7c7cc"
  muted-ink: "#63636a"
  interviewer-blue: "#0068d6"
  interviewer-blue-hover: "#0058b8"
  blue-wash: "#e6f1fd"
  blue-wash-ink: "#004a99"
  brand-from: "#2f8bff"
  brand-to: "#8b5cf6"
  stage-ground: "#f3f5fb"
  stage-glow-blue: "rgb(110 150 255 / 0.22)"
  stage-glow-violet: "rgb(170 140 255 / 0.16)"
  card-glass: "rgb(255 255 255 / 0.86)"
  card-edge: "rgb(120 130 170 / 0.16)"
  card-rule: "rgb(120 130 170 / 0.12)"
  pill-grey: "#eef1f7"
  heading-ink: "#14183a"
  ai-ink: "#1d5bd8"
  ai-tint: "#edf3ff"
  ai-edge: "#dce7ff"
  you-ink: "#6a3de0"
  you-tint: "#f4eeff"
  you-edge: "#e8ddff"
  wave-violet: "rgb(150 140 255 / 0.1)"
  wave-blue: "rgb(120 165 255 / 0.1)"
  orb-highlight: "#9bf0ff"
  orb-interviewer: "#2c6bff"
  orb-interviewer-edge: "#8d4dff"
  orb-candidate: "#8b5cff"
  orb-candidate-edge: "#4c2fc0"
  success: "#1b7438"
  success-wash: "#e7f6ec"
  warning: "#8a5300"
  warning-wash: "#fff4dc"
  danger: "#b3261e"
  danger-wash: "#fdecea"
  end-red: "#c9241c"
  camera-black: "#10121a"
  dark-ink: "#f5f5f7"
  dark-surface: "#171922"
  dark-surface-muted: "#20232e"
  dark-hairline: "#2a2e3b"
  dark-muted-ink: "#a4a9b8"
  dark-interviewer-blue: "#409cff"
  dark-blue-wash: "#0c2743"
  dark-brand-from: "#4d9bff"
  dark-brand-to: "#a07bff"
  dark-stage-ground: "#0c0e15"
  dark-card-glass: "rgb(23 25 34 / 0.88)"
  dark-pill-grey: "#232633"
  dark-heading-ink: "#f2f3f8"
  dark-ai-ink: "#8fb4ff"
  dark-you-ink: "#bba6ff"
typography:
  display:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 600
    lineHeight: 1.375
    letterSpacing: "-0.02em"
  card-title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.15rem"
    fontWeight: 600
    letterSpacing: "-0.01em"
  bar-title:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 400
  body:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  question:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.35rem"
    fontWeight: 500
    lineHeight: 1.45
    letterSpacing: "-0.01em"
  question-work:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 400
    lineHeight: 1.55
  caption:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.05rem"
    fontWeight: 400
    lineHeight: 1.4
  speaker:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "0.85rem"
    fontWeight: 600
  label:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "0.85rem"
    fontWeight: 600
  clock:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.35rem"
    fontWeight: 600
    letterSpacing: "-0.01em"
    fontFeature: "tnum"
  wordmark:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "1.35rem"
    fontWeight: 700
    letterSpacing: "0.01em"
  watermark:
    fontFamily: "Segoe UI Variable Text, Segoe UI, system-ui, -apple-system, sans-serif"
    fontSize: "0.7rem"
    fontWeight: 600
    letterSpacing: "0.03em"
rounded:
  chip: "8px"
  field: "12px"
  inset: "14px"
  tile: "16px"
  pane: "20px"
  card: "22px"
  pill: "9999px"
spacing:
  hair: "6px"
  xs: "0.5rem"
  sm: "0.9rem"
  md: "1rem"
  gutter: "1.1rem"
  lg: "1.25rem"
  xl: "2rem"
components:
  button-primary:
    backgroundColor: "{colors.interviewer-blue}"
    textColor: "{colors.surface}"
    rounded: "{rounded.pill}"
    height: "2.5rem"
    padding: "0 1.25rem"
  button-primary-hover:
    backgroundColor: "{colors.interviewer-blue-hover}"
  button-primary-stage:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.stage-ground}"
    rounded: "{rounded.pill}"
    height: "2.5rem"
    padding: "0 1.25rem"
  button-secondary:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    height: "2.5rem"
    padding: "0 1.25rem"
  button-quiet:
    textColor: "{colors.interviewer-blue}"
    rounded: "{rounded.pill}"
    height: "2.5rem"
    padding: "0 1.25rem"
  button-end-interview:
    backgroundColor: "{colors.end-red}"
    textColor: "{colors.surface}"
    rounded: "{rounded.pill}"
    height: "2.9rem"
    padding: "0 1.4rem"
  step:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.pane}"
  stage-card:
    backgroundColor: "{colors.card-glass}"
    rounded: "{rounded.card}"
  stage-card-header:
    textColor: "{colors.heading-ink}"
    typography: "{typography.card-title}"
    height: "4rem"
    padding: "0.85rem 1.25rem"
  top-bar:
    backgroundColor: "{colors.card-glass}"
    textColor: "{colors.heading-ink}"
    rounded: "{rounded.card}"
    height: "4.75rem"
    padding: "0 1.25rem"
  brand-tile:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.inset}"
    size: "2.9rem"
  card-pill:
    backgroundColor: "{colors.pill-grey}"
    textColor: "{colors.muted-ink}"
    rounded: "{rounded.pill}"
    height: "2rem"
    padding: "0 0.9rem"
  clock-pill:
    backgroundColor: "{colors.pill-grey}"
    textColor: "{colors.heading-ink}"
    typography: "{typography.clock}"
    rounded: "{rounded.pill}"
    height: "2.9rem"
    padding: "0 1.1rem"
  orb-state-pill:
    backgroundColor: "{colors.ai-tint}"
    textColor: "{colors.ai-ink}"
    rounded: "{rounded.pill}"
    height: "2.2rem"
    padding: "0 1rem"
  orb-state-pill-candidate:
    backgroundColor: "{colors.you-tint}"
    textColor: "{colors.you-ink}"
  orb-state-pill-quiet:
    backgroundColor: "{colors.pill-grey}"
    textColor: "{colors.muted-ink}"
  question-pane:
    textColor: "{colors.heading-ink}"
    typography: "{typography.question}"
    padding: "1.2rem 1.6rem 1rem"
  problem-chip:
    backgroundColor: "{colors.warning-wash}"
    textColor: "{colors.warning}"
    rounded: "{rounded.pill}"
    height: "2.9rem"
    padding: "0 1.1rem"
  field:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.field}"
    height: "2.75rem"
    padding: "0 0.875rem"
  status-pill:
    backgroundColor: "{colors.success-wash}"
    textColor: "{colors.success}"
    rounded: "{rounded.pill}"
    height: "1.75rem"
    padding: "0 0.75rem"
  notice:
    backgroundColor: "{colors.warning-wash}"
    textColor: "{colors.warning}"
    rounded: "{rounded.tile}"
    padding: "0.75rem 1rem"
  camera-frame:
    backgroundColor: "{colors.camera-black}"
    rounded: "{rounded.inset}"
  camera-watermark:
    backgroundColor: "{colors.camera-black}"
    textColor: "{colors.surface}"
    typography: "{typography.watermark}"
    rounded: "{rounded.chip}"
    padding: "0.35rem 0.6rem"
---


# Design System: Hirevion Candidate App

## Overview

**Creative North Star: "The Quiet Stage"**

The candidate app is a calm room in which the question is the interface. Every screen stands on one cool ground lit by faint blue and violet glows, and everything floats on it as a translucent white card, the bar included. Colour is spent on meaning: blue for the AI Interviewer, violet for the candidate, one brand gradient for the mark, solid red only for ending, and green, amber and red for live state.

The interview is question first (owner, 2026-12-18; ADR-0104). The current question is pinned in full, the largest text on the screen, until the next one. The interviewer is a small vivid sphere of light under it, moving with the real sound, with the live captions beneath. When room runs short the sphere shrinks; the question never loses a word.

The system stays Apple-inspired in its restraint (the owner's binding direction): the system font, soft radii, solid pill buttons that press in at once, soft shadows, and motion on a single long-tail ease that settles rather than bounces. The window never scrolls; a screen's own content does when it must.

It refuses the video-call default: no grid of faces, no bar of round icon buttons. Every problem is said in words, with what to do about it.

**Key Characteristics:**
- One ground and one card everywhere: 22px translucent cards, a floating bar, heading ink.
- The question first, the interviewer second, the candidate's own cameras last.
- Blue is the interviewer, violet the candidate, the gradient the mark; nothing is colour for decoration.
- Solid buttons: ink on the stage, blue everywhere else, red for ending.
- Problems in words, in every layout.
- Light and dark themes from one token set; every system preference is honoured.

## Colors

Cool greys and heading ink, two speaker hues, one blue-to-violet brand gradient and one destructive red, each kept to its job. The tokens live in `src/styles.css`.

### Primary
- **Interviewer Blue** (`interviewer-blue`): the primary button and links on every screen but the interview, and every focus ring. Dark theme: `dark-interviewer-blue`, with dark text on it.
- **Blue Wash / Blue Wash Ink** (`blue-wash`, `blue-wash-ink`): accent status pills and a quiet button's hover.
- **AI Blue** (`ai-ink`, `ai-tint`, `ai-edge`): the AI Interviewer's voice on the stage: its name over its captions, and the orb's state pill while it speaks.

### Secondary
- **Candidate Violet** (`you-ink`, `you-tint`, `you-edge`): the candidate's own voice and nothing else: their name and captions, and the orb's state pill while they speak.

### Tertiary
- **Brand Gradient** (`brand-from` into `brand-to`): the emblem on its white tile and the bars of the voice strip.
- **Orb Light** (`orb-highlight`, `orb-interviewer`, `orb-interviewer-edge`, `orb-candidate`, `orb-candidate-edge`): the stops of the orb's radial gradients only. The interviewer's orb runs cyan to blue to violet; the candidate's runs pale lilac to violet to deep indigo.
- **End Red** (`end-red`): the one solid red, flat, on End Interview and its confirmation.

### Neutral
- **Stage Ground** (`stage-ground`, with `stage-glow-blue` and `stage-glow-violet`): the ground of every screen, washed by three soft radial glows.
- **Card Glass** (`card-glass`, `card-edge`, `card-rule`): cards, panels and bars, their 1px edge, and the rule under a card header and under the pinned question. Turns solid `surface` under reduced transparency.
- **Pill Grey** (`pill-grey`): the clock pill, a card's pill, quiet orb states.
- **Heading Ink** (`heading-ink`): titles, the question, the interviewer's captions.
- **Surface White** (`surface`): preparation steps, fields, the brand tile, the typed-answer pane, the lists of apps to close.
- **Muted Surface / Sunken Surface** (`surface-muted`, `surface-sunken`): inset blocks in the preparation steps, neutral pills.
- **Hairline** (`hairline`) edges steps and lists. **Field Stroke** (`field-stroke`) edges inputs.
- **Ink / Muted Ink** (`ink`, `muted-ink`): text and secondary text. Ink also fills the stage's action buttons.
- **Camera Black** (`camera-black`): behind camera feeds and their empty states.
- **Status** (`success`, `warning`, `danger` with their washes): status dots and words, notices, the problem chip, the clock at low and critical time.

### Named Rules
**The Two Voices Rule.** AI Blue is the interviewer, Candidate Violet is the candidate. The violet tokens never mark a button, a link, a focus ring or a status.

**The Gradient Is the Mark Rule.** Blue into violet belongs to the emblem, the orb and the voice strip. It never fills a button, a card or text.

**The Solid Button Rule.** A button is one flat colour. Inside the interview stage the primary is ink, so blue keeps meaning "the interviewer"; elsewhere it is Interviewer Blue. Every button's text meets AA on its fill in both themes.

**The One Red Rule.** End Interview is the only solid red on any screen. Danger text and washes say a problem; solid red says "this ends it".

**The Words Too Rule.** A problem is always written, never only drawn. In the bar one chip in words takes the status icons' place; under the bar a notice says what it means and what to do. A check's result is written beside its dot. A part that works or is starting may show its icon with a dot or a ring; its full state is in its tooltip and accessible name.

## Typography

**Font:** Segoe UI Variable Text (with Segoe UI, system-ui, -apple-system, sans-serif) for everything; figures use tabular numerals; code and the text boxes for it use the monospace stack.

**Character:** One native Windows face at a 15px root, set quietly: headings tightened to -0.02em and balanced, weight doing the hierarchy rather than size. On the stage the question outranks everything.

### Hierarchy
- **Display** (600, 2rem): the page heading on the interviews list and the preparation screen.
- **Headline** (600, 1.75rem, 1.25): a screen title with its one line of lead (max 60ch).
- **Question** (500, 1.35rem, 1.45, -0.01em, heading ink, max 62ch): the pinned question while talking. Over a console or notes pad it is 1.1rem at 400, 1.55 line height, max 70ch.
- **Card Title** (600, 1.15rem, -0.01em): a stage card's name, one truncated line beside its lucide icon.
- **Title** (600, 1.1rem): preparation step headings and interview cards.
- **Bar Title** (400, 1.1rem; the candidate's name at 600): the top bar's line, truncated; 0.95rem below 1024px.
- **Caption** (400, 1.05rem, 1.4, max 60ch; the candidate's at 1rem): the live captions, under the **Speaker** name (600, 0.85rem) in the speaker's colour.
- **Body** (400, 1rem, 1.5): prose and leads; 0.92rem inside the preparation steps.
- **Label** (600, 0.85rem, muted ink): "Current question". State pills use 0.8 to 0.95rem.
- **Clock** (600, 1.35rem, tabular): the countdown in its pill.
- **Wordmark** (700, 1.35rem, uppercase): "AI INTERVIEW" beside the emblem; visually hidden below 1280px on the stage. **Watermark** (600, 0.7rem, uppercase): on the camera picture.

### Named Rules
**The Figures Hold Still Rule.** Time and codes use tabular numerals so a ticking clock never shifts its neighbours.

**The Mark Owns the Caps Rule.** Uppercase belongs to the wordmark and the confidential watermark. Everything else, the speakers' names included, is sentence or title case.

## Layout

The window is a fixed frame that never scrolls. The interview stage is three rows: the floating top bar (4.75rem tall, inset 1.25rem), the notices (no height when there are none), and the cards, with 1.1rem gaps and 1.1rem 1.25rem 1.25rem padding.

**Talking** (`1.25fr 0.85fr`): the interviewer's card on the left, one card per camera on the right. The interviewer's card stacks, top to bottom: the pinned question over a card rule, the orb and its state pill, the live captions, the typed-answer pane in text mode, the voice strip and the waves.

**A design question** (`1.4fr 1fr 0.8fr`): the notes pad's card, the interviewer, the cameras. **A coding question** (`1.55fr 0.8fr`): the console's card on the left; on the right the interviewer, small, over the cameras. In both the question is pinned at the top of the work's card (at most 34vh) and only the work scrolls under it. The work's card slides in 16px from the left over 420ms.

**When room runs short**, things give way in this order:
1. The orb: `clamp(3.5rem, 11vh, 8rem)`, and 3.25rem beside its state pill, without its outer rings or the voice strip, when the question passes 240 characters, an answer box is open or a workspace is.
2. The voice strip and the waves, on windows up to 700px tall.
3. The question's block, which scrolls, down to 7.5rem. Its words are never cut.

Breakpoints: at 1279px the bar and grid tighten to 0.9rem and the wordmark is visually hidden. At 1023px the stage scrolls; the question's card keeps the window's height, and in both question layouts the work is on the left with the interviewer over the cameras on the right. At 767px everything is one column. The window's minimum is 800 by 600.

The other screens are one centred column (64rem at most) under the lighter bar, with the preparation page's Start bar floating at the bottom.

## Elevation & Depth

Translucent cards with a soft, blue-tinted shadow float over the glowing ground. There is no backdrop blur on the stage (it re-blurred every camera frame); only the preparation page's Start bar blurs what scrolls under it. Under reduced transparency cards and bars turn solid.

### Shadow Vocabulary
- **Card** (`0 1px 2px rgb(30 40 90 / 0.04), 0 20px 44px -24px rgb(60 70 140 / 0.22)`): every card, panel and bar.
- **Tile** (`0 1px 2px rgb(30 40 90 / 0.06), 0 6px 14px -8px rgb(60 70 140 / 0.3)`): the brand tile.
- **Orb Glow** (a 3px inner white rim, a soft inner light, a 7px lilac halo, and `0 20px 50px -12px rgb(90 80 255 / 0.5)`): the orb only.
- **Rest** (`0 1px 2px rgb(0 0 0 / 0.04)`): secondary buttons.
- **Lift** (`0 1px 2px rgb(0 0 0 / 0.04), 0 12px 32px rgb(0 0 0 / 0.07)`): the open preparation step and the Start bar.

Primary buttons and End Interview are flat.

### Named Rules
**The Floating Card Rule.** Everything sits on a 22px card with the Card shadow, the bars included; there is no edge-to-edge chrome.

**The Real Sound Rule.** The orb, its rings and the voice strip scale only with the measured audio level; nothing pulses on a timer when nobody speaks. The one timed motion is the light travelling round the first ring (2.6s) while thinking, connecting or reconnecting, and the orb desaturates while not connected.

## Shapes

Soft corners that tighten as elements get smaller: 22px for cards, panels and the stage's bar; 20px for preparation steps, the lighter bar and dialogs; 16px for notices, the typed-answer pane and inset blocks; 14px for camera frames and the brand tile; 12px for fields and lists; 8px for the watermark chip; full pills for buttons, state pills, the clock, the problem chip and dots. The emblem is five rounded bars on a 24-unit grid with a dot over the centre bar. Two soft waves run along the bottom of the work's card and the interviewer's. Icons are lucide, at 1.75 to 2 stroke.

## Components

### Buttons
Solid pills that press in at once (`src/ui/kit.tsx`).
- **Shape:** full pill, 2.5rem tall (3rem large), medium weight.
- **Primary:** Interviewer Blue with white text, hover to the deeper blue. On the stage the same button is ink with paper text, hover to 84% ink.
- **Secondary:** white surface, hairline border, Rest shadow. **Quiet:** blue text, blue-wash on hover.
- **End Interview:** a flat End Red pill, 2.9rem, 600 weight, with a filled stop square; hover dims to 94% brightness. It always opens a confirmation where Continue is the focused, safe choice.
- **Press / Focus:** scale to 0.97 on press (off under reduced motion); a 2px focus ring in Interviewer Blue.
- **Exception:** the coding console and the notes pad still use the shared kit's 6px buttons and boxes, in ink on the stage.

### Pinned Question (signature)
"Current question" in a small muted label over the question's full words, line breaks kept. It stays until the next question is asked, also after the answer is sent. A long question scrolls inside its own block, which takes keyboard focus, and a new one starts at its first line. Before the first question it says "The next question appears here." In text mode screen readers are told each new question; in voice mode they hear the interviewer.

### Live Captions
The interviewer's name and latest words (at most three lines), and the candidate's own under them (two), centred, with no scrolling: older lines leave whole at the top. Words still being heard are muted ink until final. Screen readers get the interviewer's whole turn once it is final. While coding, only the interviewer's last two lines show, in a fixed height. Text mode has none.

### Voice Orb (signature)
The interviewer's presence. A vivid sphere lit from the upper left in Orb Light, a white waveform glyph at its centre, inside soft rings. Its core and rings scale with the live audio level. Interviewer speaking: blue into violet. Candidate speaking: violet. Listening: the first ring settles to 70%. Thinking, connecting, reconnecting: a white light travels round the first ring. Its state pill says the state in words: AI Blue, Candidate Violet, amber while reconnecting, Pill Grey otherwise. In Windows High Contrast it becomes a system-coloured ring.

### Top Bar
A floating card: the emblem on its white tile, "AI INTERVIEW", a short rule, the candidate's name in bold with the job and "Interview", the status, the clock pill and End Interview.
- **Status, when all is well or starting:** four lucide icons (microphone, screen, face, lock), each with a dot or a ring at its corner.
- **Status, when something is wrong:** the **problem chip** takes the icons' place: a 2.9rem pill in the warning wash with a warning triangle and a few words ("Recording problem"), or "2 problems".
- **Clock pill:** Pill Grey, tabular time in heading ink; amber on its wash at low time, red on its wash at critical time.

### Notices
Something the candidate should know, said once: a 16px block in a status wash and its text colour, faded in, at most 38rem wide. On the stage they sit in their own row between the bar and the cards, so every layout shows them, coding included: a dropped connection, each open problem with what to do, sound that is off, and reminders.

### Apps to Close
What holds Start or a rejoin back (`src/screens/apps-to-quit.tsx`): how many apps, then two lists, "Open windows" and "Running in the background". Each app shows its name, and its window's title when that says more. Under each list is how to quit that kind, and last the company's support contact. It names only apps that are running and never says which open windows the policy blocks. It looks again when the candidate comes back to the window.

### Preparation Steps
Numbered 20px cards that open in order; a finished one folds to a line. The system check's rows carry a dot, the check's name and its result in a word. The eye check is a full-screen overlay with one numbered blue point at a time; "Skip for now", under "If this doesn't work, you can still start your interview.", is always at its bottom centre, and Esc does the same.

### Inputs / Fields
White field, Field Stroke border, 12px radius, 2.75rem tall on sign-in (the kit field is 2.25rem). Focus: the blue ring. Error: danger border. Disabled: 50% opacity.

### Camera Tile
A stage card per camera: a header with its icon, its name and its status in words, then the picture inset 0.85rem in a 14px Camera Black frame. The main camera is mirrored, and is "Live" whenever its picture shows: a recording problem is said in the bar and the notices, not over a live picture. A dark chip at the picture's lower right carries "CONFIDENTIAL • INTERVIEW SESSION". With no picture, a muted icon and a sentence sit on a dark radial ground.

## Do's and Don'ts

### Do:
- **Do** give the question the most weight on the stage and keep every word of it reachable.
- **Do** shrink the orb before anything the candidate has to read.
- **Do** say a problem in words with what to do, in a place every layout shows.
- **Do** give every full-screen moment a visible way out.
- **Do** name what blocks the candidate and how to clear it.
- **Do** keep AI Blue for the interviewer, Candidate Violet for the candidate's voice only, and Interviewer Blue for focus.
- **Do** make stage actions solid ink pills; keep End Red for ending alone.
- **Do** move on `cubic-bezier(0.22, 1, 0.36, 1)`, 320 to 420ms, and stop keyframe motion under reduced motion.
- **Do** use tabular numerals for time and codes, lucide icons and the system font.
- **Do** honour reduced transparency, more contrast and forced colours with explicit fallbacks.

### Don't:
- **Don't** show the interviewer as a face, photo or video tile, or line the controls up as a bar of round icon buttons.
- **Don't** fill a button with a gradient.
- **Don't** clamp, tail or slice the question; only the captions roll.
- **Don't** put a notice inside a card a layout may hide or shrink.
- **Don't** show a problem as an icon badge alone.
- **Don't** use the violet tokens on buttons, links, focus rings or status.
- **Don't** use a solid red anywhere but ending the interview.
- **Don't** set labels, names or captions in tracked capitals.
- **Don't** load web fonts, or add stock photography or invented imagery; the only pictures are the live camera feeds. The synthetic people in the debug gallery are test data, not brand assets.
