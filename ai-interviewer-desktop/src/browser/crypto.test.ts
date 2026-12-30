import { describe, expect, it } from "vitest";
import { base64url, dpopProof, newDeviceKey, newStoreKey, open, seal, sha256 } from "./crypto";

const decode = (part: string) =>
  JSON.parse(atob(part.replaceAll("-", "+").replaceAll("_", "/"))) as Record<string, unknown>;

describe("the device key", () => {
  it("can't be read by any script", async () => {
    const key = await newDeviceKey();
    expect(key.privateKey.extractable).toBe(false);
    await expect(crypto.subtle.exportKey("jwk", key.privateKey)).rejects.toThrow();
    expect(Object.keys(key.jwk).sort()).toEqual(["crv", "kty", "x", "y"]);
  });

  it("signs a proof the server's rules accept (RFC 9449)", async () => {
    const key = await newDeviceKey();
    const proof = await dpopProof(key, {
      method: "post",
      url: "https://candidate.test/api/v1/recordings/segments?x=1#y",
      nowMs: 1_797_000_000_900,
      token: "a.b.c",
    });
    const [header = "", claims = "", signature = ""] = proof.split(".");
    expect(decode(header)).toEqual({ typ: "dpop+jwt", alg: "ES256", jwk: key.jwk });
    const said = decode(claims);
    expect(said).toMatchObject({
      htm: "POST",
      htu: "https://candidate.test/api/v1/recordings/segments",
      iat: 1_797_000_000,
      ath: base64url(await sha256(new TextEncoder().encode("a.b.c"))),
    });
    expect(String(said.jti).length).toBeGreaterThanOrEqual(16);
    expect(String(said.jti).length).toBeLessThanOrEqual(64);
    const publicKey = await crypto.subtle.importKey(
      "jwk",
      key.jwk,
      { name: "ECDSA", namedCurve: "P-256" },
      false,
      ["verify"],
    );
    const raw = Uint8Array.from(atob(signature.replaceAll("-", "+").replaceAll("_", "/")), (char) =>
      char.charCodeAt(0),
    );
    expect(raw.length).toBe(64);
    await expect(
      crypto.subtle.verify(
        { name: "ECDSA", hash: "SHA-256" },
        publicKey,
        raw,
        new TextEncoder().encode(`${header}.${claims}`),
      ),
    ).resolves.toBe(true);
  });

  it("never uses a proof's number twice", async () => {
    const key = await newDeviceKey();
    const input = { method: "GET", url: "https://candidate.test/api/v1/time", nowMs: 0 };
    const numbers = await Promise.all(
      Array.from(
        { length: 20 },
        async () => decode((await dpopProof(key, input)).split(".")[1] ?? "").jti,
      ),
    );
    expect(new Set(numbers).size).toBe(20);
  });
});

describe("the recordings' own key", () => {
  it("keeps a segment unreadable and gives it back whole", async () => {
    const key = await newStoreKey();
    expect(key.extractable).toBe(false);
    const film = new TextEncoder().encode("ten seconds of a screen");
    const sealed = await seal(key, film);
    expect(new Uint8Array(sealed.data)).not.toEqual(film);
    expect(await open(key, sealed)).toEqual(film);
    expect((await seal(key, film)).iv).not.toEqual(sealed.iv);
  });
});
