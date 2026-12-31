---
name: Hirevion recruiter web app
description: A calm Mac-app workspace for moving jobs from upload to decision.
colors:
  ground: "#f5f5f7"
  ink: "#1d1d1f"
  group: "#ffffff"
  group-muted: "#fafafc"
  group-sunken: "#ececf0"
  hairline: "#e2e2e7"
  field-edge: "#c9c9cf"
  ink-secondary: "#66666b"
  system-blue: "#0066cc"
  system-blue-pressed: "#0058b0"
  system-blue-wash: "#e8f1fc"
  system-blue-wash-ink: "#0057b0"
  status-green: "#17772f"
  status-green-wash: "#e8f5eb"
  status-orange: "#9a5700"
  status-orange-wash: "#fdf2e2"
  status-red: "#c9251d"
  status-red-wash: "#fdeceb"
  status-indigo: "#3c46b8"
  status-indigo-wash: "#eceefb"
  sidebar: "#ececf0"
  stage: "#141416"
  ground-dark: "#111113"
  ink-dark: "#f5f5f7"
  group-dark: "#1c1c1e"
  group-sunken-dark: "#2c2c2f"
  hairline-dark: "#303034"
  ink-secondary-dark: "#a1a1a6"
  system-blue-dark: "#3d9bff"
  system-blue-wash-dark: "#10294a"
  status-green-dark: "#5fd07c"
  status-orange-dark: "#ffb547"
  status-red-dark: "#ff7a70"
  status-indigo-dark: "#a3abff"
  sidebar-dark: "#19191c"
  stage-dark: "#08080a"
typography:
  large-title:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "1.875rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.022em"
  section-title:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "-0.012em"
  figure:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.2
  navigation:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: 1.4
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.45
  caption:
    fontFamily: "-apple-system, BlinkMacSystemFont, SF Pro Text, Segoe UI Variable Text, Segoe UI, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: 1.35
rounded:
  control: "8px"
  segmented: "10px"
  group: "14px"
  pill: "9999px"
spacing:
  row-gap: "12px"
  section-gap: "24px"
  header-gap: "28px"
  group-inset: "20px"
components:
  button-primary:
    backgroundColor: "{colors.system-blue}"
    textColor: "{colors.group}"
    rounded: "{rounded.control}"
    height: "36px"
    padding: "0 16px"
  button-primary-hover:
    backgroundColor: "{colors.system-blue-pressed}"
  button-secondary:
    backgroundColor: "{colors.group}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "36px"
  button-danger:
    backgroundColor: "{colors.status-red}"
    textColor: "{colors.group}"
    rounded: "{rounded.control}"
    height: "36px"
  group:
    backgroundColor: "{colors.group}"
    rounded: "{rounded.group}"
  segmented-control:
    backgroundColor: "{colors.group-sunken}"
    rounded: "{rounded.segmented}"
  badge-success:
    backgroundColor: "{colors.status-green-wash}"
    textColor: "{colors.status-green}"
    rounded: "{rounded.pill}"
  badge-neutral:
    backgroundColor: "{colors.group-sunken}"
    textColor: "{colors.ink-secondary}"
    rounded: "{rounded.pill}"
  table-row:
    height: "44px"
  sidebar-item:
    textColor: "{colors.ink}"
    typography: "{typography.navigation}"
    rounded: "{rounded.control}"
    height: "36px"
---

# Design System: Hirevion recruiter web app

## Overview

The recruiter and admin web app (C8-22 to C8-28) is an Operate surface: recruiters come back several times a day to move jobs from upload to decision, and the admin oversees every recruiter. The owner's brief (2026-12-05) was "professional ui/ux and apple design"; the shipped answer is a Mac app's grouped-inset world. A cool grey ground holds white rounded groups edged by hairlines, a sidebar of its own material sits on the left, and one system-blue accent does all the pointing. Status colours appear only where they carry meaning, and always with words.

It refuses the category's grey admin template: no card grids of KPIs, no dense blue-link tables, no sidebar full of sections nobody uses. The sidebar has four items at most: Jobs, Interviews, Evaluation, and Recruiters for the admin. A job is a document you work through, left to right, through its tabs: Job Description, Resumes, Ranking, Interviews, Evaluation.

The tokens live in `src/app/globals.css` and override the defaults of the shared UI package (@hirevion/ui, in `../packages/ui`) for this app only. The shared components keep their API, so the desktop app, the candidate portal and Third-Eye are unchanged. Web-only building blocks are in `src/ui/`.

## Colors

### Primary

- **System blue** (`#0066cc` light, `#3d9bff` dark) is the only accent. It marks primary buttons, links, the focus ring, the active sidebar icon, the caret, and the filled part of the pipeline track.
- **Text on it:** white in light mode. In dark mode the blue is lifted for the near-black ground, so its fills carry dark ink (`#0b0b0d`) to keep AA.
- **Wash:** `system-blue-wash` (`#e8f1fc` / `#10294a`) with its own ink backs selected and accent chips.

