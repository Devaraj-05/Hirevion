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
    trace: "retain-on-failure",
    viewport: { width: 1280, height: 800 },
    actionTimeout: 60_000,
  },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        permissions: ["camera", "microphone"],
        launchOptions: {
          args: [
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required",
          ],
        },
      },
    },
    {
      name: "firefox",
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
