import { type ChildProcess, execFileSync, spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, type Locator, type Page, test } from "@playwright/test";
import { RECRUITER, seedPassword, signedIn } from "./support";

/**
 * Recordings from end to end (C9): segments in the formats the desktop and the phone make, in blob
 * storage, assembled by the media worker with ffmpeg, and played by a real browser in the review.
 * `hv interview-sim --hard-recordings` records half a minute in five slots of six seconds, each in
 * its own colour on every camera and screen, so recordings that are in step show one colour:
 *
 *     slot              0     1     2     3     4
 *     camera            red   green (late) yellow magenta
 *     screen-1          red   green blue  (lost) magenta
 *     screen-2          one segment nothing can play
 *     mic               all five
 *     third-eye-1             green blue  yellow magenta
 *
 * Skipped only where there is no ffmpeg (`uv run hv ffmpeg`). Playwright's own Chromium can't play
 * H.264, which the screen recordings are; `HV_E2E_CHANNEL=msedge` (or `chrome`) runs this in a
 * browser that can, and then the screens' pictures are checked too.
 */
const REPO = fileURLToPath(new URL("../../../", import.meta.url));
const API = process.env.HV_E2E_API_URL ?? "http://127.0.0.1:8000";
const uv = process.env.HV_UV ?? "uv";
const channel = process.env.HV_E2E_CHANNEL;

const SLOT_MS = 6_000;
const COLOURS = {
  red: [255, 0, 0],
  green: [0, 128, 0],
  blue: [0, 0, 255],
  yellow: [255, 255, 0],
  magenta: [255, 0, 255],
} as const;
type Colour = keyof typeof COLOURS;
const SLOTS: readonly Colour[] = ["red", "green", "blue", "yellow", "magenta"];

test.use({ actionTimeout: 20_000, ...(channel ? { channel } : {}) });

/** Where the worker looks too: the one named, the one of `hv ffmpeg`, the one on PATH. */
function hasFfmpeg(): boolean {
  const ours = `${REPO}.ci-local/ffmpeg/ffmpeg`;
  return [process.env.HV_FFMPEG_PATH, `${ours}.exe`, ours, "ffmpeg"].some((path) => {
    if (!path) return false;
    try {
      execFileSync(path, ["-version"], { stdio: "ignore" });
      return true;
    } catch {
      return false;
    }
  });
}

/** The simulated interview: over, with one camera segment still to come. */
class Simulator {
  private output = "";
  private readonly process: ChildProcess;
  private readonly over: Promise<number | null>;

  constructor() {
    this.process = spawn(
      uv,
      ["run", "hv", "interview-sim", "--persona", "partial", "--api", API, "--hard-recordings"],
      { cwd: REPO, stdio: ["pipe", "pipe", "pipe"] },
    );
    for (const stream of [this.process.stdout, this.process.stderr]) {
      stream?.on("data", (data: Buffer) => {
        this.output += data.toString();
      });
    }
    this.over = new Promise((resolve) => {
      this.process.on("exit", resolve);
    });
  }

  async interviewId(): Promise<string> {
    await expect
      .poll(() => this.output.includes("late_segment=waiting") || this.process.exitCode !== null, {
        timeout: 240_000,
      })
      .toBe(true);
    const id = this.output.match(/^interview_id=([0-9a-f-]{36})/m)?.[1];
    if (!id || this.process.exitCode !== null) throw new Error(`no interview: ${this.output}`);
    return id;
  }

  /** The candidate's computer sends the segment it still held. */
  async sendTheLateOne(): Promise<void> {
    this.process.stdin?.end("\n");
    expect(await this.over, this.output).toBe(0);
  }

  stop(): void {
    this.process.kill();
  }
}

interface Track {
  track: string;
  status: string;
  started_at: string | null;
  duration_ms: number | null;
  url: string | null;
  timeline: { segments: { seq: number; started_at: string; file_offset_ms: number }[] } | null;
}

interface Media {
  anchor: string;
  tracks: Track[];
}

