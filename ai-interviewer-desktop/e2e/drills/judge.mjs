// What makes a chaos drill pass (B5, ADR-0106, MASTER §16): it ends with complete recordings, the
// right events and the interview resumed. `verified` is `stack.py verify`'s answer.

/** The tracks every drill's interview records (the test interview records screen, camera and
 * microphone). */
export const TRACKS = ["camera", "mic", "screen-1"];

/** The statuses of an interview that ended (it is evaluated afterwards). */
const ENDED = ["completed", "evaluating", "evaluated"];

/** A recording that starts again skips one number for each window of this length (ADR-0110). */
const WINDOW_SECONDS = 10;

/** Every wanted track has segments, all of them acknowledged. Numbers may be skipped where the
 * recording stood still for as long; more than that would be footage that was lost. */
export function recordingsComplete(recordings) {
  const problems = [];
  for (const track of TRACKS) {
    const found = recordings[track];
    if (!found || found.segments === 0) {
      problems.push(`${track}: no segments`);
    } else if (found.acknowledged !== found.segments || found.missing.length > 0) {
      const missing = found.missing.length ? `, missing ${found.missing.join(" ")}` : "";
      problems.push(`${track}: ${found.acknowledged} of ${found.segments} acknowledged${missing}`);
    }
    for (const { after, numbers, seconds } of found?.skipped ?? []) {
      if (numbers > Math.ceil(Math.max(0, seconds) / WINDOW_SECONDS) + 1) {
        problems.push(`${track}: ${numbers} numbers after ${after} for ${Math.round(seconds)} s`);
      }
    }
  }
  return { ok: problems.length === 0, problems };
}

/** How far a recording may be from the interview's start and end, and from the fault, in ms: the
 * devices take a few seconds to open, and segments are 10 s long. */
const SLACK_MS = 20_000;

/**
 * What the acknowledged segments don't show: a track that starts late, stops early, or has a hole
 * the fault doesn't explain. Numbers alone can't tell (nothing is "missing" after the last one).
 */
export function coverage(recordings, interview, fault) {
  const problems = [];
  const seconds = (ms) => Math.round(ms / 1000);
  const [from, to] = [Date.parse(fault.from), Date.parse(fault.to)];
  for (const track of TRACKS) {
    const spans = (recordings[track]?.spans ?? []).map((span) => span.map(Date.parse));
    if (spans.length === 0) continue; // recordingsComplete says so
    const late = spans[0][0] - Date.parse(interview.started_at);
    if (late > SLACK_MS) problems.push(`${track}: starts ${seconds(late)} s late`);
    for (let next = 1; next < spans.length; next += 1) {
      const [end, start] = [spans[next - 1][1], spans[next][0]];
      const explained = end >= from - SLACK_MS && start <= to + SLACK_MS;
      if (start - end > 2_000 && !explained) {
        const at = new Date(end).toISOString().slice(11, 19);
        problems.push(`${track}: ${seconds(start - end)} s missing at ${at}`);
      }
    }
    const early = Date.parse(interview.completed_at) - spans.at(-1)[1];
    if (early > SLACK_MS) problems.push(`${track}: stops ${seconds(early)} s before the end`);
  }
  return problems;
}

/** Events that say something was lost. One the drill's fault doesn't explain is a false alarm. */
const LOSSES = [
  "CAMERA_DISCONNECTED",
  "MIC_DISCONNECTED",
  "SCREEN_CAPTURE_STOPPED",
  "TELEMETRY_GAP",
  "SESSION_INTERRUPTED",
];

/** The checks of one drill: each of `expected.events` came once, and no other loss was raised
 * (but for `expected.allowed`, what the fault may also cause). `fault.to` is when it ended. */
export function judge(verified, expected, fault) {
  const after = Date.parse(fault.to);
  const answeredAfter = verified.questions.filter(
    (question) => question.answered_at && Date.parse(question.answered_at) > after,
  );
  const recordings = recordingsComplete(verified.recordings);
  const holes = coverage(verified.recordings, verified, fault);
  const absent = expected.events.filter((event) => !verified.events[event]);
  const repeated = expected.events.filter((event) => verified.events[event] > 1);
  const known = [...expected.events, ...(expected.allowed ?? [])];
  const unexpected = LOSSES.filter((event) => verified.events[event] && !known.includes(event));
  const wrong = [
    absent.length && `missing ${absent.join(", ")}`,
    ...repeated.map((event) => `${event} came ${verified.events[event]} times`),
    unexpected.length && `unexpected ${unexpected.join(", ")}`,
  ].filter(Boolean);
  return [
    {
      check: "interview ended",
      ok: verified.completed && ENDED.includes(verified.status),
      detail: verified.status,
    },
    {
      check: "answered after the fault",
      ok: answeredAfter.length > 0,
      detail: `${answeredAfter.length} answer(s) after ${fault.to}`,
    },
    { check: "recordings complete", ok: recordings.ok, detail: recordings.problems.join("; ") },
    { check: "recordings cover it", ok: holes.length === 0, detail: holes.join("; ") },
    {
      check: "events",
      ok: wrong.length === 0,
      detail: wrong.length ? wrong.join("; ") : expected.events.join(", "),
    },
    {
      check: "no duplicate events",
      ok: verified.duplicate_client_seqs.length === 0,
      detail: verified.duplicate_client_seqs.join(" "),
    },
  ];
}
