// The one-command local build (Q135) must work on a computer without the owner's keys, and must
// never sign or offer an update by accident.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  installerFolder,
  mismatch,
  overrideFor,
  parseArgs,
  TRIPLES,
} from "./installer-options.mjs";
import { tauriSignCommand } from "./signing.mjs";

const app = join(import.meta.dirname, "..");
const config = JSON.parse(readFileSync(join(app, "src-tauri", "tauri.conf.json"), "utf8"));

describe("the installer's options", () => {
  it("makes a signed release for x64 unless told otherwise", () => {
    expect(parseArgs([])).toEqual({ target: "x64", updater: true, local: false, release: false });
    expect(parseArgs(["--", "--target", "all", "--no-updater"])).toEqual({
      target: "all",
      updater: false,
      local: false,
      release: false,
    });
    expect(() => parseArgs(["--target", "mips"])).toThrow("--target is x64, arm64 or all");
    expect(() => parseArgs(["--sign"])).toThrow("unknown option --sign");
  });

  it("signs nothing and makes no update files in a local build", () => {
    const options = parseArgs(["--local"]);
    expect(options.updater).toBe(false);
    // Even with a certificate at hand.
    expect(overrideFor(options, { signCommand: { cmd: "node", args: ["%1"] } })).toEqual({
      bundle: { createUpdaterArtifacts: false, windows: {} },
    });
  });

  it("signs every file of a release through our own script", () => {
    const signCommand = tauriSignCommand("C:\\Program Files\\node.exe", "D:\\a b\\sign-file.mjs");
    expect(overrideFor(parseArgs(["--release"]), { signCommand })).toEqual({
      bundle: {
        windows: {
          signCommand: {
            cmd: "C:\\Program Files\\node.exe",
            args: ["D:\\a b\\sign-file.mjs", "%1"],
          },
        },
      },
    });
  });

  it("has no release that is local or can't be updated", () => {
    expect(() => parseArgs(["--local", "--release"])).toThrow("--local or --release");
    expect(() => parseArgs(["--release", "--no-updater"])).toThrow("update files");
  });

  it("looks where cargo was told to build", () => {
    expect(installerFolder("app", TRIPLES.x64, {})).toBe(
      join("app", "target", TRIPLES.x64, "release", "bundle", "nsis"),
    );
    expect(installerFolder("app", TRIPLES.x64, { CARGO_TARGET_DIR: "elsewhere" })).toBe(
      join("elsewhere", TRIPLES.x64, "release", "bundle", "nsis"),
    );
  });

  it("notices an installer of another product or version", () => {
    const good = { product: config.productName, version: config.version };
    expect(mismatch(good, config)).toBeNull();
    expect(mismatch({ ...good, version: "" }, config)).toContain("missing");
    expect(mismatch({ ...good, product: "Other" }, config)).toContain("Other");
  });

  it("is one command, and the app's own settings still ask for update files", () => {
    const scripts = JSON.parse(readFileSync(join(app, "package.json"), "utf8")).scripts;
    expect(scripts["bundle:local"]).toBe("node scripts/build-installer.mjs --local");
    expect(config.bundle.createUpdaterArtifacts).toBe(true);
  });
});
