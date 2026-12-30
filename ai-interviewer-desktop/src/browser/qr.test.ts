import { describe, expect, it } from "vitest";
import { hex, sha256 } from "./crypto";
import { codewords, qrModules, qrView } from "./qr";

/**
 * Whole codes drawn by another library (segno 1.6, level M, byte mode), as the SHA-256 of their
 * rows of 0 and 1. Each text fills its version, because segno pads a shorter one with a zero byte
 * the standard doesn't have; what a scanner reads is the same either way.
 */
const DRAWN_ELSEWHERE = [
  {
    text: "Hello, phone 1",
    version: 1,
    mask: 7,
    digest: "d9a8c02162ad6fd025ccca448fd57b08e19a3f4b4f0a8e6e332c5dc4b8b63a13",
  },
  {
    text: "Ab3_-xY".repeat(12),
    version: 5,
    mask: 1,
    digest: "410c8cf54a9bda2251a5d15d29f02b6b08885f167d77d7b2b2cde8c222aa0769",
  },
  {
    text: "q7".repeat(53),
    version: 6,
    mask: 2,
    digest: "664dad079df5ddb3872c35d7e4a505bd172ab9f4753bc3276f6e5f7453316bf5",
  },
  {
    text: "q7".repeat(61),
    version: 7,
    mask: 2,
    digest: "0b6966cfe539f4238de9d8fe0e4ec1c1a8c1e3344b8c8566f9c755a906d97852",
  },
  {
    text: `${"é✓-t".repeat(21)}abcde`,
    version: 8,
    mask: 2,
    digest: "32b307995793723f81cb3e79931ef2449ea3ee6efaf7461bf19c3dbab2dca167",
  },
  {
    text: "https://eye.test/#t".padEnd(180, "k9"),
    version: 9,
    mask: 2,
    digest: "18e10443394023ddb4289e936069085e1122d19345d11ee851951abc62a6eceb",
  },
  {
    text: "x".repeat(213),
    version: 10,
    mask: 0,
    digest: "f8a692e420006d88c10e55f6fb2f048c68ad07db0d7c3f134adf4ff3fc04aae2",
  },
];

const rowsOf = (modules: boolean[][]) =>
  modules.map((row) => row.map((dark) => (dark ? "1" : "0")).join("")).join("\n");

describe("the phone's QR code", () => {
  it.each(DRAWN_ELSEWHERE)("is the standard's, version $version", async (one) => {
    const modules = qrModules(one.text, one.mask);
    expect(modules).toHaveLength(one.version * 4 + 17);
    expect(hex(await sha256(new TextEncoder().encode(rowsOf(modules))))).toBe(one.digest);
  });

  it("fills a short text up as the standard says", () => {
    // ISO/IEC 18004, 7.4.10: the terminator, then 11101100 and 00010001 in turn.
    const { version, words } = codewords("HELLO");
    expect(version).toBe(1);
    expect(words.slice(0, 16)).toEqual([
      0x40, 0x54, 0x84, 0x54, 0xc4, 0xc4, 0xf0, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11, 0xec, 0x11,
      0xec,
    ]);
  });

  it("chooses a mask by itself, and leaves the quiet zone round the code", () => {
    const text = "https://eye.test/#t=abc";
    const { size, path } = qrView(text);
    const chosen = rowsOf(qrModules(text));
    const masks = Array.from({ length: 8 }, (_, mask) => rowsOf(qrModules(text, mask)));
    expect(masks).toContain(chosen);
    expect(size).toBe(qrModules(text).length + 8);
    expect(path.startsWith("M4 4h1v1h-1z")).toBe(true);
    expect(path).not.toMatch(/M[0-3] |M\d+ [0-3]h/);
  });

  it("refuses a text that doesn't fit", () => {
    expect(() => qrModules("x".repeat(214))).toThrow("too long");
  });
});