### Neutral

- **Ground:** `#f5f5f7` (dark `#111113`, never pure black).
- **Groups:** white (`#ffffff` / `#1c1c1e`).
- **Sunken wells:** `#ececf0` / `#2c2c2f`, used by segmented controls, neutral badges and the sidebar.
- **Ink:** `#1d1d1f`, secondary `#66666b` / `#a1a1a6`.
- **Hairlines:** `#e2e2e7` / `#303034`. Row separators are a translucent separator (`rgb(60 60 67 / 0.14)`).
- **Recording stage:** video and footage sit on near-black (`#141416`) in both themes, never on the page's ground.

### Status

- Green: `#17772f` / `#5fd07c`, for active, open and selected.
- Orange: `#9a5700` / `#ffb547`, for warnings and waiting states.
- Red: `#c9251d` / `#ff7a70`, for rejected, failed, blocked, and danger actions.
- Indigo: `#3c46b8` / `#a3abff`, for invited and in-progress states.

Each comes with a wash for its badge.

### Named Rules

- **Colour never speaks alone.** Every status badge carries its word ("Deactivated", "Blocked", "Rejected"), so the meaning survives greyscale and screen readers.
- **One accent.** Nothing else is blue. A second brand colour appears only in the logo's gradient (`#2f8bff` to `#8b5cf6`).
- **Every text pair meets WCAG 2.2 AA in both themes**, including secondary ink on sunken wells.

## Typography

Sizes assume the reader's own text size, 16 px unless they changed it: `globals.css` sets the root to 100% over the shared tokens' 14 px (C8-44, ADR-0105). Nothing is smaller than 12 px; `src/app/root-size.test.ts` checks both.

The system's own faces: SF on a Mac and Segoe UI Variable on Windows (`-apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI Variable Text", "Segoe UI", system-ui`). There are no web fonts. `font-variant-numeric: tabular-nums` is set on the body, so every count, score and date lines up in columns.

### Hierarchy

- **Large title:** 30 px semibold with −0.022em tracking, `text-balance`. One per page, in the page header or a record's own header (a job, a recruiter).
- **Section title:** 17 px semibold with −0.012em tracking (h2 and h3), for example "Jobs" on a recruiter's page.
- **Figure:** 20 px semibold numbers over a 12 px secondary caption, as in `Figures` and the pipeline strip. A zero is quieter.
- **Navigation:** 15 px, for sidebar items and the page header's description.
- **Body:** 14 px, for tables, forms and sheets.
- **Caption:** 12 px secondary, for emails under names, figure labels and hints.

### Named Rules

- **Tracking tightens as size grows.** Headings carry negative tracking; body text stays at 0.
- **Weight makes the emphasis, not colour.** A row's name is medium weight; its email is a secondary caption under it.

## Layout

- **Shell:** a fixed sidebar (about 210 px) with the brand, the nav, and the user menu at the bottom. Content sits in a padded column to its right.
- **Narrow windows:** the sidebar folds into a bar of `.chrome` material that content scrolls under.
- **Width:** desktop browsers from 1024 px up. There is no horizontal page overflow at 1024, 1280 or 1440 in either theme; screenshots check this for every page.
- **Page rhythm:**
  1. the large title with the primary action top right (28 px below the header);
  2. then figures, a toolbar (search, then filters), and the list;
  3. groups are 12 to 24 px apart.
- **Lists are one grouped table**, never cards. Columns that matter less drop out below `xl` (1280 px): on Recruiters that is Resumes and Ranked. This keeps the name and email whole at 1024. Where a list shows the job too, the date or the window drops out first; the result never does.
- **Record pages** (a job, a recruiter) have:
  1. a back link ("All recruiters");
  2. the large title with facts and actions;
  3. the pipeline strip;
  4. then the content.

  A job page puts its content under the segmented tabs.
- **Work waiting comes first.** Interviews opens on "Awaiting decision", longest waiting first, across all jobs, with "All interviews" beside it (`?view=all`). An evaluation says where it stands in that queue and links the one before and after. No page opens on "Choose a job".
- **Many at once.** A job can hold hundreds of resumes: Rank takes the next N or all of them as well as ticked ones, the resumes left to rank fold away once some are ranked, and the ranked list has a search.
- **URLs carry state.** The tab, search, filters, order, page and page size (`?page=&size=`), the open sheet (`?invite=1`) and pickers (`?job=&interview=`) all live in the URL. An API cursor never does: it can hold a person's name.
- **What needs you comes first.** Lists of work open in the order of what waits (recruiters by decisions waiting, proctoring by severity) and say so in a few words; a heading sorts another way.

