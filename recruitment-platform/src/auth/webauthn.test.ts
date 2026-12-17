import { afterEach, describe, expect, it, vi } from "vitest";
import {
  base64urlToBuffer,
  bufferToBase64url,
  createCredential,
  creationOptions,
  credentialJSON,
  getCredential,
  PasskeyError,
  requestOptions,
} from "./webauthn";

const bytes = (...values: number[]) => new Uint8Array(values).buffer;

describe("base64url", () => {
  it("round-trips any bytes, without padding", () => {
    const data = bytes(0, 251, 255, 62, 63, 1);
    const text = bufferToBase64url(data);
    expect(text).toBe("APv_Pj8B");
    expect(new Uint8Array(base64urlToBuffer(text))).toEqual(new Uint8Array(data));
    expect(bufferToBase64url(new Uint8Array([1, 2, 3, 4]).subarray(1, 3))).toBe("AgM");
  });
});

describe("options", () => {
  it("turns the creation options' binary values into buffers", () => {
    const options = creationOptions({
      rp: { id: "app.hirevion.localhost", name: "Hirevion" },
      user: { id: "AQID", name: "a@x.test", displayName: "A" },
      challenge: "BAUG",
      excludeCredentials: [{ id: "BwgJ", type: "public-key", transports: ["internal"] }],
      authenticatorSelection: { residentKey: "required", userVerification: "required" },
    });
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(new Uint8Array([4, 5, 6]));
    expect(new Uint8Array(options.user.id as ArrayBuffer)).toEqual(new Uint8Array([1, 2, 3]));
    const [excluded] = options.excludeCredentials ?? [];
    expect(new Uint8Array(excluded?.id as ArrayBuffer)).toEqual(new Uint8Array([7, 8, 9]));
    expect(excluded?.transports).toEqual(["internal"]);
    expect(options.authenticatorSelection?.residentKey).toBe("required");
  });

  it("turns the request options' binary values into buffers", () => {
    const options = requestOptions({ challenge: "BAUG", rpId: "x", allowCredentials: [] });
    expect(new Uint8Array(options.challenge as ArrayBuffer)).toEqual(new Uint8Array([4, 5, 6]));
    expect(options.allowCredentials).toEqual([]);
    expect(options.rpId).toBe("x");
  });
});

function attestation(): PublicKeyCredential {
  return {
    id: "AQI",
    rawId: bytes(1, 2),
    type: "public-key",
    authenticatorAttachment: "platform",
    getClientExtensionResults: () => ({}),
    response: {
      clientDataJSON: bytes(3),
      attestationObject: bytes(4),
      getTransports: () => ["internal", "hybrid"],
    },
  } as unknown as PublicKeyCredential;
}

function assertion(userHandle: ArrayBuffer | null): PublicKeyCredential {
  return {
    id: "AQI",
    rawId: bytes(1, 2),
    type: "public-key",
    authenticatorAttachment: null,
    getClientExtensionResults: () => ({}),
    response: {
      clientDataJSON: bytes(3),
      authenticatorData: bytes(5),
      signature: bytes(6),
      userHandle,
    },
  } as unknown as PublicKeyCredential;
}

describe("credentials as JSON", () => {
  it("encodes a registration", () => {
    expect(credentialJSON(attestation())).toEqual({
      id: "AQI",
      rawId: "AQI",
      type: "public-key",
      authenticatorAttachment: "platform",
      clientExtensionResults: {},
      response: {
        clientDataJSON: "Aw",
        attestationObject: "BA",
        transports: ["internal", "hybrid"],
      },
    });
  });

  it("encodes an assertion, with or without a user handle", () => {
    expect(credentialJSON(assertion(bytes(9))).response).toEqual({
      clientDataJSON: "Aw",
      authenticatorData: "BQ",
      signature: "Bg",
      userHandle: "CQ",
    });
    const plain = credentialJSON(assertion(null));
    expect((plain.response as Record<string, unknown>).userHandle).toBeNull();
    expect("authenticatorAttachment" in plain).toBe(false);
  });
});

describe("the browser's prompts", () => {
  afterEach(() => vi.unstubAllGlobals());

  function browser(create: () => Promise<unknown>, get: () => Promise<unknown>) {
    vi.stubGlobal("PublicKeyCredential", function PublicKeyCredential() {});
    vi.stubGlobal("navigator", { credentials: { create, get } });
  }

  it("answers with the credential's JSON", async () => {
    browser(
      async () => attestation(),
      async () => assertion(null),
    );
    const created = await createCredential({
      user: { id: "AQ" },
      challenge: "AQ",
      rp: { id: "x", name: "Hirevion" },
    });
    expect(created.rawId).toBe("AQI");
    expect((await getCredential({ challenge: "AQ" })).type).toBe("public-key");
  });

  it("names why it didn't work", async () => {
    const refusal = (name: string) => async () => {
      throw new DOMException("no", name);
    };
    browser(refusal("InvalidStateError"), refusal("NotAllowedError"));
    await expect(createCredential({ user: { id: "AQ" }, challenge: "AQ" })).rejects.toEqual(
      new PasskeyError("exists"),
    );
    await expect(getCredential({ challenge: "AQ" })).rejects.toEqual(new PasskeyError("cancelled"));
    vi.unstubAllGlobals();
    vi.stubGlobal("PublicKeyCredential", undefined);
    await expect(getCredential({ challenge: "AQ" })).rejects.toEqual(
      new PasskeyError("unsupported"),
    );
  });
});
