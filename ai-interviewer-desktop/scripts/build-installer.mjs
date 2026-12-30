// Builds the Windows installer(s): `pnpm --filter @hirevion/ai-interviewer-desktop bundle`, or
// `bundle:local` to try the installer out on a computer without any signing key.
//
//   --release                a build for candidates: fails unless every file is signed with a real
//                            certificate, by HV_SIGN_PUBLISHER and with a timestamp
//   --local                  reads no .env, signs nothing, makes no update artifacts
//   --target x64|arm64|all   default x64 (arm64 needs the VS "ARM64 build tools" component)
//   --no-updater             skip the signed update artifacts (no updater key needed)
//
// Environment (also read from the root .env; real environment wins):
//   HV_API_URL                         API root compiled into the app (https, ends in /api/v1)
//   HV_GLITCHTIP_DSN                   crash reporting; absent = off
//   TAURI_SIGNING_PRIVATE_KEY          updater key (path or text); defaults to the dev key at
//                                      %USERPROFILE%\.hirevion\updater-dev.key
//   TAURI_SIGNING_PRIVATE_KEY_PASSWORD its password
//   HV_SIGN=0                          skip Authenticode signing (default: sign)
//   HV_SIGN_METHOD and the rest        how to sign: see signing.mjs. Default: HV_SIGN_THUMBPRINT's
//                                      certificate, else the self-signed development one
//
// Tauri's bundler runs sign-file.mjs for the app, NSIS's plug-ins, the uninstaller and the
// installer, before the updater signature is made, so the minisign signature covers the exact
// file that ships.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir, tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { loadDotEnv } from "./dotenv.mjs";
import {
  installerFolder,
  mismatch,
  overrideFor,
  parseArgs,
  TRIPLES,
} from "./installer-options.mjs";
import { authenticodeStatus, versionInfo } from "./powershell.mjs";
import { signingPlan, tauriSignCommand } from "./signing.mjs";
import { verifyFiles } from "./verify-signatures.mjs";

const appRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const tauriDir = join(appRoot, "src-tauri");
const config = JSON.parse(readFileSync(join(tauriDir, "tauri.conf.json"), "utf8"));

function fail(message) {
  console.error(`\nbuild-installer: ${message}`);
  process.exit(1);
}

function readOptions() {
  try {
    return parseArgs(process.argv.slice(2));
  } catch (wrong) {
    return fail(wrong.message);
  }
}

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { stdio: "inherit", cwd: appRoot, ...options });
  if (result.status !== 0) fail(`${command} ${args.slice(0, 2).join(" ")} failed`);
}

function readSigning(options) {
  try {
    return signingPlan(process.env, { release: options.release });
  } catch (wrong) {
    return fail(wrong.message);
  }
}

function describeInstaller(file) {
  const bytes = readFileSync(file);
  const mib = (statSync(file).size / 1024 / 1024).toFixed(1);
  const described = versionInfo(file);
  console.log(`\n  ${file}`);
  console.log(`    product ${described.product} ${described.version}`);
  console.log(`    size    ${mib} MiB`);
  console.log(`    sha256  ${createHash("sha256").update(bytes).digest("hex")}`);
  console.log(`    signed  ${authenticodeStatus(file)}`);
  const signature = `${file}.sig`;
  if (existsSync(signature)) {
    const text = Buffer.from(readFileSync(signature, "utf8").trim(), "base64").toString("utf8");
    const trusted = text.split(/\r?\n/).find((line) => line.startsWith("trusted comment:"));
    console.log(`    updater ${signature}`);
    console.log(`            ${trusted ?? "(no trusted comment)"}`);
  }
  const wrong = mismatch(described, config);
  if (wrong) fail(`${file}: ${wrong}`);
}

const options = readOptions();
if (!options.local) {
  const loaded = loadDotEnv(appRoot);
  if (loaded.length) console.log(`Read ${loaded.join(", ")}`);
}

if (options.updater) {
  const defaultKey = join(homedir(), ".hirevion", "updater-dev.key");
  if (!process.env.TAURI_SIGNING_PRIVATE_KEY && existsSync(defaultKey)) {
    process.env.TAURI_SIGNING_PRIVATE_KEY = defaultKey;
  }
  if (!process.env.TAURI_SIGNING_PRIVATE_KEY) {
    fail(
      "no updater key. Make the development key (docs/runbooks/local-dev.md, 'Updates'), or pass --no-updater.",
    );
  }
  if (process.env.TAURI_SIGNING_PRIVATE_KEY_PASSWORD === undefined) {
    fail("TAURI_SIGNING_PRIVATE_KEY_PASSWORD isn't set (it belongs in the root .env).");
  }
}

// Read before the long build: a release that can't be signed stops here, not an hour later.
const signing = options.local ? null : readSigning(options);
if (options.local) console.log("Local build: not signed, and not for candidates.");
else if (!signing) console.log("HV_SIGN=0: not signing with Authenticode.");
else console.log(`Signing by ${signing.method}${signing.required ? ", required" : ""}`);
if (signing?.required) process.env.HV_SIGN_REQUIRED = "1"; // sign-file.mjs is as strict
const override = overrideFor(options, {
  signCommand: signing
    ? tauriSignCommand(process.execPath, join(appRoot, "scripts", "sign-file.mjs"))
    : null,
});

mkdirSync(join(tmpdir(), "hirevion-build"), { recursive: true });
const overrideFile = join(tmpdir(), "hirevion-build", `tauri-override-${process.pid}.json`);
writeFileSync(overrideFile, JSON.stringify(override));

const tauriCli = createRequire(import.meta.url).resolve("@tauri-apps/cli/tauri.js");
const targets = options.target === "all" ? ["x64", "arm64"] : [options.target];
const built = [];
for (const name of targets) {
  const triple = TRIPLES[name];
  console.log(`\n== ${name} (${triple}) ==`);
  run("rustup", ["target", "add", triple]);
  run(process.execPath, [
    tauriCli,
    "build",
    "--target",
    triple,
    "--bundles",
    "nsis",
    "--config",
    overrideFile,
  ]);
  const folder = installerFolder(tauriDir, triple, process.env);
  const installers = existsSync(folder)
    ? readdirSync(folder).filter((file) => file.endsWith("-setup.exe"))
    : [];
  if (installers.length === 0) fail(`no installer in ${folder}`);
  built.push(...installers.map((file) => join(folder, file)));
}

console.log("\nBuilt:");
for (const file of built) describeInstaller(file);
if (signing?.required && !verifyFiles({ ...signing, timestamp: true, paths: built })) {
  fail("a file isn't signed as a release must be: don't give these to anyone");
}
