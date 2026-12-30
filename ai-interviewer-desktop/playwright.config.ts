import { defineConfig, devices } from "@playwright/test";

const PAGE = "http://127.0.0.1:1421";

/**
 * The desktop app's own pages in a browser, with a stand-in for the Rust side (audit Q163): what
 * a screen reader, the keyboard and a zoomed window get. The app itself, with its native side, is
 * tested by `pnpm e2e` (WebDriver). The development server is used because the interview's
 * states come from the gallery, which a shipped build doesn't contain.
 */
export default defineConfig({
  testDir: "./e2e/pages",
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"]],
  timeout: 60_000,
  workers: 2,
  use: {
    ...devices["Desktop Edge"],
    channel: process.env.HV_E2E_CHANNEL ?? "msedge",
    baseURL: PAGE,
    viewport: { width: 1280, height: 800 },
    permissions: ["camera", "microphone"],
    launchOptions: {
      args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
    },
    trace: "retain-on-failure",
  },
  webServer: {
    command: "node scripts/copy-mediapipe.mjs && vite --host 127.0.0.1 --port 1421 --strictPort",
    url: PAGE,
    reuseExistingServer: !process.env.CI,
    timeout: 180_000,
  },
});
