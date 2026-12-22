// The installer checks' pure parts (B5, ADR-0103): a PE file's machine, and a minisign signature
// (the updater's) verified against the public key in tauri.conf.json.
import { createHash, generateKeyPairSync, randomBytes, sign } from "node:crypto";
import { describe, expect, it } from "vitest";
import { MACHINES, peMachine, verifyMinisign } from "./installer-checks.mjs";

/** A minimal PE image: the DOS header's e_lfanew, then "PE\0\0" and the machine. */
function pe(machine) {
  const file = Buffer.alloc(0x100);
  file.write("MZ", 0, "latin1");
  file.writeUInt32LE(0x80, 0x3c);
  file.write("PE\0\0", 0x80, "latin1");
  file.writeUInt16LE(machine, 0x84);
  return file;
}

describe("peMachine", () => {
  it("names x86, x64 and ARM64 images", () => {
    expect(peMachine(pe(0x014c))).toBe("x86");
    expect(peMachine(pe(0x8664))).toBe("x64");
    expect(peMachine(pe(0xaa64))).toBe("arm64");
    expect(MACHINES.arm64).toBe(0xaa64);
  });

  it("refuses what isn't a PE image", () => {
    expect(() => peMachine(Buffer.from("not an exe"))).toThrow(/not a PE/);
    const broken = pe(0x8664);
    broken.write("XX", 0x80, "latin1");
    expect(() => peMachine(broken)).toThrow(/not a PE/);
  });
});

/** A key and signer in minisign's formats, as `tauri signer` makes them. */
function minisignKey() {
  const { publicKey, privateKey } = generateKeyPairSync("ed25519");
  const raw = Buffer.from(publicKey.export({ format: "jwk" }).x, "base64url");
  const keyId = randomBytes(8);
  const keyLine = Buffer.concat([Buffer.from("Ed"), keyId, raw]).toString("base64");
  const pubkey = Buffer.from(
    `untrusted comment: minisign public key: EFCDAB8967452301\n${keyLine}\n`,
  ).toString("base64");
  const signFile = (content, comment = "timestamp:1\tfile:app-setup.exe") => {
    const digest = createHash("blake2b512").update(content).digest();
    const signature = sign(null, digest, privateKey);
    const global = sign(null, Buffer.concat([signature, Buffer.from(comment)]), privateKey);
    const text =
      "untrusted comment: signature from tauri secret key\n" +
      `${Buffer.concat([Buffer.from("ED"), keyId, signature]).toString("base64")}\n` +
      `trusted comment: ${comment}\n${global.toString("base64")}\n`;
    return Buffer.from(text).toString("base64");
  };
  return { pubkey, signFile };
}

describe("verifyMinisign", () => {
  it("accepts the file it signed, and names the trusted comment", () => {
    const { pubkey, signFile } = minisignKey();
    const content = Buffer.from("the installer");
    expect(verifyMinisign(content, signFile(content), pubkey)).toEqual({
      ok: true,
      comment: "timestamp:1\tfile:app-setup.exe",
    });
  });

  it("refuses another file, an edited comment and another key", () => {
    const { pubkey, signFile } = minisignKey();
    const content = Buffer.from("the installer");
    const signature = signFile(content);
    expect(verifyMinisign(Buffer.from("tampered"), signature, pubkey)).toMatchObject({
      ok: false,
      reason: "the signature doesn't match the file",
    });
    const text = Buffer.from(signature, "base64")
      .toString()
      .replace("file:app-setup.exe", "file:other.exe");
    expect(verifyMinisign(content, Buffer.from(text).toString("base64"), pubkey)).toMatchObject({
      ok: false,
      reason: "the trusted comment was changed",
    });
    expect(verifyMinisign(content, signature, minisignKey().pubkey)).toMatchObject({
      ok: false,
      reason: "signed with another key",
    });
  });
});
