import { statSync } from "node:fs";
import { defineConfig } from "@playwright/test";
import { slower } from "./e2e/whole-path/speed";

/**
 * The whole path once, from adding a recruiter to deleting the candidate's data (audit Q45,
 * ADR-0165). Run it with `uv run hv whole-path`: that starts everything the path needs, and
 * says where it is.
 */
const { HV_GATEWAY_PORT, HV_WEB_PORT, HV_API_INTERNAL_URL, HV_LOAD_ALIVE } = process.env;
if (!HV_GATEWAY_PORT || !HV_WEB_PORT || !HV_API_INTERNAL_URL || !HV_LOAD_ALIVE) {
  throw new Error("Run this suite with `uv run hv whole-path`.");
}

// The run touches this file every second. When it is gone the run is over, however it ended, and
// nothing of this side may stay behind: on Windows, stopping `pnpm` leaves its children.
const alive = HV_LOAD_ALIVE;
setInterval(() => {
  const touched = statSync(alive, { throwIfNoEntry: false })?.mtimeMs ?? 0;
  if (Date.now() - touched <= 30_000) return;
  console.error("Stopped: the run that started this suite is gone.");
  process.exit(1);
}, 2_000).unref();

const second = 1_000 * slower();

export default defineConfig({
  testDir: "./e2e/whole-path",
  workers: 1,
  fullyParallel: false,
  forbidOnly: true,
  // It passes or it doesn't: a second try would hide what happens now and then.
  retries: 0,
  reporter: [["list", { printSteps: true }]],
  outputDir: `${process.env.HV_WHOLE_PATH_FOLDER}/failed`,
  timeout: 40 * 60_000,
  expect: { timeout: 20 * second },
  use: {
    // Edge is on every Windows PC, and records H.264 as the candidates' browsers do.
    channel: process.env.HV_E2E_CHANNEL ?? "msedge",
    viewport: { width: 1366, height: 860 },
    launchOptions: {
      args: [
        "--host-resolver-rules=MAP *.hirevion.localhost 127.0.0.1",
        // A made-up camera and screen: neither the owner's face nor their desktop is recorded.
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        "--autoplay-policy=no-user-gesture-required",
        "--mute-audio",
        // Face tracking on the processor alone would leave the recording no time.
        "--ignore-gpu-blocklist",
        "--enable-gpu",
      ],
    },
    actionTimeout: 20 * second,
    navigationTimeout: 45 * second,
  },
  webServer: [
    {
      command: `next start -H 127.0.0.1 -p ${HV_WEB_PORT}`,
      url: `http://127.0.0.1:${HV_WEB_PORT}/login`,
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "node e2e/auth/gateway.mjs",
      url: `http://127.0.0.1:${HV_GATEWAY_PORT}/login`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
