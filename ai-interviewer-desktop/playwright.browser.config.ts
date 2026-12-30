import { defineConfig, devices } from "@playwright/test";

/**
 * An interview in a browser (ADR-0164) from sign-in to the last segment, in the engines that have
 * WebRTC: Chromium (Chrome and Edge) and Firefox, each with its own made-up camera and microphone.
 * The page is the built one (`pnpm build:browser` first); the server's side is
 * `e2e/browser/service.ts`. Playwright's WebKit has no WebRTC, so Safari needs a real Mac.
 */
export default defineConfig({
  testDir: "./e2e/browser",
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"]],
  // Recording takes ten-second pieces, and the network check measures for as long.
  timeout: 300_000,
  expect: { timeout: 20_000 },
  // One browser at a time: these run on the developer's own PC, beside everything else.
  workers: 1,
  use: {
    // A trace takes a picture of every change, which slows the recording that is being tested.
    screenshot: "only-on-failure",
    viewport: { width: 1280, height: 800 },
    actionTimeout: 60_000,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The whole browser, which uses the computer's graphics as a candidate's does. The small
        // headless one draws on the processor, and face tracking leaves the recording no time.
        channel: "chromium",
        permissions: ["camera", "microphone"],
        launchOptions: {
          args: [
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required",
            "--ignore-gpu-blocklist",
            "--enable-gpu",
          ],
        },
      },
    },
    {
      name: "firefox",
      // On a busy Windows PC, Firefox now and then stands still for up to a minute when it opens
      // the camera, the microphone or the sound. The spec says so when it happens, and a run that
      // needed the second try is reported as flaky.
      retries: 1,
      use: {
        ...devices["Desktop Firefox"],
        launchOptions: {
          firefoxUserPrefs: {
            "media.navigator.streams.fake": true,
            "media.navigator.permission.disabled": true,
            "media.autoplay.default": 0,
          },
        },
      },
    },
  ],
});
