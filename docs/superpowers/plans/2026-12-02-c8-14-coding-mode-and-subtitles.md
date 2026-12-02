# C8-14 Coding mode and subtitles: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The coding question can't be ended by talking; the coding panel shows only while a coding or design question is open; speech is shown as subtitles, not a scrolling transcript; a clarification request repeats the question instead of closing it; every proctoring event that can be critical has its own spoken reminder.

**Architecture:**
- **Engine:** `Orchestrator` gains two guards. Speech on an open coding question changes nothing, and a `clarify` intent repeats the question.
- **Agent:** turns its audio input off after it has read a coding question, and back on when the next question opens.
- **Desktop:** the stage gets a layout mode (`talk` / `notes` / `code`) from the open question's workspace. A `Subtitles` view, fed by a pure `subtitles()` selector over the existing transcript store, replaces the scrolling `TranscriptPanel`.

**Tech stack:** Python 3.12 (pytest), LiveKit Agents 1.8.3, React 19 + Tailwind 4 (Vitest, node environment), the desktop e2e (WebDriver against the Rust stub).

**Spec:** `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md`, section C8-14.

## Global Constraints

- **Tests:** TDD; failing test first. Run only the touched suites: `uv run pytest -x -q <paths>`, `pnpm --filter @hirevion/ai-interviewer-desktop exec vitest run <files>`, the desktop e2e.
- **Desktop code:** no new dependencies. The package's Vitest runs in node, so test logic only, no DOM. Biome lint must stay clean.
- **Strings:** every user-visible string goes in both `src/i18n/en-US.json` and `src/i18n/en-IN.json`.
- **Commits:** as `Devaraj-05 <padma.devaraj1800@gmail.com>`, no attribution trailers, never `--no-verify`. No code review (owner, 2026-12-02).
- **Design questions:** a design question (`workspace: "whiteboard"`) is answered by voice with the notes pad beside it, so the AI keeps listening for it. Coding mode is for `workspace: "code"` only (amends the spec).

---

### Task 1: Speech never closes a coding question

**Files:**
- Modify: `backend/core/src/hirevion_core/engine/orchestrator.py` (`needs_analysis`, `answer`)
- Test: `backend/core/tests/engine/test_orchestrator.py`

**Interfaces:** `Orchestrator.answer(...)` returns an empty `Turn()` (no `say`, no `closed`, no `answer`) while `state.current.kind == "coding"`. `needs_analysis` is False then.

- [ ] **Step 1: Failing tests** (after `test_an_interview_ending_during_coding_closes_it`):

```python
def test_speech_during_the_coding_question_changes_nothing() -> None:
    # The owner's run of 2026-12-02: a doubt asked while coding ended the coding question.
    engine, state, now = _at_coding()
    question = state.current
    assert question is not None
    for said in ("Can you tell me the answer?", "I'm initialising seen as an empty dict, right?"):
        assert not engine.needs_analysis(state, said)
        turn = engine.answer(state, said, now + timedelta(minutes=2))
        assert turn.say == [] and turn.closed == [] and turn.answer is None
    assert state.current is question and question.status == "asked"
    assert state.coding.status == "active"
    assert "manipulation" not in state.flags
```

- [ ] **Step 2:** `uv run pytest -x -q backend/core/tests/engine/test_orchestrator.py -k coding_question_changes_nothing` → FAIL.
- [ ] **Step 3: Implement.** In `needs_analysis`, use `("main", "follow_up")` (drop `"coding"`). At the top of `answer`, right after `question = self._open(state)`:

```python
        if question.kind == "coding":
            # Coding is answered in its console (C8-14): the AI reads the question and stops
            # listening; anything said meanwhile is neither an answer nor a request.
            return Turn()
```

- [ ] **Step 4:** Run the whole `test_orchestrator.py` and `test_components.py` → PASS. Fix any test that answered a coding question by voice by submitting instead; the behaviour change is deliberate.

### Task 2: A clarification request repeats the question

**Files:**
- Modify: `backend/core/src/hirevion_core/engine/guardrails.py` (`Intent`, `_CLARIFY`, `classify`)
- Modify: `backend/core/src/hirevion_core/engine/phrasing.py` (`clarify`)
- Modify: `backend/core/src/hirevion_core/engine/orchestrator.py` (`answer`)
- Test: `backend/core/tests/engine/test_components.py` and `test_orchestrator.py`

