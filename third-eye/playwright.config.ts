import { defineConfig, devices } from "@playwright/test";

/** The page with stand-ins for the room (`vite --mode e2e`), and the page as it ships. */
const PAGE = "http://127.0.0.1:5176";
const SHIPPED = "http://127.0.0.1:5175";

// Firefox can't emulate a phone's viewport scaling (`isMobile`), so it gets a phone's size,
// touch and user agent.
const FIREFOX_ANDROID = {
  browserName: "firefox",
  viewport: { width: 412, height: 839 },
  hasTouch: true,
  userAgent: "Mozilla/5.0 (Android 15; Mobile; rv:150.0) Gecko/150.0 Firefox/150.0",
} as const;

/**
 * The phone page in the engines phones use (ADR-0008, C9):
 *
 * - `page.spec.ts`: the whole journey with stand-ins for the phone's cameras, the pairing service
 *   and the room, in WebKit as an iPhone, Chromium as a Pixel and Firefox for Android;
 * - `streaming.spec.ts`: real WebRTC to a real LiveKit, in Chromium and Firefox with their own
 *   fake cameras. Playwright's WebKit has no WebRTC, so a real iPhone covers that part.
 */
export default defineConfig({
  testDir: "./e2e",
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"]],
  timeout: 90_000,
  // One browser at a time: these run on the developer's own PC, beside everything else.
  workers: 1,
  use: { trace: "retain-on-failure" },
  projects: [
    {
      name: "iphone",
      testMatch: "page.spec.ts",
      use: { ...devices["iPhone 15"], baseURL: PAGE },
    },
    {
      name: "pixel",
      testMatch: "page.spec.ts",
      use: { ...devices["Pixel 7"], baseURL: PAGE },
    },
    {
      name: "firefox-android",
      testMatch: "page.spec.ts",
      use: { ...FIREFOX_ANDROID, baseURL: PAGE },
    },
    {
      name: "pixel-streaming",
      testMatch: "streaming.spec.ts",
      use: {
        ...devices["Pixel 7"],
        baseURL: SHIPPED,
        permissions: ["camera"],
        launchOptions: {
          args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        },
      },
    },
    {
      name: "firefox-streaming",
      testMatch: "streaming.spec.ts",
      use: {
        ...FIREFOX_ANDROID,
        baseURL: SHIPPED,
        launchOptions: {
          firefoxUserPrefs: {
            "media.navigator.streams.fake": true,
            "media.navigator.permission.disabled": true,
            "media.peerconnection.ice.loopback": true,
          },
        },
      },
    },
  ],
  webServer: [
    {
      command:
        "vite build --mode e2e --outDir node_modules/.e2e --emptyOutDir && " +
        "vite preview --mode e2e --outDir node_modules/.e2e --host 127.0.0.1 --port 5176 --strictPort",
      url: PAGE,
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      command: "vite build && vite preview --host 127.0.0.1 --port 5175 --strictPort",
      url: SHIPPED,
      reuseExistingServer: false,
      timeout: 180_000,
    },
  ],
});
