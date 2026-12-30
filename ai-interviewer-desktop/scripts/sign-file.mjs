// Signs Windows files the way `signing.mjs` reads from the environment, and checks each one at
// once. Tauri runs it for every file it packs (`bundle.windows.signCommand`, set by
// build-installer.mjs); by hand:
//
//   node scripts/sign-file.mjs <file> [<file>...]
//
// It prints the file, the way and the publisher, never a credential.
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { inspectSignature } from "./powershell.mjs";
import { commonName, signatureFaults, signInvocation, signingPlan } from "./signing.mjs";

/** A timestamp server is somebody else's: one that doesn't answer is asked again. */
const ATTEMPTS = 3;

/** signtool.exe from HV_SIGNTOOL, or the newest one of the installed Windows SDKs. */
export function findSigntool(env) {
  if (env.HV_SIGNTOOL) return env.HV_SIGNTOOL;
  const kits = join(env["ProgramFiles(x86)"] ?? "C:\\Program Files (x86)", "Windows Kits", "10");
  const bin = join(kits, "bin");
  const versions = existsSync(bin) ? readdirSync(bin).filter((name) => /^10\./.test(name)) : [];
  const newest = versions
    .sort((a, b) => a.localeCompare(b, "en", { numeric: true }))
    .map((version) => join(bin, version, "x64", "signtool.exe"))
    .filter((path) => existsSync(path))
    .at(-1);
  if (!newest) {
    throw new Error("signtool.exe not found: install the Windows SDK, or set HV_SIGNTOOL");
  }
  return newest;
}

function developmentThumbprint() {
  const script = join(dirname(fileURLToPath(import.meta.url)), "dev-signing-cert.ps1");
  const made = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
    { encoding: "utf8" },
  );
  const thumbprint = (made.stdout ?? "").trim().split(/\r?\n/).pop();
  if (made.status !== 0 || !/^[0-9A-Fa-f]{40}$/.test(thumbprint ?? "")) {
    throw new Error("couldn't get the development certificate");
  }
  return thumbprint;
}

export function signFiles(files, env = process.env) {
  const read = signingPlan(env);
  if (!read) throw new Error("HV_SIGN=0: nothing to sign with");
  const plan =
    read.method === "development" ? { ...read, thumbprint: developmentThumbprint() } : read;
  const signtool = plan.method === "command" ? undefined : findSigntool(env);
  const folder = mkdtempSync(join(tmpdir(), "hv-sign-"));
  try {
    let metadataFile;
    if (plan.metadata) {
      metadataFile = join(folder, "metadata.json");
      writeFileSync(metadataFile, JSON.stringify(plan.metadata));
    }
    for (const file of files.map((name) => resolve(name))) {
      const { program, args } = signInvocation(plan, file, { signtool, metadataFile });
      let run;
      for (let attempt = 1; attempt <= ATTEMPTS; attempt++) {
        run = spawnSync(program, args, { encoding: "utf8", env });
        if (run.status === 0) break;
      }
      if (run.status !== 0) {
        // A signer's own words, but not its command line: that could name an account.
        throw new Error(
          `${basename(program)} couldn't sign ${basename(file)}: ` +
            `${(run.stderr || run.stdout || run.error?.message || "").trim()}`,
        );
      }
      // The signer said it worked: what is in the file decides. Whether Windows trusts the
      // publisher is checked for a release only; a development certificate never is.
      const seen = inspectSignature(file);
      const faults = signatureFaults(seen, {
        publisher: plan.publisher,
        timestamp: plan.timestampUrl !== null || plan.required,
        untrustedRoot: !plan.required && seen.status !== "Valid",
      });
      if (faults.length) throw new Error(`${basename(file)}: ${faults.join("; ")}`);
      console.log(
        `signed ${basename(file)} by ${plan.method} as "${commonName(seen.subject)}"` +
          `${seen.timestamped ? ", timestamped" : ""}`,
      );
    }
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const files = process.argv.slice(2);
  try {
    if (files.length === 0) throw new Error("name the files to sign");
    signFiles(files);
  } catch (wrong) {
    console.error(`sign-file: ${wrong.message}`);
    process.exitCode = 1;
  }
}
