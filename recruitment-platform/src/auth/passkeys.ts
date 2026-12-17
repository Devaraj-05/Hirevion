import { type components, isApiProblem } from "@hirevion/api-client";
import { apiClient } from "@/data/api";
import { createCredential, getCredential, PasskeyError } from "./webauthn";

/**
 * Passkeys (D4-5, ADR-0102): each ceremony asks the API for options, lets the browser make or
 * use the passkey, and sends its answer back under the ceremony's id.
 */

export type Passkey = components["schemas"]["PasskeyOut"];

type Options = Record<string, unknown>;

/** Why a passkey sign-in or confirmation didn't work. `sso`: the organisation signs this
 * person in only through its identity provider. */
export type PasskeyResult =
  | { ok: true }
  | { ok: false; reason: "cancelled" | "unsupported" | "invalid" | "sso" | "unavailable" };

function refused(error: unknown): PasskeyResult {
  if (error instanceof PasskeyError) {
    const reason = error.reason === "cancelled" || error.reason === "unsupported";
    return { ok: false, reason: reason ? error.reason : "invalid" };
  }
  if (isApiProblem(error) && error.code === "sso-required") return { ok: false, reason: "sso" };
  if (isApiProblem(error) && [400, 401].includes(error.status)) {
    return { ok: false, reason: "invalid" };
  }
  return { ok: false, reason: "unavailable" };
}

/** Signs in with a passkey the browser offers; no email or password is asked. */
export async function signInWithPasskey(): Promise<PasskeyResult> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/passkeys/login/options");
    const credential = await getCredential(data?.options as Options);
    await apiClient().POST("/api/v1/auth/passkeys/login", {
      body: { ceremony: String(data?.ceremony), credential },
    });
    return { ok: true };
  } catch (error) {
    return refused(error);
  }
}

/** Confirms a sensitive change (step-up) with one of the user's passkeys. */
export async function confirmWithPasskey(): Promise<PasskeyResult> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/step-up/passkey/options");
    const credential = await getCredential(data?.options as Options);
    await apiClient().POST("/api/v1/auth/step-up/passkey", {
      body: { ceremony: String(data?.ceremony), credential },
    });
    return { ok: true };
  } catch (error) {
    return refused(error);
  }
}

export async function listPasskeys(): Promise<Passkey[]> {
  const { data } = await apiClient().GET("/api/v1/auth/passkeys");
  return data ?? [];
}

/** Registers a new passkey under `name`. Throws a `PasskeyError` when the browser doesn't
 * make one, and the API's problem otherwise (`step-up-required` first, for `useStepUp`). */
export async function registerPasskey(name: string): Promise<Passkey> {
  const { data: ceremony } = await apiClient().POST("/api/v1/auth/passkeys/registration/options");
  const credential = await createCredential(ceremony?.options as Options);
  const { data } = await apiClient().POST("/api/v1/auth/passkeys", {
    body: { ceremony: String(ceremony?.ceremony), credential, name },
  });
  return data as Passkey;
}

export async function renamePasskey(id: string, name: string): Promise<Passkey> {
  const { data } = await apiClient().PATCH("/api/v1/auth/passkeys/{passkey_id}", {
    params: { path: { passkey_id: id } },
    body: { name },
  });
  return data as Passkey;
}

export async function removePasskey(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/auth/passkeys/{passkey_id}", {
    params: { path: { passkey_id: id } },
  });
}
