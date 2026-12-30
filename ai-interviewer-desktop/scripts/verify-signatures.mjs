// Checks that Windows files are signed, by the right publisher and with a timestamp (Q131):
//
//   node scripts/verify-signatures.mjs [--publisher "Name"] [--untrusted-root] [--no-timestamp]
//                                      <file or folder> [...]
//
// A folder means every program and library in it (.exe, .dll), so a sidecar or a plug-in that
// nobody signed is found too. The publisher comes from HV_SIGN_PUBLISHER unless it is named here.
// `--untrusted-root` is for the throwaway test certificate: the only thing that may be wrong is
// that Windows doesn't know its issuer.
import { existsSync, readdirSync, statSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { inspectSignature } from "./powershell.mjs";
import { commonName, signatureFaults } from "./signing.mjs";

const SIGNED_KINDS = [".exe", ".dll"];

export function parseVerifyArgs(argv, env = {}) {
  const options = {
    publisher: env.HV_SIGN_PUBLISHER || null,
    untrustedRoot: false,
    timestamp: true,
    paths: [],
  };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--") continue;
    if (argv[i] === "--publisher") options.publisher = argv[++i] ?? null;
    else if (argv[i] === "--untrusted-root") options.untrustedRoot = true;
    else if (argv[i] === "--no-timestamp") options.timestamp = false;
    else if (argv[i].startsWith("--")) throw new Error(`unknown option ${argv[i]}`);
    else options.paths.push(argv[i]);
  }
  if (options.paths.length === 0) throw new Error("name the files or folders to check");
  // Without a name, a file signed by anybody would pass.
  if (!options.publisher)
    throw new Error("say who must have signed: --publisher, or HV_SIGN_PUBLISHER");
  return options;
}

/** The files to check: a named file whatever it is called, and a folder's programs and libraries. */
export function filesIn(paths) {
  return paths.flatMap((path) => {
    if (!existsSync(path)) throw new Error(`${path} doesn't exist`);
    if (!statSync(path).isDirectory()) return [path];
    const found = readdirSync(path, { recursive: true })
      .map((name) => join(path, String(name)))
      .filter((name) => SIGNED_KINDS.includes(extname(name).toLowerCase()));
    if (found.length === 0) throw new Error(`no programs in ${path}`);
    return found.sort();
  });
}

/** Checks every file and says so; true when all may ship. */
export function verifyFiles(options) {
  let good = true;
  for (const file of filesIn(options.paths)) {
    const seen = inspectSignature(file);
    const faults = signatureFaults(seen, options);
    good &&= faults.length === 0;
    console.log(
      `  ${faults.length ? "FAIL" : "PASS"} ${file}: ` +
        (faults.length
          ? faults.join("; ")
          : `"${commonName(seen.subject)}"${seen.timestamped ? ", timestamped" : ""}`),
    );
  }
  return good;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    process.exitCode = verifyFiles(parseVerifyArgs(process.argv.slice(2), process.env)) ? 0 : 1;
  } catch (wrong) {
    console.error(`verify-signatures: ${wrong.message}`);
    process.exitCode = 2;
  }
}
