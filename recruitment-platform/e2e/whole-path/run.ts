import { readFileSync } from "node:fs";
import { join } from "node:path";

/** What `hv whole-path` started and made for this walk (tools/devcli, whole_path.py). */

const need = (name: string): string => {
  const value = process.env[name];
  if (!value) throw new Error(`Run this suite with \`uv run hv whole-path\`: ${name} is missing.`);
  return value;
};

const front = need("HV_GATEWAY_PORT");
export const APP = `http://app.hirevion.localhost:${front}`;
export const PORTAL = `http://candidate.hirevion.localhost:${front}`;
export const INTERVIEW = `${PORTAL}/interview`;
export const MAILPIT = need("HV_MAILPIT_URL");
export const FOLDER = need("HV_WHOLE_PATH_FOLDER");
const [from, to] = need("HV_WHOLE_PATH_LINE").split(":").map(Number);
/** The candidate's way to the media server: the port their browser is told, and the real one. */
export const LINE = { from: from ?? 0, to: to ?? 0 };
/** The interview lasts its full time, instead of ending when the candidate asks to stop. */
export const WHOLE_CLOCK = process.env.HV_WHOLE_PATH_FULL === "true";

export interface Someone {
  name: string;
  email: string;
  resume: string;
}

interface MadeUp {
  mark: string;
  job: { title: string; description: string };
  /** From the best fit for the job to the worst. */
  people: [Someone, Someone, Someone];
  /** A right answer to the coding question. */
  code: string;
}

const read = <T>(...path: string[]): T =>
  JSON.parse(readFileSync(join(FOLDER, ...path), "utf8")) as T;

export const made = read<MadeUp>("set", "set.json");
export const madeFile = (name: string): string => join(FOLDER, "set", name);

export interface Sentence {
  text: string;
  /** The sound, a WAV file in base64. */
  sound: string;
}

const voice = read<Record<string, { file: string; text: string }>>("voice", "voice.json");

export function sentence(name: string): Sentence {
  const one = voice[name];
  if (!one) throw new Error(`the candidate has no words called ${name}`);
  return { text: one.text, sound: readFileSync(join(FOLDER, "voice", one.file), "base64") };
}