async function media(page: Page, interview: string): Promise<Media> {
  const answer = await page.request.get(`/api/v1/interviews/${interview}/review/media`);
  expect(answer.status()).toBe(200);
  return (await answer.json()) as Media;
}

const of = (all: Media, name: string): Track | undefined =>
  all.tracks.find((track) => track.track === name);

/** Waits until the worker has finished with every track. */
async function assembled(page: Page, interview: string, cameraSegments: number): Promise<Media> {
  await expect
    .poll(
      async () => {
        const all = await media(page, interview);
        return [
          of(all, "camera")?.timeline?.segments.length,
          of(all, "screen-1")?.timeline?.segments.length,
          of(all, "mic")?.timeline?.segments.length,
          of(all, "third-eye-1")?.status,
          of(all, "screen-2")?.status,
        ];
      },
      { timeout: 180_000, intervals: [2_000] },
    )
    .toEqual([cameraSegments, 4, 5, "assembled", "failed"]);
  return media(page, interview);
}

/** The review player on one page, driven as a reviewer does. */
class Player {
  readonly region: Locator;
  private readonly position: Locator;

  constructor(
    page: Page,
    private readonly blank: Page,
    private readonly recordingBegan: number,
  ) {
    this.region = page.getByRole("region", { name: "Recordings" });
    this.position = this.region.getByRole("slider", { name: "Position in the interview" });
  }

  figure = (track: string): Locator => this.region.locator(`[data-track="${track}"]`);

  /** Jumps to `seconds` into the recording. */
  async seek(seconds: number): Promise<void> {
    // The slider moves in whole seconds of the interview; the recording began a little after it.
    const offset = Math.round(this.recordingBegan / 1000 + seconds) * 1000;
    await this.position.fill(String(offset));
  }

  async show(label: string): Promise<void> {
    await this.region.getByRole("button", { name: label, exact: true }).click();
  }

  /** The colour in the middle of the picture on the stage, or null when it is none of ours. */
  async colour(track: string): Promise<Colour | null> {
    const picture = (await this.figure(track).screenshot()).toString("base64");
    // Read on another page: this one's content policy doesn't allow a picture made by a test.
    const [r, g, b] = await this.blank.evaluate(async (data) => {
      const image = new Image();
      image.src = `data:image/png;base64,${data}`;
      await image.decode();
      const canvas = document.createElement("canvas");
      [canvas.width, canvas.height] = [image.width, image.height];
      const pen = canvas.getContext("2d") as CanvasRenderingContext2D;
      pen.drawImage(image, 0, 0);
      const pixel = pen.getImageData(image.width / 2, image.height / 2, 1, 1).data;
      return [pixel[0] ?? 0, pixel[1] ?? 0, pixel[2] ?? 0] as const;
    }, picture);
    const near = SLOTS.find((name) =>
      COLOURS[name].every((value, index) => Math.abs(value - ([r, g, b][index] ?? 0)) < 70),
    );
    return near ?? null;
  }

  async expectColour(track: string, colour: Colour): Promise<void> {
    await expect.poll(() => this.colour(track), { message: `${track} shows` }).toBe(colour);
  }

  /** Each file's place, in seconds; files that couldn't be loaded aren't there. */
  places(): Promise<Record<string, { at: number; paused: boolean }>> {
    return this.region.evaluate((region) =>
      Object.fromEntries(
        [...region.querySelectorAll("[data-track]")].flatMap((figure) => {
          const file = figure.querySelector<HTMLMediaElement>("video, audio");
          const name = figure.getAttribute("data-track") ?? "";
          return file ? [[name, { at: file.currentTime, paused: file.paused }]] : [];
        }),
      ),
    );
  }

  play = () => this.region.getByRole("button", { name: "Play" }).click();
  pause = () => this.region.getByRole("button", { name: "Pause" }).click();
}

const middle = (slot: number) => (slot * SLOT_MS + SLOT_MS / 2) / 1000;

