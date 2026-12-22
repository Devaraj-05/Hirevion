// What the installer checks read from the built files (B5, ADR-0103): the machine a PE image runs
// on, and whether a minisign signature (the updater's `.sig`) was made by the key whose public
// half is in tauri.conf.json (`plugins.updater.pubkey`).
import { createHash, createPublicKey, verify } from "node:crypto";

export const MACHINES = { x86: 0x014c, x64: 0x8664, arm64: 0xaa64 };

/** "x86", "x64" or "arm64": the COFF header's machine, after the DOS header's `e_lfanew`. */
export function peMachine(file) {
  if (file.length < 0x40 || file.toString("latin1", 0, 2) !== "MZ") {
    throw new Error("not a PE image (no MZ header)");
  }
  const header = file.readUInt32LE(0x3c);
  if (header + 6 > file.length || file.toString("latin1", header, header + 4) !== "PE\0\0") {
    throw new Error("not a PE image (no PE signature)");
  }
  const machine = file.readUInt16LE(header + 4);
  const name = Object.keys(MACHINES).find((key) => MACHINES[key] === machine);
  return name ?? `0x${machine.toString(16)}`;
}

/** The base64 line under minisign's "untrusted comment" (Tauri base64-encodes the whole text). */
function minisignLines(encoded) {
  return Buffer.from(encoded.trim(), "base64").toString("utf8").split(/\r?\n/);
}

function ed25519(raw) {
  return createPublicKey({
    key: { kty: "OKP", crv: "Ed25519", x: raw.toString("base64url") },
    format: "jwk",
  });
}

/**
 * Verifies a minisign signature over `content`: the signature (of the file, or of its BLAKE2b-512
 * hash when the algorithm is "ED") and the global signature over it and the trusted comment.
 * `signature` and `pubkey` are as Tauri stores them, base64 of minisign's text files.
 */
export function verifyMinisign(content, signature, pubkey) {
  const keyBytes = Buffer.from(minisignLines(pubkey)[1] ?? "", "base64");
  const lines = minisignLines(signature);
  const sigBytes = Buffer.from(lines[1] ?? "", "base64");
  const trusted = lines[2] ?? "";
  const global = Buffer.from(lines[3] ?? "", "base64");
  if (
    keyBytes.length !== 42 ||
    sigBytes.length !== 74 ||
    !trusted.startsWith("trusted comment: ")
  ) {
    return { ok: false, reason: "not a minisign key and signature" };
  }
  if (!sigBytes.subarray(2, 10).equals(keyBytes.subarray(2, 10))) {
    return { ok: false, reason: "signed with another key" };
  }
  const key = ed25519(keyBytes.subarray(10));
  const algorithm = sigBytes.toString("latin1", 0, 2);
  const message = algorithm === "ED" ? createHash("blake2b512").update(content).digest() : content;
  const value = sigBytes.subarray(10);
  if (!verify(null, message, key, value)) {
    return { ok: false, reason: "the signature doesn't match the file" };
  }
  const comment = trusted.slice("trusted comment: ".length);
  if (!verify(null, Buffer.concat([value, Buffer.from(comment)]), key, global)) {
    return { ok: false, reason: "the trusted comment was changed" };
  }
  return { ok: true, comment };
}
