import { type BrowserContext, expect, type Page, test } from "@playwright/test";
import { ALL_FORMATS, BufferSource, EncodedPacketSink, Input } from "mediabunny";
import { EMAIL, InterviewService, type Segment } from "./service";

/**
 * A whole interview in a browser: signing in, agreeing, the checks, the start, a reload in the
 * middle, a lost connection, the end, and the proof that the server has every piece of the
 * recording that was made.
 */

const TRACKS = ["screen-1", "camera", "mic"] as const;

let service: InterviewService;
/** What the page complained of. */
let warned: string[] = [];

test.beforeEach(async ({ page }) => {
  warned = [];
  page.on("console", (line) => {
    if (line.type() !== "log" && line.type() !== "info") warned.push(line.text());
  });
  page.on("pageerror", (error) => warned.push(String(error)));
  // A page that stood still is this computer's doing more often than the page's own.
  await page.addInitScript(() => {
    let last = Date.now();
    setInterval(() => {
      const still = Date.now() - last - 250;
      if (still > 2_000) console.warn(`the page stood still for ${still} ms`);
      last = Date.now();
    }, 250);
  });
  service = new InterviewService();
  await service.open();
});

test.afterEach(async ({ page }, info) => {
  const failed = info.status !== "passed";
  const shown = failed && !page.isClosed() ? await page.locator("body").innerText() : "";
  await page.close();
  await service.close();
  if (!failed) expect(service.problems).toEqual([]);
  else {
    console.log("the page:", shown);
    console.log("the server's side:", service.problems, service.calls, pieces(), warned);
  }
});

/** Every piece the server knows of, in the order they were recorded: to read when a test fails. */
function pieces(): string {
  const all = [...service.segments.values()].sort(
    (a, b) => Date.parse(a.started_at) - Date.parse(b.started_at),
  );
  const line = (one: Segment) =>
    `${one.track} ${one.seq}: ${Date.parse(one.started_at) - service.startedAt} +${one.duration_ms} ms, ` +
    `${one.bytes} bytes${one.acknowledged ? "" : ", not here"}`;
  return all.map(line).join("\n");
}

/** Firefox's made-up devices have no screen, and nothing can press its picker's button: a drawn
 * picture is shared instead. Like Firefox, it doesn't say what kind of picture it is. */
async function giveScreen(page: Page, browserName: string): Promise<void> {
  if (browserName !== "firefox") return;
  await page.addInitScript(() => {
    navigator.mediaDevices.getDisplayMedia = async () => {
      const canvas = document.createElement("canvas");
      Object.assign(canvas, { width: 1280, height: 720 });
      const paint = canvas.getContext("2d");
      setInterval(() => {
        if (!paint) return;
        paint.fillStyle = "#fff";
        paint.fillRect(0, 0, 1280, 720);
        paint.fillStyle = "#000";
        paint.font = "48px sans-serif";
        paint.fillText(new Date().toISOString(), 40, 360);
      }, 125);
      return canvas.captureStream(8);
    };
  });
}

const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click();

async function signIn(page: Page): Promise<void> {
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password", { exact: true }).fill("a made-up password");
  await press(page, "Sign in");
}

async function prepare(page: Page): Promise<void> {
  await press(page, "Get ready");
  await expect(page.getByRole("heading", { level: 2, name: "Terms and Conditions" })).toBeVisible();
  for (const box of await page.getByRole("checkbox").all()) await box.click();
  await press(page, "Continue");
  await press(page, "Allow access");
  await press(page, "Continue");
  // The checks run by themselves up to the screen, which needs the candidate.
  await press(page, "Choose screen");
  await page.getByRole("button", { name: "Yes, I heard it" }).click({ timeout: 90_000 });
}

/** The numbers this page still has to send, from its own store. */
const kept = (page: Page) =>
  page.evaluate(
    () =>
      new Promise<string[]>((resolve, reject) => {
        const opened = indexedDB.open("hirevion-interview");
        opened.onerror = () => reject(opened.error);
        opened.onsuccess = () => {
          const database = opened.result;
          const all = database.transaction("segments").objectStore("segments").getAllKeys();
          all.onsuccess = () => {
            database.close();
            resolve(all.result.map(String));
          };
        };
      }),
  );

const held = (track: string) => service.track(track).length;
const until = (one: Segment) => Date.parse(one.started_at) + one.duration_ms;

