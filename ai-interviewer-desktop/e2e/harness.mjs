// What the end-to-end runs share (e2e/run.mjs, e2e/drills.mjs): the debug app, tauri-driver and
// the fake camera and microphone.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { powershell } from "../scripts/powershell.mjs";
import { Session } from "./webdriver.mjs";

export const appRoot = dirname(dirname(fileURLToPath(import.meta.url)));
export const application = join(appRoot, "src-tauri", "target", "debug", "AI-Interview.exe");

/** Debug builds then open WebView2's fake camera and microphone. (WEBVIEW2_ADDITIONAL_BROWSER_
 * ARGUMENTS can't do it: msedgedriver replaces that variable with its own switches.) */
export const FAKE_MEDIA_ENV = { HV_DESKTOP_FAKE_MEDIA: "1" };

/**
 * Starts the app under WebDriver, and ends it at once unless its running browser process was
 * given the fake devices: no test run may open this computer's real camera or microphone.
 */
export async function startWithFakeMedia(server, app = application) {
  const session = await Session.start(server, app);
  const found = powershell(
    "$apps = @(Get-CimInstance Win32_Process -Filter \"Name='AI-Interview.exe'\" | " +
      "Where-Object { $_.ExecutablePath -ieq $env:HV_ARG_APP } | ForEach-Object { $_.ProcessId }); " +
      "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | " +
      "Where-Object { $apps -contains $_.ParentProcessId } | ForEach-Object { $_.CommandLine }",
    { APP: app },
  );
  const browsers = (found.stdout ?? "").split(/\r?\n/).filter(Boolean);
  if (
    browsers.length === 0 ||
    !browsers.every((line) => line.includes("--use-fake-device-for-media-stream"))
  ) {
    await session.end();
    throw new Error("the app isn't on the fake camera and microphone: stopped before any access");
  }
  return session;
}

export function findTauriDriver() {
  if (process.env.TAURI_DRIVER) return process.env.TAURI_DRIVER;
  const installed = join(homedir(), ".cargo", "bin", "tauri-driver.exe");
  return existsSync(installed) ? installed : "tauri-driver";
}

/** The debug app with its webview embedded (a plain `cargo build` exe loads the dev server). */
export function buildDebugApp() {
  console.log("Building the debug app (the webview is embedded; no installer)…");
  const cli = createRequire(import.meta.url).resolve("@tauri-apps/cli/tauri.js");
  const built = spawnSync(process.execPath, [cli, "build", "--debug", "--no-bundle"], {
    cwd: appRoot,
    stdio: "inherit",
    // The updater needs no key here: nothing is bundled.
    env: { ...process.env, CI: "true" },
  });
  if (built.status !== 0) throw new Error("the debug build failed");
}

/** Builds the debug app unless `--skip-build` was given and it exists. */
export function ensureDebugApp(argv = process.argv) {
  if (!argv.includes("--skip-build") || !existsSync(application)) buildDebugApp();
}

export async function driverIsUp(port) {
  try {
    return (await fetch(`http://127.0.0.1:${port}/status`)).ok;
  } catch {
    return false;
  }
}
