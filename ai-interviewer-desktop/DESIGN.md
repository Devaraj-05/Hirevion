---
name: Hirevion Candidate App
description: A flat, plain-spoken Windows tool for taking a timed, recorded, spoken interview.
colors:
  ground: "#f3f4f6"
  ink: "#161a22"
  surface: "#ffffff"
  surface-muted: "#f7f8f9"
  surface-sunken: "#e9ebef"
  hairline: "#d9dde3"
  field-stroke: "#868e9c"
  muted-ink: "#525a68"
  blue: "#14509e"
  blue-hover: "#0f3f7e"
  blue-wash: "#e8eff8"
  blue-wash-ink: "#0f3f7e"
  success: "#17693a"
  success-wash: "#e6f3eb"
  warning: "#7a4b00"
  warning-wash: "#fcf1d9"
  danger: "#a8241c"
  danger-wash: "#fbebea"
  end-red: "#b3261e"
  camera-black: "#14171c"
  dark-ground: "#101216"
  dark-ink: "#eceef2"
  dark-surface: "#191c22"
  dark-surface-muted: "#1f232a"
  dark-surface-sunken: "#2a2f38"
  dark-hairline: "#30353f"
  dark-field-stroke: "#737b89"
  dark-muted-ink: "#a7aeba"
  dark-blue: "#8ab8f2"
  dark-blue-hover: "#abcdf8"
  dark-blue-wash: "#1b2b42"
  dark-success: "#74cf93"
  dark-warning: "#efc062"
  dark-danger: "#ff9a91"
  dark-end-red: "#c5362d"
typography:
  screen-title:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.6rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.01em"
  body:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  question-short:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "2.2rem"
    fontWeight: 500
    lineHeight: 1.28
    letterSpacing: "-0.014em"
  question:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.6rem"
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: "-0.008em"
  question-long:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.3rem"
    fontWeight: 500
    lineHeight: 1.5
  question-code:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 500
    lineHeight: 1.5
  caption:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.1rem"
    fontWeight: 400
    lineHeight: "1.65rem"
  voice-name:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.05rem"
    fontWeight: 600
  clock:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "1.35rem"
    fontWeight: 600
    fontFeature: "tnum"
  small:
    fontFamily: "IBM Plex Sans Variable, Segoe UI, system-ui, sans-serif"
    fontSize: "0.9rem"
    fontWeight: 400
    lineHeight: 1.4
  code:
    fontFamily: "IBM Plex Mono, Consolas, monospace"
    fontSize: "0.95rem"
    fontWeight: 400
    lineHeight: 1.6
rounded:
  meter: "1px"
  sm: "3px"
  control: "4px"
  panel: "6px"
components:
  button-primary:
    backgroundColor: "{colors.blue}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
    height: "2.5rem"
    padding: "0 1rem"
  button-primary-hover:
    backgroundColor: "{colors.blue-hover}"
  button-disabled:
    backgroundColor: "{colors.surface-sunken}"
    textColor: "{colors.muted-ink}"
  button-end:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.danger}"
    rounded: "{rounded.control}"
  button-end-confirm:
    backgroundColor: "{colors.end-red}"
    textColor: "{colors.surface}"
    rounded: "{rounded.control}"
  panel:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.panel}"
---

# Design System: Hirevion Candidate App

## Overview

**North star: a workplace tool.** The candidate should feel they have opened serious software on their own computer, and always know what to do next. The app is flat white and grey panes that meet at hairlines. One deep blue marks what can be pressed and who is speaking. Everything else is words.

The product owner set this on 2026-12-22 (ADR-0104): "professional and modern", "enterprise-grade", no "AI-generated font, AI-generated icons, and an AI voice bubble". It replaces the blue-violet look of 2026-11-24 whole; don't bring parts of it back.

**The app never has:** an orb or any picture of "AI", a gradient, a glow, glass or blur, a floating card, a pill, decoration that moves, capitals with wide tracking, or a sparkle icon.

## Colors

Tokens are in `src/styles.css`, over the design system's names. Text and background pairs meet WCAG 2.2 AA in both themes.

- **Blue** (`--accent`): a primary button, a text link, the current step, the voice that is speaking, the focus ring. Nothing else.
- **Surface / muted / ground:** white is for reading and answering, muted grey for the voices and for a panel's second half, ground grey for the side and the window behind panels.
- **Hairline** (`--border`): the only divider. **Field stroke** (`--input`): what can be typed in, at 3:1.
- **Green, amber, red:** a real state, always with its words. They are never used for emphasis.
- **End red** (`--danger-solid`): one place, the button that confirms ending the interview.

