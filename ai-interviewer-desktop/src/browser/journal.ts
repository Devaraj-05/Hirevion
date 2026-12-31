/**
 * The browser version's own log (ADR-0174), as `src-tauri/src/app/journal.rs` keeps the app's:
 * codes and names of parts, never what somebody said, with personal data removed line by line.
 * It is kept a week in this browser's own database, so a reload doesn't lose it, and leaves the
 * computer only when the candidate sends it.
 */

import type { Notes } from "./database";

const KEY = "log";
const KEPT_MS = 7 * 24 * 60 * 60 * 1000;
const KEPT = 60_000;
const LINE_MAX = 400;

const RULES: readonly [RegExp, string][] = [
  [/\beyJ[\w-]{5,}\.[\w-]{5,}\.[\w-]*/g, "[token]"],
  [/\brt_[\w-]{8,}/g, "[token]"],
  [/\b(bearer|dpop|basic)\s+[\w.~+/=-]{8,}/gi, "$1 [token]"],
  [
    /\b(access_token|refresh_token|id_token|token|password|passwd|secret|api[_-]?key|authorization|cookie|otp)\b(["']?\s*[:=]\s*["']?)[^\s"',;&})\]]+/gi,
    "$1$2[redacted]",
  ],
  [/[\w.%+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+/gi, "[email]"],
  [/([a-z]:[\\/]+users[\\/]+|\/users\/|\/home\/)[^\\/:*?<>|"'\r\n]+/gi, "$1[user]"],
  [/\b\d{1,3}(?:\.\d{1,3}){3}\b/g, "[ip]"],
  [/\b[\w-]{40,}\b/g, "[redacted]"],
];

export function scrub(text: string): string {
  return RULES.reduce((clean, [pattern, instead]) => clean.replace(pattern, instead), text);
}

export interface Journal {
  note: (line: string) => void;
  text: () => string;
}

/** Goes on with what an earlier page wrote down, without what is too old. */
export async function openJournal(
  notes: Notes | null,
  now: () => number = Date.now,
): Promise<Journal> {
  const before = await notes?.get<string>(KEY).catch(() => null);
  let kept = (before ?? "")
    .split("\n")
    .filter((line) => now() - Date.parse(line.split(" ", 1)[0] ?? "") <= KEPT_MS)
    .join("\n");
  let last = "";
  let repeated = 0;
  let saving = false;
  let changed = false;

  // One write at a time, and the newest text after it: a browser that refuses keeps it in memory.
  const save = async () => {
    changed = true;
    if (saving) return;
    saving = true;
    while (changed) {
      changed = false;
      await notes?.put(KEY, kept).catch(() => undefined);
    }
    saving = false;
  };
  const write = (line: string) => {
    kept = kept ? `${kept}\n${line}` : line;
    if (kept.length > KEPT) kept = kept.slice(kept.indexOf("\n", kept.length - KEPT) + 1);
    void save();
  };
  const sayRepeated = (at: string) => {
    if (repeated > 0) write(`${at} (the line above, ${repeated} more times)`);
    repeated = 0;
  };

  return {
    note(text) {
      const line = scrub(text.replace(/\s+/g, " ").trim()).slice(0, LINE_MAX);
      if (!line) return;
      // What fails every few seconds would push out everything else.
      if (line === last) {
        repeated += 1;
        return;
      }
      const at = new Date(now()).toISOString();
      sayRepeated(at);
      write(`${at} ${line}`);
      last = line;
    },
    text() {
      sayRepeated(new Date(now()).toISOString());
      return kept;
    },
  };
}
