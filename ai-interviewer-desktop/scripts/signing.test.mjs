// The ways to sign a release (Q131, ADR-0163), without a certificate: what is run, what a release
// refuses, and what counts as a good signature. `pnpm signing-drill` proves it on real files.
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  ARTIFACT_SIGNING_TIMESTAMP,
  commonName,
  signatureFaults,
  signInvocation,
  signingPlan,
} from "./signing.mjs";
import { filesIn, parseVerifyArgs } from "./verify-signatures.mjs";

const THUMB = "AB".repeat(20);
const STORE = {
  HV_SIGN_THUMBPRINT: THUMB,
  HV_SIGN_TIMESTAMP_URL: "http://timestamp.example",
  HV_SIGN_PUBLISHER: "Example Private Limited",
};
const AZURE = {
  HV_SIGN_METHOD: "artifact-signing",
  HV_SIGN_DLIB: "C:\\sign tools\\Azure.CodeSigning.Dlib.dll",
  HV_SIGN_ENDPOINT: "https://weu.codesigning.azure.net",
  HV_SIGN_ACCOUNT: "account",
  HV_SIGN_PROFILE: "profile",
  HV_SIGN_PUBLISHER: "Example Private Limited",
};

describe("how a build is signed", () => {
  it("uses the development certificate only when nothing better is set and nobody needs more", () => {
    expect(signingPlan({})?.method).toBe("development");
    expect(signingPlan({ HV_SIGN: "0" })).toBeNull();
    expect(signingPlan({ HV_SIGN_THUMBPRINT: THUMB })?.method).toBe("certificate");
  });

  it("fails a release that isn't signed for real", () => {
    for (const env of [{}, { HV_SIGN: "0" }, { ...STORE, HV_SIGN: "0" }]) {
      expect(() => signingPlan(env, { release: true })).toThrow("must be signed");
      expect(() => signingPlan({ ...env, HV_SIGN_REQUIRED: "1" })).toThrow("must be signed");
    }
    const development = { ...STORE, HV_SIGN_METHOD: "development" };
    expect(() => signingPlan(development, { release: true })).toThrow("real certificate");
  });

  it("needs a publisher and a timestamp for a release", () => {
    const { HV_SIGN_PUBLISHER, ...nobody } = STORE;
    expect(HV_SIGN_PUBLISHER).toBeTruthy();
    expect(() => signingPlan(nobody, { release: true })).toThrow("HV_SIGN_PUBLISHER");
    const { HV_SIGN_TIMESTAMP_URL, ...undated } = STORE;
    expect(HV_SIGN_TIMESTAMP_URL).toBeTruthy();
    expect(() => signingPlan(undated, { release: true })).toThrow("HV_SIGN_TIMESTAMP_URL");
    expect(signingPlan(STORE, { release: true })?.required).toBe(true);
  });

  it("signs with a certificate in the Windows store, on a token or an HSM's driver", () => {
    const plan = signingPlan(STORE, { release: true });
    expect(signInvocation(plan, "C:\\a b\\app.exe", { signtool: "signtool.exe" })).toEqual({
      program: "signtool.exe",
      args: [
        ...["sign", "/fd", "SHA256", "/tr", "http://timestamp.example", "/td", "SHA256"],
        ...["/sha1", THUMB, "C:\\a b\\app.exe"],
      ],
    });
    expect(() => signingPlan({ ...STORE, HV_SIGN_THUMBPRINT: "x" })).toThrow("40 hex digits");
  });

  it("signs with Azure Artifact Signing and its own timestamp server", () => {
    const plan = signingPlan(AZURE, { release: true });
    expect(plan.metadata).toEqual({
      Endpoint: "https://weu.codesigning.azure.net",
      CodeSigningAccountName: "account",
      CertificateProfileName: "profile",
    });
    const { args } = signInvocation(plan, "app.exe", { signtool: "s", metadataFile: "m.json" });
    expect(args).toContain(ARTIFACT_SIGNING_TIMESTAMP);
    expect(args.slice(-5)).toEqual(["/dlib", AZURE.HV_SIGN_DLIB, "/dmdf", "m.json", "app.exe"]);
    expect(() => signingPlan({ HV_SIGN_METHOD: "artifact-signing" })).toThrow(
      "HV_SIGN_DLIB, HV_SIGN_ENDPOINT, HV_SIGN_ACCOUNT, HV_SIGN_PROFILE",
    );
  });

  it("signs with any other tool, without a shell and without repeating what was in the setting", () => {
    const command = ["hsm tool.exe", "--key=release", "--in={file}"];
    const env = { HV_SIGN_METHOD: "command", HV_SIGN_COMMAND: JSON.stringify(command) };
    expect(signInvocation(signingPlan(env), "a & b.exe")).toEqual({
      program: "hsm tool.exe",
      args: ["--key=release", "--in=a & b.exe"],
    });
    for (const wrong of ["sign --password hunter2 {file}", '["tool","--password=hunter2"]']) {
      let message = "";
      try {
        signingPlan({ HV_SIGN_METHOD: "command", HV_SIGN_COMMAND: wrong });
      } catch (error) {
        message = error.message;
      }
      expect(message).toContain("HV_SIGN_COMMAND must be");
      expect(message).not.toContain("hunter2");
    }
    expect(() => signingPlan({ HV_SIGN_METHOD: "magic" })).toThrow("HV_SIGN_METHOD is one of");
  });
});