/** What is really in a file: whether it plays by itself, and how much of its time it covers. */
async function inside(one: Segment): Promise<{ key: boolean; packets: number; ms: number }> {
  const bytes = service.files.get(one.id);
  if (!bytes) throw new Error(`${one.track} ${one.seq} has no file`);
  const input = new Input({
    source: new BufferSource(new Uint8Array(bytes)),
    formats: ALL_FORMATS,
  });
  const track =
    one.track === "mic" ? await input.getPrimaryAudioTrack() : await input.getPrimaryVideoTrack();
  if (!track) throw new Error(`${one.track} ${one.seq} has nothing in it`);
  const found = { key: false, packets: 0, ms: 0 };
  let from = 0;
  for await (const packet of new EncodedPacketSink(track).packets(undefined, undefined, {
    metadataOnly: true,
  })) {
    if (found.packets === 0) {
      found.key = packet.type === "key";
      from = packet.timestamp;
    }
    found.packets += 1;
    found.ms = Math.round((packet.timestamp + packet.duration - from) * 1000);
  }
  return found;
}

async function offline(context: BrowserContext, away: boolean): Promise<void> {
  await context.setOffline(away);
}

test("an interview, with a reload and a lost connection in the middle", async ({
  page,
  context,
  browserName,
}) => {
  await giveScreen(page, browserName);
  await page.goto(`${service.page}/interview/`);
  await signIn(page);
  await prepare(page);

  // What was agreed to and what was checked, as the server got it.
  expect(service.consents).not.toBeNull();
  await expect.poll(() => service.checks).not.toBeNull();
  const checks = new Map(service.checks?.results.map((one) => [one.check, one]));
  expect(checks.get("screen_capture")).toMatchObject({
    status: "pass",
    ...(browserName === "firefox" ? { value: "surface-unknown" } : {}),
  });

  // Nothing of Windows is reported, not even as unknown.
  for (const check of ["webview2", "privacy", "media_foundation"]) {
    expect(checks.has(check)).toBe(false);
  }

  await press(page, "Start interview");
  await expect(page.getByText("Tell me about a service you kept running.")).toBeVisible();
  const startedAt = Date.now();
  await expect.poll(() => Math.min(...TRACKS.map(held)), { timeout: 60_000 }).toBeGreaterThan(0);

  // No token where a script could read it.
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
  expect(await page.evaluate(() => document.cookie)).not.toContain("refresh");
  expect(await page.evaluate(() => document.cookie)).toContain("__Host-hv_interview_csrf");

  // A reload in the middle: the same computer comes back by itself, and is asked for its screen.
  page.on("dialog", (dialog) => void dialog.accept());
  const before = new Map(TRACKS.map((track) => [track, held(track)]));
  await page.reload();
  await expect(page.getByText("Tell me about a service you kept running.")).toBeVisible({
    timeout: 60_000,
  });
  await press(page, "Choose screen");
  expect(service.starts).toBe(2);
  expect(service.keys.size).toBe(1);
  for (const track of TRACKS) {
    await expect
      .poll(() => held(track), { timeout: 60_000 })
      .toBeGreaterThan(before.get(track) ?? 0);
  }

  // The connection goes away: the recording goes on and waits on this computer.
  await offline(context, true);
  const arrived = service.track("camera").length;
  await expect.poll(async () => (await kept(page)).length, { timeout: 60_000 }).toBeGreaterThan(3);
  expect(service.track("camera").length).toBe(arrived);
  await offline(context, false);
  await expect.poll(() => held("camera"), { timeout: 90_000 }).toBeGreaterThan(arrived);

  // What went wrong is written down through the reload, and goes as it was read, or not at all.
  await press(page, "Help");
  await press(page, "Report a problem");
  const log = page.getByRole("log", { name: "This page's log" });
  await expect(log).toContainText("page: started");
  const read = (await log.innerText()).split("\n").slice(1).join("\n");
  expect(read.match(/page: started/g)).toHaveLength(2);
  expect(read).not.toContain("example.test");
  await expect(page.getByRole("button", { name: "Send the report" })).toBeDisabled();
  expect(service.reported).toBeNull();
  await page.getByRole("dialog").getByRole("checkbox").check();
  await press(page, "Send the report");
  await expect(page.getByText("IV-0042-1")).toBeVisible();
  expect(service.reported).toMatchObject({ agreed_to: "1", client: "browser", log: read });
  await press(page, "Done");
  // Not with Escape: Firefox takes that key to leave the full screen.
  await page.getByRole("dialog").getByRole("button", { name: "Close" }).last().click();

  // The end: the page says when it may be closed, and it is right.
  await press(page, "End interview");
  const endedAt = Date.now();
  await page
    .getByRole("alertdialog")
    .or(page.getByRole("dialog"))
    .getByRole("button", { name: "End interview" })
    .click();
  await expect(page.getByText("Interview submitted")).toBeVisible({ timeout: 60_000 });
  await expect(page.locator("[data-upload=done]")).toBeVisible({ timeout: 90_000 });
  expect(await kept(page)).toEqual([]);
  expect(service.status).toBe("completed");

  for (const track of TRACKS) {
    const segments = service.track(track);
    expect(segments.length, track).toBeGreaterThanOrEqual(3);
    // Every piece asked for arrived, and each number is a different piece.
    expect([...service.segments.values()].filter((one) => !one.acknowledged)).toEqual([]);
    expect(new Set(segments.map((one) => one.seq)).size).toBe(segments.length);
    // The reload skipped no number: the server would report it as a piece that got lost.
    expect(segments.map((one) => one.seq)).toEqual(segments.map((_, at) => at));
    // The start and the end are there, and the only hole is the reload's.
    const [first, last] = [segments[0], segments.at(-1)] as [Segment, Segment];
    expect(Date.parse(first.started_at) - startedAt, track).toBeLessThan(12_000);
    expect(endedAt - until(last), track).toBeLessThan(3_000);
    const holes = segments
      .slice(1)
      .map((one, at) => Date.parse(one.started_at) - until(segments[at] as Segment))
      .filter((ms) => ms > 1_500);
    expect(holes.length, `${track}: ${holes}`).toBeLessThanOrEqual(1);
    const files = await Promise.all(segments.map(inside));
    const sum = (all: number[]) => Math.round(all.reduce((one, two) => one + two, 0) / 1000);
    console.log(
      `${browserName} ${track}: ${segments.length} pieces, ${first.container}/${first.codec}, ` +
        `${sum(segments.map((one) => one.duration_ms))} s of ` +
        `${Math.round((endedAt - startedAt) / 1000)} s, the longest hole ${Math.max(0, ...holes)} ms; ` +
        `in the files ${sum(files.map((one) => one.ms))} s, ` +
        `${files.map((one) => one.packets).join("+")} packets`,
    );
    expect(files.every((one) => one.key && one.packets > 0)).toBe(true);
    // However busy the computer is, no sound is lost.
    if (track === "mic") {
      expect(sum(files.map((one) => one.ms))).toBeGreaterThanOrEqual(
        sum(segments.map((one) => one.duration_ms)) - 1,
      );
    }
  }
  // The monitoring said it saw through a browser, and never spoke of other programs.
  const names = new Set(service.events.map((one) => one.event));
  for (const name of [
    "BLOCKED_PROCESS_DETECTED",
    "CLIENT_INTEGRITY_WARNING",
    "UNEXPECTED_WINDOW",
  ]) {
    expect(names).not.toContain(name);
  }
  expect(service.beats.some((one) => one.screen === "capturing" && one.camera === "on")).toBe(true);
});

