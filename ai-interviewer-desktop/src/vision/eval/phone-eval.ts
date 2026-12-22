import type { VisionConfig } from "../config";
import { flushEngine, initialEngineState, type SignalEvent, stepEngine } from "../engine";
import type { ObjectWorkerLike } from "../phone-watch";
import { PhoneWatch } from "../phone-watch";
import type { FaceObservation } from "../types";

/**
 * Replays the phone scores the detector gave to a video through the desktop's own phone check
 * (`PhoneWatch`) and rule engine, once per candidate setting, so `hv eval-vision` measures what
 * the app would report instead of a copy of its rules (C9).
 */

/** A video as the detector saw it: its best phone score at each look, the looks 1 s apart. */
export interface PhoneClip {
  id: string;
  looks: readonly number[];
}

export interface PhoneSetting {
  /** A phone counts from this score. */
  score: number;
  /** And is reported once it has been there this long. */
  holdMs: number;
}

/** An episode's start and end, in seconds from the start of the video. */
export type Episode = readonly [start: number, end: number];

const LOOK_MS = 1_000;
/** The face module's lowest frame rate: the fewest frames a look can be seen in. */
const FRAME_MS = 200;

/** A worker that answers each look at once with the score it was given. */
class ScriptedWorker implements ObjectWorkerLike {
  onmessage: ObjectWorkerLike["onmessage"] = null;
  score = 0;
  postMessage(): void {
    const box = { x: 0, y: 0, width: 1, height: 1 };
    const detections = this.score > 0 ? [{ label: "cell phone", score: this.score, box }] : [];
    const data = { type: "detections", detections, width: 1, height: 1 } as const;
    this.onmessage?.(new MessageEvent("message", { data }));
  }
  terminate(): void {}
}

/** One face, well placed and looking at the screen: nothing else for the engine to report. */
const calm = (t: number, phone: number | null): FaceObservation => ({
  t,
  faces: [{ x: 0.4, y: 0.3, width: 0.2, height: 0.35, score: 0.9 }],
  frame: { meanLuma: 0.5, stdLuma: 0.2, edgeEnergy: 0.05 },
  gaze: null,
  phone,
});

export async function phoneEpisodes(
  clip: PhoneClip,
  setting: PhoneSetting,
  base: VisionConfig,
): Promise<Episode[]> {
  const config: VisionConfig = {
    ...base,
    phoneMinScore: setting.score,
    signals: { ...base.signals, PHONE_DETECTED: { critical_after_ms: setting.holdMs } },
  };
  let now = 0;
  const worker = new ScriptedWorker();
  const picture = { width: 1, height: 1, close: () => {} } as ImageBitmap;
  const watch = new PhoneWatch({ grab: async () => picture }, worker, () => now);
  const found: Episode[] = [];
  const note = (events: readonly SignalEvent[]) => {
    for (const event of events) {
      if (event.signal !== "PHONE_DETECTED") continue;
      const from = event.startedAtMs / 1000;
      if (event.phase !== "started") found.pop();
      found.push([from, from + event.durationMs / 1000]);
    }
  };
  let state = initialEngineState();
  const end = clip.looks.length * LOOK_MS;
  for (; now < end; now += FRAME_MS) {
    if (now % LOOK_MS === 0) {
      worker.score = clip.looks[now / LOOK_MS] ?? 0;
      await watch.look();
    }
    const step = stepEngine(state, calm(now, watch.score()), config);
    state = step.state;
    note(step.events);
  }
  watch.stop();
  // A phone still there when the video ends was there until then.
  note(flushEngine(state).events);
  return found;
}

/** Every video's episodes under every setting: `result[id][setting]`. */
export async function replayPhones(
  clips: readonly PhoneClip[],
  settings: readonly PhoneSetting[],
  base: VisionConfig,
): Promise<Record<string, Episode[][]>> {
  const result: Record<string, Episode[][]> = {};
  for (const clip of clips) {
    result[clip.id] = await Promise.all(
      settings.map((setting) => phoneEpisodes(clip, setting, base)),
    );
  }
  return result;
}