## Elevation & Depth

Depth is quiet:
- **Groups:** a 1 px hairline plus `shadow-sm` (`0 1px 2px rgb(0 0 0 / 0.04)`).
- **Floating layers:** menus, popovers and sheets take `shadow-md` (adding `0 10px 30px -12px rgb(0 0 0 / 0.14)`).
- **Modal scrim:** dialogs and sheets dim the page with `--overlay` (`rgb(0 0 0 / 0.28)` light, `0.55` dark).

### Named Rules

- **Translucency is for chrome only.** `.chrome` (`rgb(245 245 247 / 0.8)` with `backdrop-filter: blur(20px) saturate(180%)`) is used where content scrolls under: the narrow window's bar and sticky selection bars. It turns solid under `prefers-reduced-transparency: reduce`.
- **Never stack translucent layers.**

## Shapes

- **Groups:** 14 px radius (`--radius-lg: 0.875rem`). This covers `.surface-card`, tables, figures, empty states, and the recording stage.
- **Controls:** 8 px (`--radius-md`): buttons, inputs, selects and sidebar items.
- **Segmented controls:** 10 px, with an inset 2 px well.
- **Badges:** full pills.
- **Icons:** Lucide line icons at a 1.75 stroke in the sidebar. They are decorative (`aria-hidden`); every icon-only button has a label.

## Components

### Buttons

The shared UI package's `Button` is 36 px tall with 8 px radius.
- **primary:** system blue. One per view: Upload job, Invite recruiter, Send invitation, Schedule interviews.
  On Ranking, Rank is secondary once some are ranked: Schedule interviews is the primary then.
- **secondary:** a white field with a hairline.
- **ghost:** for Cancel and row menus.
- **danger:** solid red, only to confirm a destructive step (Deactivate, Close job, Reject) inside its dialog.

A button that opens a question before acting ends in an ellipsis ("Close job…", "Reject…").

Row actions sit behind a labelled `IconButton` ("Actions for Asha Rao") that opens a menu offering only what fits the row's state.

### Cards / Containers

- **`.surface-card`:** a white group with a hairline and the small shadow. Utilities on the same element (padding, a tint) win, since they sit in a later layer.
- **`GroupedTable`** (`src/ui/grouped-table.tsx`):
  - one group containing a table with a screen-reader caption, hairline rows (44 px), and right-aligned tabular number columns;
  - columns can hide below breakpoints; the name column takes the room that is left (`w-full`), and the row's menu never scrolls out of view;
  - a heading that sorts is a button with an arrow and `aria-sort`, in its one useful direction; choosing it again returns to the page's order;
  - loading shows placeholder rows, and no rows shows the `empty` state inside the group.
- **`Figures`** (`src/ui/figures.tsx`): a row of counts in one group, separated by hairlines. Labels come first in the markup, so a screen reader reads "Recruiters, 27". A long label wraps; it is never cut.
- **Selection bar:** once rows are ticked, a `.chrome` bar sticks to the bottom of the window with the count, Clear and what can be done with them, so it stays in reach on a long list. The count is announced to screen readers.
- **`Segmented`** (`src/ui/segmented.tsx`): buttons that switch between views of one list, each with its count; segmented tabs that are pages stay links.
- **`PageControls`** (`src/ui/page-controls.tsx`): "26–50 of 312", 25, 50 or 100 rows per page, and previous and next, over cursor pages.

### Inputs / Fields

- Inputs and native selects are 36 px with an `--input` edge (`#c9c9cf` / `#48484d`) and the blue focus ring.
- Labels are always visible above the field, and errors sit under the field they belong to. A refusal about a field (an address already in use) goes under that field, not in a toast.
- Searches are `type="search"` with an accessible name ("Search recruiters") and apply on Enter.
- Boxes to tick are the kit's `Checkbox`, with a label tied to it; only the careers form keeps the browser's, in the accent, as it has to work without scripts. Radio buttons are the browser's in the accent. `src/ui/controls.test.ts` checks both.
- `FileDrop` (`src/ui/file-drop.tsx`) wraps a real, labelled file input with a "Choose files" button. The zone only adds dropping.

### Navigation

- **Sidebar items** are 36 px rows at 15 px with an accent icon. The current page has `bg-sidebar-selected`, medium weight and `aria-current="page"`.
- **Segmented tabs** (`src/page/section-tabs.tsx`) are links, not an ARIA tab list, because each one is a URL. The selected segment is a white raised pill in a sunken well.

- **Before anybody is signed in** (sign-in, the emailed-link pages, the portal), the header shows the product's mark beside its name (`ProductMark`); once an organisation is known, its own logo and name take its place, never both.

### Sheets and dialogs

