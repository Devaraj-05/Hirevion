// `pnpm --filter @hirevion/ai-interviewer-desktop e2e [-- --skip-build]`
//
// Runs the end-to-end test against the DEBUG build of the app on its stub backend:
//   1. builds the debug app with the webview embedded (skip with --skip-build; a plain
//      `cargo build` exe loads the dev server instead, so it is never reused);
//   2. finds msedgedriver for the installed WebView2 runtime, downloading it once;
//   3. starts `tauri-driver` (install once: `cargo install tauri-driver --locked`);
//   4. runs e2e/desktop.e2e.mjs, then stops the driver (always: see driver.mjs).
//
// The camera and microphone are WebView2's fake devices (debug-only HV_DESKTOP_FAKE_MEDIA=1);
// the run stops before any access if the app didn't get them (harness.mjs).
import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { withDriver } from "./driver.mjs";
import { ensureEdgeDriver } from "./edge-driver.mjs";
import {
  application,
  appRoot,
  driverIsUp,
  ensureDebugApp,
  FAKE_MEDIA_ENV,
  findTauriDriver,
} from "./harness.mjs";

const PORT = process.env.HV_E2E_PORT ?? "4444";

async function main() {
  if (process.platform !== "win32") throw new Error("the desktop app runs on Windows only.");
  ensureDebugApp();

  const nativeDriver = await ensureEdgeDriver();
  console.log(`msedgedriver: ${nativeDriver}`);

  const env = {
    ...process.env,
    HV_DESKTOP_STUB: "1",
    HV_DESKTOP_STUB_NATIVE: "1",
    ...FAKE_MEDIA_ENV,
    HV_E2E_APP: application,
    HV_E2E_PORT: PORT,
  };
  return withDriver(
    {
      command: findTauriDriver(),
      args: ["--port", PORT, "--native-driver", nativeDriver],
      env,
      ready: () => driverIsUp(PORT),
    },
    async () =>
      spawnSync(
        process.execPath,
        // `--probe`: measure the interview screen's CPU instead of running the test.
        process.argv.includes("--probe")
          ? [join(appRoot, "e2e", "cpu-probe.mjs")]
          : ["--test", join(appRoot, "e2e", "desktop.e2e.mjs")],
        { cwd: appRoot, env, stdio: "inherit" },
      ).status ?? 1,
  );
}

// Errors are caught here, after the driver has been stopped, so nothing exits past the cleanup.
process.exitCode = await main().catch((error) => {
  console.error(`\ne2e: ${error.message}`);
  return 1;
});
