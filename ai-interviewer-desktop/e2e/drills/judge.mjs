// What makes a chaos drill pass (B5, ADR-0103, MASTER §16): it ends with complete recordings, the
// right events and the interview resumed. `verified` is `stack.py verify`'s answer.

/** The tracks every drill's interview records (the test interview records screen, camera and
 * microphone). */
export const TRACKS = ["camera", "mic", "screen-1"];

/** The statuses of an interview that ended (it is evaluated afterwards). */
const ENDED = ["completed", "evaluating", "evaluated"];

/** Every wanted track has segments, all of them acknowledged, with no number skipped. */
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
  }
  return { ok: problems.length === 0, problems };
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