- **Sheets** come from the right, for upload, edit, invite and details. Each has a title, a one-line description, fields, and actions at the bottom right (Cancel, then the primary).
- **Dialogs** confirm destructive or consequential steps. The title asks the question ("Deactivate Asha Rao?") and the body says the consequence ("They are signed out everywhere and can't sign in until you reactivate them.").
- **For several people**, a dialog names each of them before it acts; scheduling lets one be left out, and says which time zone its times are in.
- **A result** (Select, Reject…) names the person and the job, says they aren't told automatically and that it can be changed, asks why, and its button says what it does, never "Save".
- **Step-up:** changes behind it (inviting, deactivating) prompt "Confirm your password" once, then retry.

### Status badges

A pill in the status's wash with its ink and its word: Active (green), Invited (indigo), Deactivated (neutral), Open, Closed, Selected, Rejected, Blocked.

### Pipeline strip (signature)

`PipelineStrip` (`src/ui/pipeline-strip.tsx`) shows five tabular counts: Resumes, Ranked, Interviews, Completed, Selected. They sit on a hairline track; a stage takes the accent only when somebody is in it.
- **Where it appears:** it heads each job page; it is condensed (`compact`) into each Jobs row; and it sums a recruiter's jobs on their page.
- **It leads somewhere:** on a job's page each stage opens the tab its count comes from, and one line under the strip names the next step (decide, schedule, rank or upload) with its link.
- **Semantics:** it is a named group (a `fieldset` with a legend, "Where this job stands" or "Where their jobs stand") around a definition list.

### Proctoring events

The Proctoring tab (`src/evaluation/events.tsx`) goes from what was noticed to what was merely running:
- **Events first**, one group per kind, the worst severity on top, three moments each and the rest on request.
- **Footage belongs to its event**, on the dark stage: screen, main camera, side camera, always in that order. A moment without pictures is one line.
- **Long lists that say little are one line** ("35 background apps, none blocked") that opens, and open by themselves when something in them is blocked.
- **Not knowing is said.** A failed load never looks like "nothing happened".

### Keyboard shortcuts

- A single key presses a visible button that names it (`aria-keyshortcuts`): `J` and `K` for next and previous, `X` tick, `S` shortlist or select, `R` reject, `?` the list. `Ctrl K` searches from anywhere.
- A decision still opens its dialog. The keys rest while a field has the focus, and can be switched off in the list.

### Empty, loading and error states

Every list and record has all three:
- **Empty:** one line icon, a title, a one-line hint and at most one action. For example: "Resumes you upload here are used only for this job."
- **Loading:** skeletons shaped like the content.
- **Error:** a sentence and "Try again".

A record that doesn't exist says so ("This recruiter doesn't exist") with a reason, and no retry.

### Settings

- **Where:** one page per subject under Settings, in four parts (Organisation, Hiring, Data, Connections), with the list beside it. Below `lg` the list is one menu above the page.
- **A page:** one sentence on what it is for, then cards (`SettingsSection`), at most 48 rem wide.
- **Saving:** one `SaveBar` at the foot of each form. Save is off until something changed, "You have changes that aren't saved." stands beside it, and leaving asks first. A single switch that stands alone saves at once.
- **Something to connect or make** opens a sheet; the page itself shows what exists and how it is doing.
- **Before something others will notice** (`Confirm`): what will happen in one or two sentences, a way back, and a red button that names the act.

### Motion

- **What moves:** colour and background transitions only (150 to 300 ms ease-out) on hover, selection and the pipeline fill. Sheets, dialogs and menus appear without choreography.
- **Reduced motion:** `prefers-reduced-motion: reduce` cuts every animation and transition to 0.01 ms (the shared stylesheet).

## Do's and Don'ts

### Do:

- **Do** put one large title and one primary action on each page, top right.
- **Do** show a list as one grouped table with tabular numbers. Hide secondary columns below `xl` rather than truncating names.
- **Do** pair every status colour with its word, and give every icon-only button a label.
- **Do** keep a view's state in the URL (tab, filters, page, open sheet), so back, reload and links work.
- **Do** give every list its empty, loading and error states, in both locales (`en-IN`, `en-US`).
- **Do** use the system font and tabular figures. Tighten tracking only on headings.

### Don't:

- **Don't** add a second accent colour, gradients on surfaces, or coloured card backgrounds.
- **Don't** build KPI card grids. Counts go in one `Figures` group or the pipeline strip.
- **Don't** put video or footage on the page's ground; it belongs on the dark stage.
- **Don't** use translucency outside chrome, or stack translucent layers.
- **Don't** add sidebar entries for settings. The sidebar holds daily work and one entry, Settings; a new setting is a page in one of its four parts.
- **Don't** confirm non-destructive actions. Resend, reactivate, pause and shortlist act at once; deactivate, reject, close and archive ask.