describe("what counts as signed", () => {
  const good = {
    status: "Valid",
    subject: 'CN="Example Private Limited, India", O=Example, C=IN',
    timestamped: true,
    chain: [],
  };
  const publisher = "Example Private Limited, India";

  it("reads the publisher's name from the certificate", () => {
    expect(commonName(good.subject)).toBe(publisher);
    expect(commonName("O=Example, CN=Example Pvt Ltd, C=IN")).toBe("Example Pvt Ltd");
    expect(commonName('CN="The ""Best"" Company"')).toBe('The "Best" Company');
    expect(commonName("")).toBe("");
  });

  it("wants Windows' word, the right publisher and a timestamp", () => {
    expect(signatureFaults(good, { publisher })).toEqual([]);
    expect(signatureFaults({ ...good, status: "NotSigned", subject: "" }, { publisher })).toEqual([
      "it isn't signed",
    ]);
    expect(signatureFaults({ ...good, status: "HashMismatch" }, { publisher })).toHaveLength(1);
    expect(signatureFaults(good, { publisher: "Example" })[0]).toContain("signed by");
    expect(signatureFaults({ ...good, timestamped: false }, { publisher })).toEqual([
      "it has no timestamp",
    ]);
    const unknown = { ...good, status: "UnknownError", chain: ["UntrustedRoot"] };
    expect(signatureFaults(unknown, { publisher })[0]).toContain("UntrustedRoot");
  });

  it("accepts from the test certificate exactly one fault: an unknown issuer", () => {
    const test = { ...good, status: "UnknownError", chain: ["UntrustedRoot"] };
    const options = { publisher, untrustedRoot: true };
    expect(signatureFaults(test, options)).toEqual([]);
    for (const wrong of [
      { ...test, status: "HashMismatch" },
      { ...test, chain: ["UntrustedRoot", "NotTimeValid"] },
      { ...test, chain: [] },
      good, // trusted: somebody put the test certificate among the trusted ones
    ]) {
      expect(signatureFaults(wrong, options)).toHaveLength(1);
    }
  });

  it("won't check files without knowing who must have signed them", () => {
    expect(() => parseVerifyArgs(["app.exe"])).toThrow("say who must have signed");
    expect(() => parseVerifyArgs(["--publisher", "A"])).toThrow("name the files");
    expect(parseVerifyArgs(["app.exe"], { HV_SIGN_PUBLISHER: "A" })).toEqual({
      publisher: "A",
      untrustedRoot: false,
      timestamp: true,
      paths: ["app.exe"],
    });
    expect(() => filesIn([join(import.meta.dirname, "nothing-here.exe")])).toThrow("doesn't exist");
    expect(() => filesIn([import.meta.dirname])).toThrow("no programs");
  });
});
