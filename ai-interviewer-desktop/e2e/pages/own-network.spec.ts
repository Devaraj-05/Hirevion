import { expect, test } from "@playwright/test";

// MediaPipe finds the face and the phone in the candidate's own pictures. It reports to Google
// how it is used, once a minute, unless it is stopped (src/vision/own-network.ts).

/** The report's minute, made a second. */
const SOONER =
  "{ const each = self.setInterval; self.setInterval = (run, ms) => each(run, Math.min(ms, 1000)); }\n";

const WORKERS = {
  "face-worker": {
    model: "blaze_face",
    first: {
      type: "init",
      model: "face_detector",
      delegate: "CPU",
      minDetectionConfidence: 0.5,
      statsWidth: 32,
      statsHeight: 24,
      gaze: true,
    },
    frame: "t",
  },
  "object-worker": { model: "efficientdet", first: null, frame: "at" },
} as const;

for (const [name, { model, first, frame }] of Object.entries(WORKERS)) {
  test(`the ${name} finds what it looks for and tells nobody else`, async ({ page, context }) => {
    test.setTimeout(90_000);
    const asked: string[] = [];
    context.on("request", (request) => asked.push(request.url()));
    // Whatever would go out ends here: the test sends nothing either.
    await context.route(
      (url) => url.hostname !== "127.0.0.1",
      (route) => route.abort(),
    );
    await context.route(`**/src/vision/${name}.ts*`, async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, body: SOONER + (await response.text()) });
    });
    await page.goto("/");
    const answers = await page.evaluate(
      async ([path, init, time]) => {
        const worker = new Worker(path, { type: "module" });
        const heard: string[] = [];
        const next = () =>
          new Promise<string>((resolve, reject) => {
            worker.onerror = (event) => reject(new Error(event.message));
            worker.onmessage = ({ data }) => resolve(data.type);
          });
        if (init) {
          const ready = next();
          worker.postMessage(init);
          heard.push(await ready);
        }
        for (let n = 1; n <= 3; n += 1) {
          const bitmap = await createImageBitmap(new ImageData(320, 240));
          const seen = next();
          worker.postMessage({ type: "frame", bitmap, [time]: n * 200 }, [bitmap]);
          heard.push(await seen);
        }
        await new Promise((resolve) => setTimeout(resolve, 4_000));
        worker.terminate();
        return heard;
      },
      [`/src/vision/${name}.ts?worker_file&type=module`, first, frame] as const,
    );
    expect(answers).not.toContain("error");
    expect(answers.length).toBeGreaterThanOrEqual(3);
    expect(asked.some((url) => url.includes(model))).toBe(true);
    expect(asked.filter((url) => !url.startsWith("http://127.0.0.1:"))).toEqual([]);
  });
}
