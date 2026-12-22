/**
 * The interview's live transcript (C8-12, owner 2026-11-22): both voices, written as they are
 * spoken. LiveKit sends each utterance as a text stream on `lk.transcription`, named by its
 * segment (`lk.segment_id`): interim words replace each other, and the final words
 * (`lk.transcription_final`) stay. This replaces ADR-0044's 250-character caption.
 */

export type Speaker = "interviewer" | "candidate";

export interface Line {
  /** The segment it came from: later words for the same segment replace these. */
  id: string;
  speaker: Speaker;
  text: string;
  /** False while the words may still change. */
  final: boolean;
}

/** An interview's worth of turns; older lines leave the screen. */
export const TRANSCRIPT_MAX = 200;

export const SEGMENT_ID = "lk.segment_id";
export const SEGMENT_FINAL = "lk.transcription_final";
export const TRANSCRIBED_TRACK = "lk.transcribed_track_id";

/**
 * `lines` with `segment` written in: a known segment is replaced where it is (unless its final
 * words are already there), a new one goes at the end, and silence is skipped. Returns `lines`
 * itself when nothing changed.
 */
export function upsert(
  lines: readonly Line[],
  segment: Line,
  max: number = TRANSCRIPT_MAX,
): Line[] {
  const text = segment.text.replace(/\s+/g, " ").trim();
  const at = lines.findIndex((one) => one.id === segment.id);
  const known = at >= 0 ? lines[at] : undefined;
  if (!text || (known?.final && !segment.final)) return lines as Line[];
  const next = { ...segment, text };
  if (known) {
    const copy = [...lines];
    copy[at] = next;
    return copy;
  }
  return [...lines, next].slice(-max);
}

/**
 * Who said it. The candidate's own words come back from the interviewer agent, which sends them
 * on the candidate's identity or names the candidate's microphone track.
 */
export function speakerOf(
  sender: string,
  candidate: string,
  transcribedTrack: string | undefined,
  candidateTracks: readonly string[],
): Speaker {
  if (sender === candidate) return "candidate";
  if (transcribedTrack && candidateTracks.includes(transcribedTrack)) return "candidate";
  return "interviewer";
}

/** The most each subtitle row holds (C8-14): about three lines for the AI, two for the candidate. */
export const SUBTITLE_MAX = { interviewer: 260, candidate: 180 } as const;

export interface Subtitle {
  text: string;
  /** False while any of its words may still change. */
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
  return {
    text: tail(run.map((line) => line.text).join(" "), max),
    final: run.every((line) => line.final),
  };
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
  return {
    interviewer: row(lastTurn(lines), SUBTITLE_MAX.interviewer),
    candidate: row(candidate, SUBTITLE_MAX.candidate),
  };
}

/** The AI's latest turn: its last run of lines. */
function lastTurn(lines: readonly Line[]): readonly Line[] {
  const end = lines.findLastIndex((line) => line.speaker === "interviewer");
  let start = end;
  while (start > 0 && lines[start - 1]?.speaker === "interviewer") start -= 1;
  return end >= 0 ? lines.slice(start, end + 1) : [];
}

/** The AI's whole latest turn once its words are final, for a screen reader (C8-42): it used to
 * read the shortened caption. Empty while the AI is still speaking. */
export function spokenTurn(lines: readonly Line[]): string {
  const turn = lastTurn(lines);
  return turn.every((line) => line.final) ? turn.map((line) => line.text).join(" ") : "";
}

/** The newest words of whoever spoke last, on one line, for a coding question's bar (C8-42). */
export function latestCaption(
  lines: readonly Line[],
  max: number,
): { speaker: Line["speaker"]; text: string } | null {
  const last = lines.at(-1);
  return last ? { speaker: last.speaker, text: tail(last.text, max) } : null;
}

export function isFinalSegment(attributes: Record<string, string> | undefined): boolean {
  return attributes?.[SEGMENT_FINAL] === "true";
}