**Interfaces:** `Intent` gains `"clarify"`; `phrasing.clarify(question: str) -> str`.

- [ ] **Step 1: Failing tests.** In `test_components.py`:

```python
@pytest.mark.parametrize(
    "said",
    [
        "Could you clarify me what is easy lemon? E z eleven?",  # the owner's run, 2026-12-02
        "Can you clarify the question?",
        "What do you mean?",
        "Sorry, I don't understand the question.",
        "Could you explain the question please?",
        "Can you rephrase that?",
    ],
)
def test_a_clarification_request_is_its_own_intent(said: str) -> None:
    assert classify(said) == "clarify"


def test_a_long_answer_that_mentions_clarifying_is_still_an_answer() -> None:
    said = (
        "To clarify the trade-off, a list is mutable and a tuple is immutable, so tuples can be "
        "dictionary keys and are a little faster to create"
    )
    assert classify(said) == "answer"
```

In `test_orchestrator.py`:

```python
def test_a_clarification_request_repeats_the_question_and_keeps_it_open() -> None:
    state = make_state()
    engine = Orchestrator()
    engine.begin(state, NOW)
    step(engine, state, "I build backend services in Python.", NOW + timedelta(seconds=30))
    question = state.current
    assert question is not None and question.kind == "main"
    turn = engine.answer(state, "Could you clarify the question?", NOW + timedelta(seconds=50))
    assert turn.say == [phrasing.clarify(question.text)]
    assert turn.closed == [] and state.current is question
```

