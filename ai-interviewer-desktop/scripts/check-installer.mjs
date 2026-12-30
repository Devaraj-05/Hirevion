// Checks the installers `pnpm bundle` built (B5, ADR-0106):
//   pnpm --filter @hirevion/ai-interviewer-desktop check-installer [-- --target x64|arm64|all]
//
// For each target:
// - the app inside is built for it (its PE machine), and the installer and the app it installs
//   are signed (Authenticode), and so are the uninstaller and every other program it installs.
//   With HV_SIGN_REQUIRED=1 or `--release` each must be trusted by Windows, signed by
//   HV_SIGN_PUBLISHER and timestamped; otherwise the development certificate will do;
// - the updater signature (`-setup.exe.sig`) verifies against tauri.conf.json's public key;
// - the installer runs silently for this user into a temporary folder. On a PC of its own
//   architecture the app must then launch to its window, and the uninstaller must remove the
//   files, the Start menu folder and the HKCU uninstall entry again. Elsewhere (ARM64 here) all
//   but the launch is checked: the app needs a PC of its own.
// It won't run an installer while the app is installed for this user, so a real installation is
// never touched. The report goes to e2e/output/installers.json.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { arch, homedir, tmpdir } from "node:os";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { peMachine, verifyMinisign } from "./installer-checks.mjs";
import { inspectSignature, powershell } from "./powershell.mjs";
import { commonName, signatureFaults, signingRequired } from "./signing.mjs";
import { filesIn } from "./verify-signatures.mjs";

const appRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const tauriDir = join(appRoot, "src-tauri");
const config = JSON.parse(readFileSync(join(tauriDir, "tauri.conf.json"), "utf8"));
const TRIPLES = { x64: "x86_64-pc-windows-msvc", arm64: "aarch64-pc-windows-msvc" };
const BINARY = `${config.mainBinaryName}.exe`;
const PRODUCT = config.productName;
const WINDOW = config.app.windows[0].title;
const RELEASE = signingRequired(process.env, process.argv.includes("--release"));
const PUBLISHER = process.env.HV_SIGN_PUBLISHER || null;
if (RELEASE && !PUBLISHER) {
  console.error("check-installer: a release needs HV_SIGN_PUBLISHER, the name in its certificate");
  process.exit(2);
}
const START_MENU = join(
  process.env.APPDATA ?? join(homedir(), "AppData", "Roaming"),
  "Microsoft",
  "Windows",
  "Start Menu",
  "Programs",
  config.bundle.windows.nsis.startMenuFolder,
);
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function option(name, fallback) {
  const at = process.argv.indexOf(name);
  return at > 0 && process.argv[at + 1] ? process.argv[at + 1] : fallback;
}

/** This user's uninstall entries for the app (HKCU), as `{ key, location }`. */
function installedEntries() {
  const result = powershell(
    "Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*' " +
      "-ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -eq $env:HV_ARG_NAME } | " +
      'ForEach-Object { "$($_.PSChildName)|$($_.InstallLocation)" }',
    { NAME: PRODUCT },
  );
  return (result.stdout ?? "")
    .split(/\r?\n/)
    .filter(Boolean)
    .map((line) => {
      const [key, location] = line.split("|");
      return { key, location };
    });
}

/** The process's main window title, or "" while it has none. */
function windowTitle(pid) {
  const result = powershell(
    "$p = Get-Process -Id $env:HV_ARG_PID -ErrorAction SilentlyContinue; " +
      'if ($p -and $p.MainWindowHandle -ne 0) { "window:$($p.MainWindowTitle)" }',
    { PID: pid },
  );
  const line = (result.stdout ?? "").trim();
  return line.startsWith("window:") ? line.slice("window:".length) || "(untitled)" : "";
}

async function until(test, timeout) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (test()) return true;
    await pause(1_000);
  }
  return false;
}

function newestInstaller(folder) {
  if (!existsSync(folder)) return null;
  const found = readdirSync(folder).filter((file) => file.endsWith("-setup.exe"));
  return found.length ? join(folder, found.sort().at(-1)) : null;
}

