# Recording your own test set

`uv run hv eval-vision` and `uv run hv eval-gaze` measure phone detection and eye movement. What
ships with them is photos from the internet and generated people. They show which settings are
better than others, not how the product does with candidates in their rooms. Two short recording
sessions close that gap. This page says how.

**Who may be recorded:** only adults who agree in writing first, for this purpose. Never a real
candidate, and never an interview's recordings. Write down who agreed, when, what is recorded,
who sees it and when it is deleted. They can change their mind at any time; then delete their
files. Keep everything in `.ci-local/` or outside the repository: recordings never go into git.

## Phones (about 1 hour, 3 to 5 people)

1. **Set up as for an interview:** the laptop in front of the person, and a phone as the second
   camera on the side (`docs/acceptance/third-eye-phones.md`, step 4). Record both cameras with
   their own camera apps, 1280 × 720, sideways.
2. **Record these short videos** with each person, in each room. Aim for 2 different rooms, day
   and evening light.

   | Video | Length | Phone in view |
   |---|---|---|
   | Works normally: types, drinks, moves papers | 10 min | never |
   | Phone in the hand, near the face, 5 times for 10 s, with 60 s between | 6 min | yes, note when |
   | Phone lying on the desk, then half under a paper | 2 min | yes |
   | Reads from a phone below the desk's edge, half hidden | 2 min | yes |
   | Uses a calculator, a remote control, a wallet, a mouse; one minute each | 4 min | never |
   | The same as the second line with only the screen's light | 6 min | yes |

3. **Put the videos** in a folder, for example `.ci-local/my-vision-set/`, and write a manifest
   beside them. One entry for each video:

   ```json
   {
     "items": [
       {
         "id": "anna-evening-hand",
         "kind": "clip",
         "split": "check",
         "file": "anna-evening-hand.mp4",
         "tags": ["in_hand", "dim"],
         "seen": [[12.0, 22.5], [83.0, 94.0]],
         "source": "Recorded on 5 January 2027 in the office",
         "licence": "own recording, not for publication",
         "consent": "Agreed on paper on 5 January 2027, form 3"
       }
     ]
   }
   ```

   - `seen` is each stretch with a phone in view, in seconds from the start of the video. Leave it
     out when there is none.
   - `tags`: `in_hand`, `on_desk`, `partly_hidden`, `dim`, and for videos without a phone
     `remote`, `calculator`, `wallet`, `tablet` or `other_object`.
   - `split`: put about half the people in `tune` and the others in `check`, never one person in
     both. Settings are chosen on `tune` and judged on `check`.
4. **Measure:**

   ```bash
   uv run hv eval-vision --manifest .ci-local/my-vision-set/manifest.json --media .ci-local/my-vision-set
   ```

Ordinary work without a phone matters most: the rule allows one false alarm an hour, and only
several hours of video can show that it is kept.

## Eye movement (about 10 minutes for each person, 5 to 10 people)

Include people with glasses, and if possible someone who uses one eye or has a squint: for them
the right answer is "not measured".

1. Start the desktop's web part: `pnpm --filter @hirevion/ai-interviewer-desktop dev`. Open
   `http://localhost:1420/src/vision/eval/recorder.html` in Chrome or Edge.
2. Measure the screen's picture, the distance from the eyes to the screen, and how far the camera
   sits above the picture. Put a small paper mark 20 cm to the left of the picture, one 20 cm to
   the right, and one 20 cm below.
3. Fill in the form and press **Start**. The person does the eye check, then looks at each number
   as it comes, and three times at a paper mark until a sound calls them back (about 3 minutes).
   They should sit as they would in an interview, and may move a little.
4. The page saves one file. It holds six points of the face and how far the eyes turn, about seven
   times a second. It holds no picture, and nobody can be recognised from it. It is still about a
   person: keep it like the videos.
5. **Measure** one file at a time:

   ```bash
   uv run hv eval-gaze --recordings .ci-local/gaze/volunteer-1.json
   ```

Also record one person who moves their chair or tilts the screen after the eye check: the answer
should turn to "not measured", with no look away left standing.

## Reading the results

- **Phones:** compare "ships now" with "the rule's choice". Change the settings only when the
  recordings' `check` half agrees, and note it in ADR-0112.
- **Eyes:** false look-aways should be 0. An error of more than about 5 degrees at the median, as a rough guide,
  means that the eye check is too easy to pass on that camera.
