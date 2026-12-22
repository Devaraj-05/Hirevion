import { FaceLandmarker, FilesetResolver } from "@mediapipe/tasks-vision";
import { AFTER_CLICK_MS } from "../calibration";
import { frameStats } from "../frame-stats";
import type { Spot, TrueLook } from "./gaze-eval";
import {
  type About,
  type RecordedFrame,
  recordedFrame,
  recordingFile,
  type Target,
  targets,
  trueLook,
} from "./recording-plan";
import { mulberry32 } from "./synthetic";

/**
 * The page behind `recorder.html`: records what `hv eval-gaze --recordings` measures. It is only
 * reachable from the development server (`pnpm dev`, then /src/vision/eval/recorder.html), and is
 * in no build. The face model and the time between two looks are the interview's own
 * (`face-worker.ts`).
 */

const LOOK_EVERY_MS = 150;
/** The eye check's five points: 32 px from the edges, 56 px across (`eye-step.tsx`). */
const INSET_PX = 32 + 28;
const WARM_UP_MS = 1_500;

function part<T extends HTMLElement>(id: string): T {
  const found = document.getElementById(id);
  if (!found) throw new Error(`#${id} is missing`);
  return found as T;
}

const [form, stage, dot, say, status, camera] = [
  part<HTMLFormElement>("about"),
  part("stage"),
  part<HTMLButtonElement>("dot"),
  part("say"),
  part("status"),
  part<HTMLVideoElement>("camera"),
];

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function loadLandmarker(): Promise<FaceLandmarker> {
  const files = await FilesetResolver.forVisionTasks("/node_modules/@mediapipe/tasks-vision/wasm");
  return FaceLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: "/models/face_landmarker.task", delegate: "CPU" },
    runningMode: "VIDEO",
    numFaces: 1,
    outputFaceBlendshapes: true,
  });
}

/** Looks at the camera until stopped; `frames` grows meanwhile. */
class Watcher {
  readonly frames: RecordedFrame[] = [];
  private readonly timer: ReturnType<typeof setInterval>;
  private readonly small = new OffscreenCanvas(32, 24).getContext("2d", {
    willReadFrequently: true,
  });

  constructor(private readonly landmarker: FaceLandmarker) {
    this.timer = setInterval(() => this.look(), LOOK_EVERY_MS);
  }

  private look(): void {
    if (!this.small) return;
    const t = performance.now();
    const seen = this.landmarker.detectForVideo(camera, t);
    const face = seen.faceLandmarks[0];
    if (!face) return;
    this.small.drawImage(camera, 0, 0, 32, 24);
    const { meanLuma } = frameStats(this.small.getImageData(0, 0, 32, 24).data, 32, 24);
    const shapes = seen.faceBlendshapes[0]?.categories ?? [];
    this.frames.push(recordedFrame(t, face, shapes, meanLuma));
  }

  stop(): void {
    clearInterval(this.timer);
  }
}

function place(at: Spot, words: string): void {
  dot.hidden = false;
  dot.style.left = `${at.x * 100}%`;
  dot.style.top = `${at.y * 100}%`;
  dot.textContent = words;
}

/** The eye check, as before an interview: look at each number and click it. */
async function eyeCheck(): Promise<number[]> {
  const x = INSET_PX / window.innerWidth;
  const y = INSET_PX / window.innerHeight;
  const spots = [
    { x, y },
    { x: 1 - x, y },
    { x: 1 - x, y: 1 - y },
    { x, y: 1 - y },
    { x: 0.5, y: 0.5 },
  ];
  const clicks: number[] = [];
  say.textContent = "Look at each number and click it.";
  for (const [index, spot] of spots.entries()) {
    place(spot, String(index + 1));
    await new Promise<void>((resolve) =>
      dot.addEventListener("click", () => resolve(), { once: true }),
    );
    clicks.push(performance.now());
    await pause(AFTER_CLICK_MS + 100);
  }
  return clicks;
}

async function show(target: Target): Promise<TrueLook> {
  const shownAt = performance.now();
  if (target.mark) {
    dot.hidden = true;
    const where = target.mark === "below" ? "below the screen" : `on the ${target.mark}`;
    say.textContent = `Look at the paper mark ${where} until this text goes away.`;
    tick();
  } else {
    say.textContent = "";
    place(target.at, String(1 + Math.floor(Math.random() * 9)));
  }
  await pause(target.forMs);
  if (target.mark) tick(); // they aren't looking at the screen: a sound calls them back
  return trueLook(target, shownAt);
}

function tick(): void {
  const audio = new AudioContext();
  const sound = audio.createOscillator();
  sound.frequency.value = 660;
  sound.connect(audio.destination);
  sound.start();
  sound.stop(audio.currentTime + 0.15);
}

function about(): About {
  const values = new FormData(form);
  const text = (name: string) => String(values.get(name) ?? "").trim();
  return {
    id: text("id"),
    tags: text("tags")
      .split(",")
      .map((tag) => tag.trim())
      .filter(Boolean),
    consent: text("consent"),
    source: "Recorded with recorder.html",
    screen: {
      widthCm: Number(text("width")),
      heightCm: Number(text("height")),
      distanceCm: Number(text("distance")),
      cameraAboveCm: Number(text("camera")),
    },
  };
}

function save(file: object, name: string): void {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(file)], { type: "application/json" }));
  link.download = `${name}.json`;
  link.click();
}

async function record(): Promise<void> {
  const who = about();
  status.textContent = "Starting the camera and the face model…";
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { width: 1280, height: 720 },
  });
  camera.srcObject = stream;
  let watching: Watcher | null = null;
  try {
    await camera.play();
    const landmarker = await loadLandmarker();
    await document.documentElement.requestFullscreen();
    stage.classList.add("on");
    watching = new Watcher(landmarker);
    await pause(WARM_UP_MS);
    const clicks = await eyeCheck();
    const checked = watching.frames.splice(0);
    say.textContent = "Now look at each number as it comes. Nothing to click.";
    dot.hidden = true;
    await pause(3_000);
    const looks: TrueLook[] = [];
    for (const target of targets(who.screen, mulberry32(Date.now())))
      looks.push(await show(target));
    save(recordingFile(who, { clicks, frames: checked }, watching.frames, looks), who.id);
    status.textContent = `Saved ${watching.frames.length} looks as ${who.id}.json. Next: uv run hv eval-gaze --recordings <file>`;
  } finally {
    watching?.stop();
    for (const track of stream.getTracks()) track.stop();
    stage.classList.remove("on");
    if (document.fullscreenElement) await document.exitFullscreen();
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  record().catch((error: unknown) => {
    status.textContent = `It stopped: ${String(error)}`;
  });
});