async function checkTarget(name) {
  const triple = TRIPLES[name];
  const release = join(tauriDir, "target", triple, "release");
  const installer = newestInstaller(join(release, "bundle", "nsis"));
  const checks = [];
  const check = (what, ok, detail = "") => {
    checks.push({ check: what, ok, detail });
    console.log(`  ${ok ? "PASS" : "FAIL"} ${what}${detail ? `: ${detail}` : ""}`);
  };
  console.log(`\n${name} (${triple})`);
  if (!installer) {
    check("installer built", false, `none in ${join(release, "bundle", "nsis")}`);
    return { target: name, checks };
  }
  check("installer built", true, installer);

  const app = join(release, BINARY);
  const machine = existsSync(app) ? peMachine(readFileSync(app)) : "missing";
  check("app built for the target", machine === name, `${BINARY}: ${machine}`);
  check("installer stub", true, `${peMachine(readFileSync(installer))} (NSIS)`);
  const signed = (what, file) => {
    const seen = inspectSignature(file);
    const faults = signatureFaults(seen, {
      publisher: RELEASE ? PUBLISHER : null,
      timestamp: RELEASE,
      untrustedRoot: !RELEASE && seen.status !== "Valid",
    });
    const who = `"${commonName(seen.subject)}"${seen.timestamped ? ", timestamped" : ""}`;
    check(what, faults.length === 0, faults.length ? faults.join("; ") : who);
  };
  /** The app, its uninstaller, and any sidecar or library beside them. */
  const signedInstalled = (folder) => {
    for (const file of filesIn([folder]))
      signed(`installed ${relative(folder, file)} signed`, file);
  };
  signed("installer signed", installer);
  const signature = `${installer}.sig`;
  const verified = existsSync(signature)
    ? verifyMinisign(
        readFileSync(installer),
        readFileSync(signature, "utf8"),
        config.plugins.updater.pubkey,
      )
    : { ok: false, reason: "no .sig" };
  check("updater signature", verified.ok, verified.ok ? verified.comment : verified.reason);

  if (installedEntries().length > 0) {
    check("silent install", false, `${PRODUCT} is installed for this user: not touched`);
    return { target: name, installer, checks };
  }
  const folder = join(tmpdir(), `hv-installer-check-${name}-${process.pid}`);
  rmSync(folder, { recursive: true, force: true });
  // NSIS wants /D last and unquoted; the temporary folder has no spaces.
  const ran = spawnSync(installer, ["/S", `/D=${folder}`], { timeout: 300_000 });
  const installed = join(folder, BINARY);
  if (name !== arch()) {
    // The app can't run here, but its installer (an x86 stub) can: it must still come and go.
    check("silent install", ran.status === 0 && existsSync(installed), `exit ${ran.status}`);
    if (existsSync(installed)) signedInstalled(folder);
    check("launches to its window", true, `not run: needs an ${name} PC`);
    await uninstall(folder, check);
    rmSync(folder, { recursive: true, force: true });
    return { target: name, installer, checks };
  }
  const entries = installedEntries();
  check(
    "silent install",
    ran.status === 0 && existsSync(installed) && entries.length === 1,
    `exit ${ran.status}; ${existsSync(installed) ? installed : "no app"}; ${entries.length} entry`,
  );
  // The bundler signs the copy it packs, not the one it leaves in target/.
  if (existsSync(installed)) signedInstalled(folder);
  check("Start menu entry", existsSync(START_MENU), START_MENU);

  if (existsSync(installed)) {
    const child = spawn(installed, [], { detached: true, stdio: "ignore" });
    let title = "";
    await until(() => {
      title = windowTitle(child.pid);
      return title === WINDOW;
    }, 60_000);
    // By its title: a hidden helper window (the single-instance one) can come first.
    check("launches to its window", title === WINDOW, title || "no window in 60 s");
    spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    await pause(2_000);
  }
  await uninstall(folder, check);
  rmSync(folder, { recursive: true, force: true });
  return { target: name, installer, checks };
}

/** The silent uninstaller copies itself away and returns at once: wait for it to finish. */
async function uninstall(folder, check) {
  const uninstaller = join(folder, "uninstall.exe");
  if (!existsSync(uninstaller)) {
    check("uninstall", false, "no uninstall.exe");
    return;
  }
  spawnSync(uninstaller, ["/S"], { timeout: 120_000 });
  const gone = await until(
    () =>
      !existsSync(join(folder, BINARY)) &&
      installedEntries().length === 0 &&
      !existsSync(START_MENU),
    120_000,
  );
  check(
    "uninstall removes it all",
    gone,
    gone
      ? "files, Start menu and HKCU entry"
      : `left: ${[
          existsSync(join(folder, BINARY)) && "the app",
          installedEntries().length > 0 && "the HKCU entry",
          existsSync(START_MENU) && "the Start menu folder",
        ]
          .filter(Boolean)
          .join(", ")}`,
  );
}

const target = option("--target", "all");
const names = target === "all" ? Object.keys(TRIPLES) : [target];
if (names.some((name) => !TRIPLES[name])) {
  console.error("check-installer: --target is x64, arm64 or all");
  process.exit(2);
}
const report = { checked: new Date().toISOString(), host: arch(), targets: [] };
for (const name of names) report.targets.push(await checkTarget(name));
const output = join(appRoot, "e2e", "output");
mkdirSync(output, { recursive: true });
writeFileSync(join(output, "installers.json"), JSON.stringify(report, null, 2));
const failed = report.targets.flatMap((one) => one.checks.filter((check) => !check.ok));
console.log(
  failed.length
    ? `\n${failed.length} check(s) failed (e2e/output/installers.json)`
    : "\nEvery installer check passed (e2e/output/installers.json).",
);
process.exitCode = failed.length ? 1 : 0;
