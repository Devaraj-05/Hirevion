/**
 * WebAuthn in the browser (D4-5, ADR-0102): the server's JSON options become the browser's,
 * and the browser's credential becomes JSON for the server. Binary values travel as base64url,
 * as WebAuthn Level 3's JSON forms define them. No library: these conversions are all passkeys
 * need.
 */

type JsonObject = Record<string, unknown>;

/** `cancelled`: the person closed the prompt or it timed out. `exists`: this authenticator
 * already holds a passkey for the account. */
export type PasskeyFailure = "cancelled" | "unsupported" | "exists" | "failed";

export class PasskeyError extends Error {
  constructor(readonly reason: PasskeyFailure) {
    super(`passkey ${reason}`);
    this.name = "PasskeyError";
  }
}

export function base64urlToBuffer(value: string): ArrayBuffer {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "="));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes.buffer;
}

export function bufferToBase64url(buffer: ArrayBuffer | ArrayBufferView): string {
  const bytes =
    buffer instanceof ArrayBuffer
      ? new Uint8Array(buffer)
      : new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function descriptor(item: JsonObject): PublicKeyCredentialDescriptor {
  return { ...item, id: base64urlToBuffer(String(item.id)) } as PublicKeyCredentialDescriptor;
}

function descriptors(value: unknown): PublicKeyCredentialDescriptor[] {
  return Array.isArray(value) ? value.map((item) => descriptor(item as JsonObject)) : [];
}

export function creationOptions(json: JsonObject): PublicKeyCredentialCreationOptions {
  const user = json.user as JsonObject;
  return {
    ...json,
    challenge: base64urlToBuffer(String(json.challenge)),
    user: { ...user, id: base64urlToBuffer(String(user.id)) },
    excludeCredentials: descriptors(json.excludeCredentials),
  } as PublicKeyCredentialCreationOptions;
}

export function requestOptions(json: JsonObject): PublicKeyCredentialRequestOptions {
  return {
    ...json,
    challenge: base64urlToBuffer(String(json.challenge)),
    allowCredentials: descriptors(json.allowCredentials),
  } as PublicKeyCredentialRequestOptions;
}

/** The credential as `PublicKeyCredential.toJSON()` would give it, for every browser. */
export function credentialJSON(credential: PublicKeyCredential): JsonObject {
  const base: JsonObject = {
    id: credential.id,
    rawId: bufferToBase64url(credential.rawId),
    type: credential.type,
    clientExtensionResults: credential.getClientExtensionResults?.() ?? {},
  };
  if (credential.authenticatorAttachment) {
    base.authenticatorAttachment = credential.authenticatorAttachment;
  }
  const response = credential.response;
  if ("attestationObject" in response) {
    const attestation = response as AuthenticatorAttestationResponse;
    return {
      ...base,
      response: {
        clientDataJSON: bufferToBase64url(attestation.clientDataJSON),
        attestationObject: bufferToBase64url(attestation.attestationObject),
        transports: attestation.getTransports?.() ?? [],
      },
    };
  }
  const assertion = response as AuthenticatorAssertionResponse;
  return {
    ...base,
    response: {
      clientDataJSON: bufferToBase64url(assertion.clientDataJSON),
      authenticatorData: bufferToBase64url(assertion.authenticatorData),
      signature: bufferToBase64url(assertion.signature),
      userHandle: assertion.userHandle ? bufferToBase64url(assertion.userHandle) : null,
    },
  };
}

export function passkeysSupported(): boolean {
  return (
    typeof globalThis.PublicKeyCredential === "function" &&
    typeof globalThis.navigator !== "undefined" &&
    globalThis.navigator.credentials !== undefined
  );
}

function failure(error: unknown): PasskeyError {
  if (error instanceof PasskeyError) return error;
  const name = error instanceof Error ? error.name : "";
  if (name === "NotAllowedError" || name === "AbortError") return new PasskeyError("cancelled");
  if (name === "InvalidStateError") return new PasskeyError("exists");
  if (name === "NotSupportedError" || name === "SecurityError") {
    return new PasskeyError("unsupported");
  }
  return new PasskeyError("failed");
}

/** `navigator.credentials.create()` with the server's creation options, as JSON both ways. */
export async function createCredential(options: JsonObject): Promise<JsonObject> {
  if (!passkeysSupported()) throw new PasskeyError("unsupported");
  try {
    const credential = await navigator.credentials.create({ publicKey: creationOptions(options) });
    if (!credential) throw new PasskeyError("cancelled");
    return credentialJSON(credential as PublicKeyCredential);
  } catch (error) {
    throw failure(error);
  }
}

/** `navigator.credentials.get()` with the server's request options, as JSON both ways. */
export async function getCredential(options: JsonObject): Promise<JsonObject> {
  if (!passkeysSupported()) throw new PasskeyError("unsupported");
  try {
    const credential = await navigator.credentials.get({ publicKey: requestOptions(options) });
    if (!credential) throw new PasskeyError("cancelled");
    return credentialJSON(credential as PublicKeyCredential);
  } catch (error) {
    throw failure(error);
  }
}
