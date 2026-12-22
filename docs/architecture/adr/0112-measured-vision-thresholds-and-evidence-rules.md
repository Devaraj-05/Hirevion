# ADR-0112: The camera checks are measured, and a weak eye check is never evidence

- **Status:** Accepted (C9, audit items Q121 and Q122); amends ADR-0043, ADR-0054 and ADR-0073
- **Date:** 2026-12-22
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22: the phone detector's settings were chosen by hand and never measured on a labelled set, and eye movement had no measuring tool, so a poor eye check could still produce "looked away".

## Context

- Two watchers look for phones: the candidate's webcam (in the desktop app) and the phone camera (the server's vision agent). They share one model and each had its own score and time to hold, chosen by judgement.
- Where a candidate looks is read from an eye check of five clicks before Start. It passed or failed on its shape alone. How still the eyes held, how old it was, and whether the candidate had moved since were never asked. The server stored whatever the desktop said.
- No set of labelled interview videos exists that we may use. Faces of real people are personal data, and recording them is for the owner to arrange.

## Decision

### Measuring

1. **A labelled set has one format for both watchers.** `docs/evals/vision-set.json` lists each picture or clip with its source, licence, consent, the phone's boxes and tags for light, distance, in hand, on a desk, partly hidden and look-alikes. The manifest is refused when a licence or a consent is missing.
   - The first set is 69 photographs from Wikimedia Commons under CC0, public domain or CC BY, 29 with phones and 40 without. Nothing is in git but the list; `hv eval-vision --fetch` downloads them and checks each picture's checksum.
   - Each picture is also made dim, blurred, far away and half covered, and filmed with a camera's drift and noise, to give 245 short videos.
2. **`hv eval-vision` runs the product's own code:** the agent's detector and `Watch`, and the desktop's own rules on the same detections. It reports precision, recall, false alarms an hour, and each tag.
3. **The rule for the settings is stated before the sweep:** at most one false alarm an hour on ordinary desks, then the most phones found; between equals, the fewest look-alikes called phones, the shorter hold, the higher score. Settings are chosen on one half of the set and reported on the other. (The scores of single photographs had been seen before the rule was written; no setting had been tried.)
4. **`hv eval-gaze` runs the product's own eye check and gaze code** on generated people with known gaze: ordinary ones, and ones with glasses, one eye, a squint, a dim or dark room, a large monitor, a hurried or careless eye check, and people who move afterwards. It takes recordings too, and those hold six points of a face and the eyes' readings, never a picture.

### Phones

5. **Two steps, because one setting couldn't do both jobs.** The setting that raises no false alarm on ordinary desks finds a quarter of the phones; the settings before it found up to half and raised false alarms. So both are used:
   - **A possible phone** (phone camera: score 0.40 held 2 s; computer's camera: 0.50 held 2 s) is kept with its picture, as information, for a person to look at. It never warns the candidate, never makes the AI speak and never counts as critical, however long it lasts.
   - **A phone** (0.60 held 4 s; 0.65 held 3 s) is what the rule in item 3 chose. It warns the candidate and tells the recruiter at once, as before.
   - One sighting can go from the first to the second, never back. The watcher says which (`sure`); the server grades it.
6. **The detector may answer "remote control".** Asked only for people, phones and screens, it called remote controls phones, because it had nothing else to call them. Calculators stay a problem: the model has no such word. The report tells the reader so, and says that each camera missed more than half of the phones in tests.

### Eye movement

7. **An eye check has a quality from 0 to 1:** the worst of the corners' distance, their agreement, the centre's place and how still the eyes held. Below 0.5 it is "unclear" and counts as no eye check. In the measurement, checks of almost no quality would have put 65 % of looks on the wrong side of the screen's edge.
8. **The server decides, not the desktop.** It works out the quality again from the readings. A look away is stored only when a passed eye check of at least 0.5, at most four hours old, made with the same camera and displays, stands behind it. Otherwise the report is acknowledged and dropped: there is no event, warning, picture or line to misread. What is kept is that eye movement wasn't measured, and why; the recruiter's page and the report say so.
9. **"Not measured" is the answer whenever the eyes can't be read:** glasses that hide them, one eye, a strong squint, a dark picture, several faces. An agreed accommodation switches the measurement off; it used to only widen the bounds.
10. **A failed or skipped eye check is information, no longer a warning.** Having glasses is not something a candidate did. This also holds for policies pinned earlier.
11. **A look away that turns out to be a moved chair is taken back.** Someone who sits differently looks away from where their screen was, and never comes back to it. When the screen isn't looked at again within two minutes, the desktop withdraws the report, and the server stops counting it.
12. **Looks away stored before this decision don't count** in reports, live views or figures, because nothing checked them.

## Measured

| Eye movement (6 people of each kind, 45 minutes each) | Eye check passed | Error, median and 9 in 10 | Looks away found | False |
| --- | --- | --- | --- | --- |
| Ordinary | 6 of 6 | 1.5° and 2.7° | 24 of 24 | 0 |
| Glasses that shift the reading | 6 of 6 | 2.2° and 4.0° | 24 of 24 | 0 |
| Dim room | 5 of 6 | 2.2° and 3.9° | 20 of 24 | 0 |
| Hurried eye check | 6 of 6 | 3.8° and 6.4° | 24 of 24 | 0 |
| Careless eye check | 1 of 6 | not measured for the others | 4 of 24 | 0 |
| Moves after the eye check | 6 of 6 | measured a third of the time | 6 of 24 | 0 |
| Dark room, one eye, a strong squint, no eye check | 0 of 6 | not measured | 0 | 0 |

| Phones (81 stretches with a phone, 12 minutes without) | Found | Right when it said so | False on ordinary desks | False on look-alikes |
| --- | --- | --- | --- | --- |
| Phone camera, before | 48 % | 83 % | 0 | 6 |
| Phone camera, possible phone | 48 % | 85 % | 0 | 5 |
| Phone camera, phone | 27 % | 85 % | 0 | 4 |
| Computer's camera, before | 43 % | 81 % | 0 | 8 |
| Computer's camera, possible phone | 38 % | 89 % | 0 | 4 |
| Computer's camera, phone | 26 % | 81 % | 0 | 5 |

That is the checking half. On the tuning half the lower settings also flagged ordinary desks, 2 to 5 times in 5 minutes, and the higher ones never did.

The full tables: `docs/evals/2026-12-gaze.md` and `docs/evals/2026-12-vision.md`.

## Consequences

- Fewer looks away are reported than before, by design: a missed one costs a hint, a false one costs a candidate.
- **Phone detection is weak and says so.** Of the phones near the camera it keeps 6 in 10 for a person to look at, of far ones 1 in 10. No list of phones is proof that there was none, and a phone on the list may be a calculator. Better detection needs a model trained on phones at a desk, which needs pictures we don't have.
- Candidates are warned about a phone 1 to 2 seconds later than before, and about a third less often about a look-alike.
- **Generated people and photographs can't show everything.** The generated eyes follow our own model of how eyes read; real eyes, real glasses and real webcams will be less tidy. Photographs filmed by a program have no motion blur of a hand, and Commons' photographers don't frame a phone as a webcam does. The settings must be measured again on recordings of real people in real rooms, with their consent. `docs/evals/recording-guide.md` says how; that is the owner's part.
- A new setting for phones or eyes needs a run of these commands and a row in this record's table.
