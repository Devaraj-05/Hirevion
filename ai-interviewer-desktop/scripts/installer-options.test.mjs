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

const app = join(import.meta.dirname, "..");
const config = JSON.parse(readFileSync(join(app, "src-tauri", "tauri.conf.json"), "utf8"));

describe("the installer's options", () => {
  it("makes a signed release for x64 unless told otherwise", () => {
    expect(parseArgs([])).toEqual({ target: "x64", updater: true, local: false });
    expect(parseArgs(["--", "--target", "all", "--no-updater"])).toEqual({
      target: "all",
      updater: false,
      local: false,
    });
    expect(() => parseArgs(["--target", "mips"])).toThrow("--target is x64, arm64 or all");
    expect(() => parseArgs(["--sign"])).toThrow("unknown option --sign");
  });

  it("signs nothing and makes no update files in a local build", () => {
    const options = parseArgs(["--local"]);
    expect(options.updater).toBe(false);
    // Even with a certificate at hand.
    expect(overrideFor(options, { thumbprint: "AB".repeat(20) })).toEqual({
      bundle: { createUpdaterArtifacts: false, windows: {} },
    });
  });

  it("signs a release with the certificate and its timestamp server", () => {
    const signed = overrideFor(parseArgs([]), {
      thumbprint: "AB".repeat(20),
      timestampUrl: "http://timestamp.example",
    });
    expect(signed).toEqual({
      bundle: {
        windows: {
          certificateThumbprint: "AB".repeat(20),
          digestAlgorithm: "sha256",
          timestampUrl: "http://timestamp.example",
        },
      },
    });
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