(Use the file's existing `step` helper; if its name differs, use the helper the neighbouring tests use to answer one question.)

- [ ] **Step 2:** Run both new tests → FAIL.
- [ ] **Step 3: Implement.**
  - `guardrails.py`: `Intent = Literal["answer", "repeat", "clarify", "moment", "dont_know", "silence", "manipulation", "no_more"]`, plus:

```python
_CLARIFY = re.compile(
    r"\b(clarify|clarification|what do you mean|what does (that|it|this) mean|"
    r"(do\s*n[o']?t|dont|didn'?t) (understand|get) (the|your|this|that) question|"
    r"(explain|rephrase) (the|that|this|your) question|rephrase (that|it))\b",
    re.IGNORECASE,
)
```

    In `classify`, right after the `no_more` check: `if short and _CLARIFY.search(stripped): return "clarify"`.
  - `phrasing.py`: `def clarify(question: str) -> str: return f"Sure, here it is again. {question}"`.
  - `orchestrator.py` `answer`, next to the `repeat` branch:

```python
        if intent == "clarify":
            turn.say.append(phrasing.clarify(question.text))
            return turn
```

- [ ] **Step 4:** `test_components.py` and `test_orchestrator.py` → PASS. The agent's `acknowledges()` already returns False for any non-`answer` intent, so no acknowledgement plays before the repeat.

### Task 3: Every event that can be critical has its own reminder

**Files:**
- Modify: `backend/core/src/hirevion_core/engine/phrasing.py` (`proctor_reminder`)
- Test: `backend/core/tests/engine/test_components.py`

- [ ] **Step 1: Failing test:**

```python
def test_every_event_that_can_be_critical_has_its_own_reminder() -> None:
    # The owner's run of 2026-12-02: CAPTURE_EXCLUDED_WINDOW got "Please keep to the
    # interview's rules." The reminder's kind is a nudge kind or the event's lowercase name.
    from hirevion_core.proctoring import rules

    critical = {e for e, s in rules.DEFAULT_FIXED.items() if s == "CRITICAL"}
    critical |= {e for e, (_, c) in rules.DEFAULT_TIERS.items() if c is not None}
    critical |= set(rules.DEFAULT_ESCALATION["events"])
    critical |= {"BLOCKED_PROCESS_DETECTED", "SECONDARY_SCREEN_DETECTED"}
    generic = phrasing.proctor_reminder("no-such-kind")
    missing = sorted(e for e in critical if phrasing.proctor_reminder(e.lower()) == generic)
    assert missing == []
```

- [ ] **Step 2:** Run → FAIL (lists the event names).
- [ ] **Step 3: Implement.** In `proctor_reminder`, add an entry per missing lowercase event name: aliases reuse the existing texts (`face_absent` → the `face_missing` text, `camera_obstructed` → `camera_covered`, `camera_disconnected` and `mic_disconnected` → `device_disconnected`, `application_focus_change` → `focus_lost`, `screen_capture_stopped` → `screen_share_stopped`, `external_display_change` → `second_display`). New texts:
  - `capture_excluded_window`: "A window on your screen is hidden from the recording. Please close it."
  - `remote_session_detected`: "This computer seems to be controlled remotely. Please end any remote session."
  - `client_integrity_warning`: "The interview app reported a problem with this computer. Please keep only the interview app open."
  - `candidate_left_view`: "Please stay at your desk, in view of your phone's camera."
  - `face_too_far`: "Please move a little closer to your camera."
  - `face_too_close`: "Please move a little further from your camera."
  - `window_minimized`: "Please keep the interview window open."
  - `unexpected_window` and `editor_focus_change`: "Please keep the interview app in focus."
  - `device_change` and `virtual_device_detected`: "Please use your computer's own camera and microphone."
  - `unexpected_person_detected`: "It looks like someone else may be with you. Please continue on your own."
  - `multiple_faces` and `phone_detected` keep their texts.
  
  Run the test again and add any entry it still lists.
- [ ] **Step 4:** `test_components.py` → PASS.
- [ ] **Step 5: Commit** Tasks 1–3: `fix(engine): C8-14 speech can't end a coding question; a clarification repeats the question; a reminder for every critical event`.

### Task 4: The agent stops listening during a coding question

**Files:**
- Create: `backend/interview_agent/src/hirevion_interview_agent/listening.py`
- Modify: `backend/interview_agent/src/hirevion_interview_agent/agent.py` (`Speaker.say`)
- Test: `backend/interview_agent/tests/test_listening.py`

**Interfaces:** `listens(state: Mapping[str, Any]) -> bool`: False when `state["question"]["workspace"] == "code"`, True otherwise (including no question).

- [ ] **Step 1: Failing test:**

```python
"""The AI reads a coding question and stops listening until it closes (owner, 2026-12-02)."""

from hirevion_interview_agent.listening import listens


def test_a_coding_question_is_not_listened_to() -> None:
    assert not listens({"question": {"workspace": "code"}})


def test_spoken_and_design_questions_are_listened_to() -> None:
    assert listens({"question": {"workspace": "none"}})
    assert listens({"question": {"workspace": "whiteboard"}})  # answered by voice, notes beside
    assert listens({"question": None})
    assert listens({})
```

- [ ] **Step 2:** `uv run pytest -x -q backend/interview_agent/tests/test_listening.py` → FAIL (no module).
- [ ] **Step 3: Implement** `listening.py`:

```python
"""Whether the interviewer listens (C8-14, owner 2026-12-02): a coding question is answered in
its console, so once the AI has read it, the candidate's voice isn't taken until the question
closes (Submit or its time limit). Every other question is answered by voice."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def listens(state: Mapping[str, Any]) -> bool:
    question = state.get("question") or {}
    return question.get("workspace") != "code"
```

In `Speaker.say` (agent.py), replace the body after `await self.publish(spoken.state)`:

```python
        listening = listens(spoken.state)
        if listening:
            self._session.input.set_audio_enabled(True)
        if spoken.text:
            handle = self._session.say(spoken.text, allow_interruptions=not spoken.completed)
            if spoken.completed or not listening:
                await handle.wait_for_playout()
        if not listening:
            # The question has been read: nothing said now can answer or interrupt it.
            self._session.input.set_audio_enabled(False)
```

Keep the existing `if spoken.completed:` block that follows. Add `from hirevion_interview_agent.listening import listens` to the imports.
- [ ] **Step 4:** `test_listening.py`, `test_bridge.py` and `test_acks.py` → PASS. Run `uv run ruff check` and `uv run mypy` on the agent package (the project's usual lint commands).
- [ ] **Step 5: Commit:** `feat(agent): C8-14 the interviewer stops listening once it has read a coding question`.

### Task 5: Subtitles from the transcript store

**Files:**
- Modify: `ai-interviewer-desktop/src/interview/transcript.ts`
- Test: `ai-interviewer-desktop/src/interview/transcript.test.ts`

**Interfaces:**
- `SUBTITLE_MAX = { interviewer: 260, candidate: 180 }`
- `tail(text: string, max: number): string`: the last `max` characters at a word boundary, starting with "…" when cut.
- `subtitles(lines: readonly Line[]): { interviewer: Subtitle | null; candidate: Subtitle | null }`, with `interface Subtitle { text: string; final: boolean }`.
  - **AI row:** the latest run of interviewer lines, their texts joined by a space and tailed.
  - **You row:** the run of candidate lines after the latest interviewer line, or null when the AI has spoken since.
  - `final` is false when any line in the run isn't final.

- [ ] **Step 1: Failing tests**, added to `transcript.test.ts`:

```ts
describe("subtitles (C8-14: no scrolling, only the latest words)", () => {
  const ai = (id: string, text: string, final = true): Line => ({ id, speaker: "interviewer", text, final });
  const you = (id: string, text: string, final = true): Line => ({ id, speaker: "candidate", text, final });

  it("shows the AI's latest turn and nothing for the candidate before they speak", () => {
    const rows = subtitles([you("c0", "Hello."), ai("a1", "Thanks."), ai("a2", "What is a tuple?")]);
    expect(rows.interviewer).toEqual({ text: "Thanks. What is a tuple?", final: true });
    expect(rows.candidate).toBeNull();
  });

  it("keeps the AI's question while the candidate answers, interim words included", () => {
    const rows = subtitles([ai("a1", "What is a tuple?"), you("c1", "A tuple is", false)]);
    expect(rows.interviewer?.text).toBe("What is a tuple?");
    expect(rows.candidate).toEqual({ text: "A tuple is", final: false });
  });

  it("clears the candidate's row when the AI starts its next turn", () => {
    const rows = subtitles([ai("a1", "Q1?"), you("c1", "Answer."), ai("a2", "Next,", false)]);
    expect(rows.interviewer).toEqual({ text: "Next,", final: false });
    expect(rows.candidate).toBeNull();
  });

  it("rolls older words off the front", () => {
    const long = Array.from({ length: 80 }, (_, i) => `word${i}`).join(" ");
    const row = subtitles([you("c1", long)]).candidate;
    expect(row?.text.startsWith("…")).toBe(true);
    expect(row?.text.endsWith("word79")).toBe(true);
    expect((row?.text.length ?? 0) <= SUBTITLE_MAX.candidate + 1).toBe(true);
  });

  it("is empty before anyone speaks", () => {
    expect(subtitles([])).toEqual({ interviewer: null, candidate: null });
  });
});
```

- [ ] **Step 2:** `pnpm --filter @hirevion/ai-interviewer-desktop exec vitest run src/interview/transcript.test.ts` → FAIL.
- [ ] **Step 3: Implement** in `transcript.ts`:

```ts
/** The most each subtitle row holds (C8-14): about three lines for the AI, two for the candidate. */
export const SUBTITLE_MAX = { interviewer: 260, candidate: 180 } as const;

export interface Subtitle {
  text: string;
  final: boolean;
}

/** The end of `text`, at most `max` characters, cut at a word: older words roll off the front. */
export function tail(text: string, max: number): string {
  if (text.length <= max) return text;
  const cut = text.slice(text.length - max);
  const space = cut.indexOf(" ");
  return `…${space >= 0 ? cut.slice(space + 1) : cut}`;
}

function row(run: readonly Line[], max: number): Subtitle | null {
  if (run.length === 0) return null;
  return { text: tail(run.map((line) => line.text).join(" "), max), final: run.every((l) => l.final) };
}

/**
 * The two subtitle rows (C8-14, owner 2026-12-02: "like subtitles, no more scrolling"): the AI's
 * latest turn, kept while the candidate answers so the question can be read again, and the
 * candidate's words since, cleared when the AI speaks next.
 */
export function subtitles(lines: readonly Line[]): {
  interviewer: Subtitle | null;
  candidate: Subtitle | null;
} {
  const lastAi = lines.findLastIndex((line) => line.speaker === "interviewer");
  const candidate = lines.slice(lastAi + 1).filter((line) => line.speaker === "candidate");
  let start = lastAi;
  while (start > 0 && lines[start - 1]?.speaker === "interviewer") start -= 1;
  const interviewer = lastAi >= 0 ? lines.slice(start, lastAi + 1) : [];
  return {
    interviewer: row(interviewer, SUBTITLE_MAX.interviewer),
    candidate: row(candidate, SUBTITLE_MAX.candidate),
  };
}
```

Remove `activeLine` if nothing else uses it once Task 6 is done; keep `upsert`, `speakerOf` and `isFinalSegment`.
- [ ] **Step 4:** Run the same Vitest file → PASS.

### Task 6: The stage's layout modes and the subtitle view

**Files:**
- Modify: `ai-interviewer-desktop/src/interview/workspace.ts` (`Layout`, `layoutOf`)
- Test: `ai-interviewer-desktop/src/interview/workspace.test.ts`
- Create: `ai-interviewer-desktop/src/screens/interview/subtitles.tsx`
- Delete: `ai-interviewer-desktop/src/screens/interview/transcript-panel.tsx`
- Modify:
  - `ai-interviewer-desktop/src/screens/interview-stage.tsx`
  - `ai-interviewer-desktop/src/screens/interview/workspace-column.tsx`
  - `ai-interviewer-desktop/src/styles.css` (grid modes; `.subtitles` replaces `.transcript-*`, `.turn*` and `.jump-latest`)
  - `ai-interviewer-desktop/src/i18n/en-US.json`, `en-IN.json` (`interview.workspace.waitingForCode`)
  - `ai-interviewer-desktop/src/spikes/gallery.tsx` (states still build; a coding state shows the code layout)
  - `ai-interviewer-desktop/e2e/desktop.e2e.mjs`

**Interfaces:** `type Layout = "talk" | "notes" | "code"`; `layoutOf(workspace: Workspace): Layout` (null → talk, notes → notes, code → code). `InterviewStage` sets `data-layout={layout}` on `.stage-grid`. It renders `WorkspaceColumn` only when the layout isn't `talk`, and keeps the centre column mounted but hidden (`hidden` attribute) in `code`, so the interviewer's audio and level meter keep running.

- [ ] **Step 1: Failing test**, added to `workspace.test.ts`:

```ts
describe("layoutOf (C8-14)", () => {
  it("shows the coding panel only for a question that needs it", () => {
    expect(layoutOf(null)).toBe("talk");
    expect(layoutOf("notes")).toBe("notes");
    expect(layoutOf("code")).toBe("code");
  });
});
```

- [ ] **Step 2:** Run → FAIL. Implement `layoutOf` in `workspace.ts`. Run → PASS.
- [ ] **Step 3: `subtitles.tsx`.**
  - Two rows inside `<section className="subtitles" aria-labelledby=…>` with a sr-only heading (`interview.transcript.title`).
  - Each row is a `<p className="subtitle" data-speaker=… data-final=…>` with a small label (`interview.transcript.interviewer` / `interview.transcript.you`) and the text.
  - An empty state shows `interview.transcript.empty` in the AI row's place.
  - A visually hidden `aria-live="polite"` element holds the AI row's text only when it is final.
  - In the `code` layout the candidate row isn't rendered; the whole column is hidden anyway.
- [ ] **Step 4: `interview-stage.tsx`.**
  - Compute `const layout = layoutOf(workspaceKind)`. The stage needs the kind: add a `workspaceKind: Workspace` prop next to `workspace` and pass `workspaceOf(question)` from `interview.tsx`, with a matching value from the gallery.
  - Replace `<TranscriptPanel lines={lines} />` with `<Subtitles lines={lines} />`.
  - Render `<WorkspaceColumn>` only when `layout !== "talk"`.
  - Add `hidden={layout === "code"}` to the centre `<section>`.
- [ ] **Step 5: `workspace-column.tsx`.** Drop the idle state: the illustration, `emptyTitle`/`emptyBody` and `CodingIllustration`. The pill becomes `t("waitingForCode")` ("The interviewer is waiting — press Submit when you're done") for code, and `t("inProgress")` for notes. Pass the kind in as a prop.
- [ ] **Step 6: CSS** (`styles.css`). The grid columns per mode:
  - `talk`: `minmax(0, 1.25fr) minmax(0, 0.85fr)`
  - `notes`: `minmax(0, 1.4fr) minmax(0, 1fr) minmax(0, 0.8fr)` (today's open grid)
  - `code`: `minmax(0, 1.55fr) minmax(0, 0.8fr)`
  
  Then:
  - Replace `[data-workspace=…]` selectors with `[data-layout=…]` in the base, 1023 px and 767 px rules. The 1023 px `open` areas become `notes`; `code` is `"work cameras"` with no orb area.
  - Delete the `.transcript-*`, `.turn*` and `.jump-latest` rules, including the reduced-motion and contrast references.
  - Add `.subtitles` (grid, gap 0.6rem, padding 0.5rem 1.6rem 1rem, `align-content: end`, no overflow) and `.subtitle`: font-size 1.2rem, line-height 1.4, `--heading-ink`, `max-width: 60ch`, centred, `display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden`. The candidate row is clamped to 2 lines in `--you-ink`; interim text uses `--muted-foreground`; the label is a small uppercase tracked caption in `--ai-ink` / `--you-ink`.
  - Under `prefers-contrast: more`, subtitle text is `--foreground`.
- [ ] **Step 7: i18n.** Add `interview.workspace.waitingForCode` to both files. Remove `emptyTitle`, `emptyBody`, `waiting` and the transcript `latest` key if unused; Vitest's message-parity test must stay green.
- [ ] **Step 8: Gallery.** Keep every state building. `?state=coding` shows the code layout and `?state=notes` the notes layout.
- [ ] **Step 9: e2e** (`desktop.e2e.mjs`):
  - Replace the "coding card waiting" assertion with `assert.equal((await session.findAll('//section[@aria-label="Coding question"]')).length, 0)` and `await session.waitFor('//main[@data-layout="talk"]')`.
  - After `//h2[normalize-space()="Your code"]` appears, add `await session.waitFor('//main[@data-layout="code"]')`.
  - After submitting, add `await session.waitFor('//main[@data-layout="talk"]')`.
  - After "Design notes" appears, add `await session.waitFor('//main[@data-layout="notes"]')`.
- [ ] **Step 10: Run:**
  - `pnpm --filter @hirevion/ai-interviewer-desktop exec vitest run`
  - `pnpm --filter @hirevion/ai-interviewer-desktop exec biome check src e2e`
  - `pnpm --filter @hirevion/ai-interviewer-desktop exec tsc --noEmit`
  - `pnpm --filter @hirevion/ai-interviewer-desktop e2e`
  
  All PASS.
- [ ] **Step 11: Commit:** `feat(desktop): C8-14 the coding panel only for coding, the AI steps aside while coding, subtitles instead of a scrolling transcript`.

### Task 7: Records

**Files:**
- Create: `docs/architecture/adr/0071-coding-mode-and-subtitles.md`
- Modify:
  - `docs/superpowers/specs/2026-12-02-c8-14-owner-review-design.md` (design questions keep listening; the waiting chip is in the coding card's header)
  - `docs/architecture/adr/README.md` (the index row)
  - `docs/STATUS.md`
  - `PENDING_TASKS.md` (C8 items 14–17 under "The owner's review of 2026-12-02", item 14 ticked)

- [ ] **Step 1:** Write ADR-0071: context (the run's evidence), decision (Tasks 1–6), consequences (no other-voice detection while coding, because the agent hears nothing then; ADR-0052's left column and transcript superseded).
- [ ] **Step 2: Commit:** `docs: C8-14 ADR-0071, STATUS and PENDING_TASKS`.
- [ ] **Step 3: Land it.**
  - Verify `git config user.name` / `user.email`.
  - `git push -q origin feat/d5-governance:feat/d5-governance`.
  - `git fetch -q origin && git merge-base --is-ancestor origin/main HEAD && git push -q origin HEAD:refs/heads/main`.
- [ ] **Step 4: Live check** with the owner (spoken run). The coding panel appears only for the coding question. Talking while coding gets no reply and doesn't close it. Submit brings the AI back. Subtitles, not a transcript.
