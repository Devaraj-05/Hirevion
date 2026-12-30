/**
 * The browser's device key and its DPoP proofs (RFC 9449), with WebCrypto.
 *
 * The private key is made not extractable, so no script can read it, ours or anybody else's: a
 * script that got into the page could sign with it while the page is open and take nothing away.
 * It is kept in IndexedDB as a `CryptoKey`, so a reloaded page is still the same device, which is
 * what the server's one reconnect asks for.
 */

export interface PublicJwk {
  kty: "EC";
  crv: "P-256";
  x: string;
  y: string;
}

export interface DeviceKey {
  privateKey: CryptoKey;
  jwk: PublicJwk;
}

const encoder = new TextEncoder();

export function base64url(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

export function hex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function sha256(bytes: Uint8Array<ArrayBuffer>): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
}

export async function newDeviceKey(): Promise<DeviceKey> {
  const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, [
    "sign",
    "verify",
  ]);
  const { x, y } = await crypto.subtle.exportKey("jwk", pair.publicKey);
  if (!x || !y) throw new Error("the browser made a key without coordinates");
  return { privateKey: pair.privateKey, jwk: { kty: "EC", crv: "P-256", x, y } };
}

export interface ProofInput {
  method: string;
  /** The URL as called; its query and fragment are left out, as the RFC says. */
  url: string;
  /** The server's time in milliseconds. */
  nowMs: number;
  token?: string | null;
  nonce?: string | null;
}

/** One proof for one request. WebCrypto's signature is already the `r || s` JOSE wants. */
export async function dpopProof(key: DeviceKey, input: ProofInput): Promise<string> {
  const url = new URL(input.url);
  const claims: Record<string, unknown> = {
    jti: base64url(crypto.getRandomValues(new Uint8Array(16))),
    htm: input.method.toUpperCase(),
    htu: `${url.origin}${url.pathname}`,
    iat: Math.floor(input.nowMs / 1000),
  };
  if (input.token) claims.ath = base64url(await sha256(encoder.encode(input.token)));
  if (input.nonce) claims.nonce = input.nonce;
  const header = { typ: "dpop+jwt", alg: "ES256", jwk: key.jwk };
  const signed = [header, claims]
    .map((part) => base64url(encoder.encode(JSON.stringify(part))))
    .join(".");
  const signature = await crypto.subtle.sign(
    { name: "ECDSA", hash: "SHA-256" },
    key.privateKey,
    encoder.encode(signed),
  );
  return `${signed}.${base64url(new Uint8Array(signature))}`;
}

/** The key recordings are kept with until they are uploaded: not extractable either, so what a
 * shared computer keeps on its disk is no film of an interview. */
export function newStoreKey(): Promise<CryptoKey> {
  return crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}

export interface Sealed {
  iv: Uint8Array<ArrayBuffer>;
  data: ArrayBuffer;
}

export async function seal(key: CryptoKey, bytes: Uint8Array<ArrayBuffer>): Promise<Sealed> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  return { iv, data: await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, bytes) };
}

export async function open(key: CryptoKey, sealed: Sealed): Promise<Uint8Array<ArrayBuffer>> {
  const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: sealed.iv }, key, sealed.data);
  return new Uint8Array(plain);
}