test("a phone is told to use a computer, before anything is asked of it", async ({ browser }) => {
  const phone = await browser.newContext({
    userAgent:
      "Mozilla/5.0 (Linux; Android 15; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36",
    viewport: { width: 412, height: 839 },
  });
  const page = await phone.newPage();
  await page.goto(`${service.page}/interview/`);
  await expect(page.getByRole("heading", { name: "Open this page on a computer" })).toBeVisible();
  await expect(page.getByLabel("Password")).toHaveCount(0);
  expect(service.calls).toEqual([]);
  await phone.close();
});

test("a browser without what an interview needs is named what it lacks", async ({ page }) => {
  await page.addInitScript(() => {
    Reflect.deleteProperty(window, "MediaRecorder");
    Reflect.deleteProperty(MediaDevices.prototype, "getDisplayMedia");
  });
  await page.goto(`${service.page}/interview/`);
  await expect(
    page.getByRole("heading", { name: "This browser can't hold your interview" }),
  ).toBeVisible();
  await expect(page.locator("body")).toContainText("screen sharing, recording");
  expect(service.calls).toEqual([]);
});

test("a second tab doesn't take the interview away from the first", async ({ page, context }) => {
  await page.goto(`${service.page}/interview/`);
  await expect(page.getByLabel("Email")).toBeVisible();
  const second = await context.newPage();
  await second.goto(`${service.page}/interview/`);
  await expect(
    second.getByRole("heading", { name: "Your interview is open in another tab" }),
  ).toBeVisible();
  await page.close();
  await expect(second.getByLabel("Email")).toBeVisible();
});
