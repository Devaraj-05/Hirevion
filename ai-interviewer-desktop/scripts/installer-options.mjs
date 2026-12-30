// What `build-installer.mjs` was asked for, and the Tauri settings that follow from it. No side
// effects, so the tests can check that a local build signs nothing and needs no key.
import { join } from "node:path";

export const TRIPLES = { x64: "x86_64-pc-windows-msvc", arm64: "aarch64-pc-windows-msvc" };

/** Reads the command line; throws an Error whose message says what is wrong with it. */
export function parseArgs(argv) {
  const options = { target: "x64", updater: true, local: false, release: false };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--") continue; // pnpm passes the separator through
    if (argv[i] === "--target") options.target = argv[++i];
    else if (argv[i] === "--no-updater") options.updater = false;
    else if (argv[i] === "--local") options.local = true;
    else if (argv[i] === "--release") options.release = true;
    else throw new Error(`unknown option ${argv[i]}`);
  }
  if (options.target !== "all" && !TRIPLES[options.target]) {
    throw new Error("--target is x64, arm64 or all");
  }
  if (options.local && options.release) throw new Error("a build is --local or --release");
  if (options.release && !options.updater) {
    throw new Error("a release has its update files: leave out --no-updater");
  }
  // A local build is for trying the installer out: it can never be offered as an update.
  if (options.local) options.updater = false;
  return options;
}

/** The settings laid over `tauri.conf.json`. `signCommand` (signing.mjs) is null when nothing is
 * signed. */
export function overrideFor(options, { signCommand = null } = {}) {
  const override = { bundle: { windows: {} } };
  if (!options.updater) override.bundle.createUpdaterArtifacts = false;
  if (signCommand !== null && !options.local) override.bundle.windows.signCommand = signCommand;
  return override;
}

/** Where the bundler leaves the installers of `triple`. */
export function installerFolder(tauriDir, triple, env) {
  const target = env.CARGO_TARGET_DIR || join(tauriDir, "target");
  return join(target, triple, "release", "bundle", "nsis");
}

/** What is wrong with a built installer's name and version, or null when nothing is. */
export function mismatch(described, config) {
  if (described.product !== config.productName) {
    return `the product name is "${described.product}", not "${config.productName}"`;
  }
  if (described.version !== config.version) {
    return `the version is ${described.version || "missing"}, not ${config.version}`;
  }
  return null;
}