test("a reviewer watches every recording in step, over a gap, a lost file and a late segment", async ({
  page,
  context,
}, info) => {
  test.skip(!hasFfmpeg(), "ffmpeg isn't installed: uv run hv ffmpeg");
  test.setTimeout(600_000);
  const simulator = new Simulator();
  try {
    const interview = await simulator.interviewId();
    await signedIn(page, RECRUITER, seedPassword());
    const before = await assembled(page, interview, 4);
    const began = Date.parse(before.tracks.find((t) => t.track === "mic")?.started_at ?? "");
    const blank = await context.newPage();
    await page.bringToFront();
    const player = new Player(page, blank, began - Date.parse(before.anchor));
    const h264 = await page.evaluate(
      () => document.createElement("video").canPlayType('video/mp4; codecs="avc1.42E01E"') !== "",
    );
    if (!h264) {
      info.annotations.push({
        type: "not checked",
        description: "the screen's picture: this browser has no H.264 (set HV_E2E_CHANNEL)",
      });
    }
    const open = async () => {
      await page.goto(`/evaluation?interview=${interview}&tab=conversation`);
      // The page finds the interview's job first, and opens it there.
      await expect(player.region).toBeVisible({ timeout: 20_000 });
      await expect
        .poll(async () => Object.keys(await player.places()).sort())
        .toEqual(["camera", "mic", ...(h264 ? ["screen-1"] : []), "third-eye-1"].sort());
    };
    await open();

    // The file nothing can play is said to be, and costs the others nothing.
    await player.show("Screen 2");
    await expect(player.figure("screen-2")).toContainText("couldn't be loaded");

    // Wherever the reviewer jumps, every recording shows that moment.
    for (const slot of [4, 1]) {
      await player.seek(middle(slot));
      await player.show("Camera");
      await player.expectColour("camera", SLOTS[slot] as Colour);
      await player.show("Third-eye camera");
      await player.expectColour("third-eye-1", SLOTS[slot] as Colour);
      if (h264) {
        await player.show("Screen 1");
        await player.expectColour("screen-1", SLOTS[slot] as Colour);
      }
    }

    // Before the phone joined, and in the screen's lost segment, there is nothing, and it says so.
    await player.seek(middle(0));
    await player.show("Third-eye camera");
    await expect(player.figure("third-eye-1")).toContainText("Nothing recorded here");
    if (h264) {
      await player.seek(middle(3));
      await player.show("Screen 1");
      await expect(player.figure("screen-1")).toContainText("Nothing recorded here");
    }

    // Playing over the camera's gap: the clock runs on with the others, and the camera comes back
    // in step. (Its file has no gap: 12 s in is already the fourth slot.)
    await player.seek(10);
    await player.show("Camera");
    await player.play();
    await expect(player.figure("camera")).toContainText("Nothing recorded here", {
      timeout: 15_000,
    });
    const inTheGap = await player.places();
    expect(inTheGap.camera?.paused).toBe(true);
    expect(inTheGap.mic?.paused).toBe(false);
    await expect(player.figure("camera")).not.toContainText("Nothing recorded here", {
      timeout: 15_000,
    });
    await player.expectColour("camera", "yellow");
    await page.waitForTimeout(1_500);
    const after = await player.places();
    const phoneMoment = (after["third-eye-1"]?.at ?? 0) + 6;
    expect(Math.abs((after.mic?.at ?? 0) - phoneMoment)).toBeLessThan(0.6);
    expect(Math.abs((after.camera?.at ?? 0) + 6 - phoneMoment)).toBeLessThan(0.6);
    await player.pause();
    const stopped = await player.places();
    expect(Object.values(stopped).every((file) => file.paused)).toBe(true);

    // The last segment arrives from the candidate's computer: the camera is put together again.
    await simulator.sendTheLateOne();
    const complete = await assembled(page, interview, 5);
    expect(of(complete, "camera")?.duration_ms).toBe(5 * SLOT_MS);
    await open();
    await player.seek(middle(2));
    await player.show("Camera");
    await player.expectColour("camera", "blue");
    await expect(player.figure("camera")).not.toContainText("Nothing recorded here");

    // Played to its end, the review stops there.
    await player.seek(27);
    await player.play();
    await expect(player.region.getByRole("button", { name: "Play" })).toBeVisible({
      timeout: 20_000,
    });
  } finally {
    simulator.stop();
  }
});