**The one-blue rule.** If something is blue, it can be pressed or it is happening now.

## Typography

- **IBM Plex Sans** (variable) for everything and **IBM Plex Mono** for code. Both are bundled; nothing is fetched.
- The root is 15px. The interview grows it with the window, up to 19px.
- **The question is the largest text on its screen**, sized by its length: short 2.2rem, usual 1.6rem, long 1.3rem, and 1.1rem above code. It is never cut. If it can't fit, it scrolls, by keyboard too, and fades at its foot while there is more.
- Weights are 400, 500 and 600. Hierarchy comes from size and weight, not from colour or capitals.
- Figures that change are tabular, and their place is as wide as their widest value.
- Nothing is under 12px. Line heights of the question are whole pixels, or words that fit would scroll.

## Icons

`src/ui/icons.tsx`: Microsoft's Fluent System Icons, regular weight on a 20px grid, the set Windows 11 uses. Only the drawings in use are copied. An icon always sits beside words that say the same, so it is hidden from screen readers. Never mix in another set. The words carry the meaning, so leave the icon out when it adds nothing.

## Layout

- **Bar:** 3.6rem on every screen: the mark, who is hiring, then Help and the account or the clock. The company and the job are never dropped; they shorten.
- **Sign-in, interviews, the last screen:** one panel on the ground, divided by hairlines.
- **Preparation:** the steps in a list on the left, one step in the pane, and Start in a footer that is always in view. A step that is done keeps its result in words.
- **Interview:** the reading side in white, and a side column (204 to 340px) on grey with the cameras and what is running. The question sits high on the reading side. The voices are along the bottom. The question, the code and both voices share one left edge.
- **Coding:** the question on top, the code area in all the room left, and both voices side by side below.
- **Sizes:** designed from 1920×1080 to 800×600, and at 125 to 150% scaling. The window never scrolls; a pane does when it must. Short windows give up lines of captions, then the session list, never the question.

## Elevation and shape

- No shadows, except under a dialog (`--shadow-md`).
- 4px corners on what can be pressed or typed in, 6px on a panel, 3px or less on small parts. A pane that touches the window's edge has none.

## Components

- **Button** (`src/ui/kit.tsx`): `primary` (one on a screen), `secondary` (field stroke), `quiet` (blue words), `danger-outline` (starts an ending), `danger` (confirms it). 2.5rem tall; 2rem in a row, 2.75rem for the main action. Disabled is plainly grey, never a paler version of itself.
- **TextButton:** an underlined action inside a sentence or under a field.
- **Notice:** one line that says what is wrong and what to do, with its icon and at most one action. In the interview, notices have one place, under the bar, at most two at once.
- **Voice row** (`src/screens/interview/voices.tsx`): a meter, the name, the state in words, the newest words. Its lines are always reserved, so nothing moves while people talk. The meter is four 3px bars driven by the measured level; still when it is quiet.
- **Voice lost** (`voice-lost.tsx`): takes the voices' place, says what happened, counts down to the next try, and has "Try again".
- **Camera** (`camera-tile.tsx`): the picture, then its name and state under it. Nothing is drawn on the picture.
- **Session list** (`session-list.tsx`): microphone, screen, face tracking, connection, in words. If one fails, the bar says so too.
- **Code area** (`coding-console.tsx`): language, hint and the question's time on top; line numbers and code; Submit and the saved state below.
- **End dialog:** says it can't be undone. Focus starts on staying.
- **Help** (`src/ui/help.tsx`): in every bar. What to do when stuck, then a person: "Ask for help" (`src/help/`) opens a short form that takes the whole window, and the window then shows the conversation, newest state first in words. It has one main action, "Continue the interview", while the interview waits. A red dot on Help and one notice say that an answer came.

## Motion

- Things fade in once, in 180 to 240ms. The notices' place opens in 200ms. The meters follow real sound. Nothing else moves.
- Under `prefers-reduced-motion`, entrances and the notices' opening are off.

## Words

- Say what happens and what to do, in short sentences. No threat, no praise, no exclamation mark.
- Name the company. "They" are people at the company, and they decide; the AI interviewer doesn't.
- A state is one or two words: "Recording", "Speaking", "Not connected". It must be true: a recording that stopped isn't a microphone problem.
- Say what is recorded, and for how long, before asking for anything.

## Do and don't

- **Do** leave space empty. A short question on a large white pane is right.
- **Do** put the state in words first. Colour repeats it.
- **Don't** wrap a group in a panel when a hairline divides it.
- **Don't** put anything on a candidate's picture.
- **Don't** show a disabled control without saying near it what is missing.
- **Don't** add an answer box. Answers are spoken; code is the only typing.
