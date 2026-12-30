import type { CommandError } from "../native/commands";

/** What a command rejects with: the shape the desktop's Rust gives (`CommandError`). */
export function failure(
  code: string,
  detail: string | null = null,
  extra: Record<string, unknown> = {},
): CommandError {
  return { code, detail, extra };
}

/** An answer of the API that wasn't a success, or no answer at all (`status` 0). */
export class ApiFailure extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly detail: string | null = null,
    readonly body: Record<string, unknown> = {},
    readonly retryAfterMs: number | null = null,
  ) {
    super(`${code} (${status})`);
    this.name = "ApiFailure";
  }

  is(code: string): boolean {
    return this.code === code;
  }
}

/** The word for anything that went wrong, as the screens and the log know it. */
export function codeOf(error: unknown): string {
  if (error instanceof ApiFailure) return error.code;
  if (typeof error === "object" && error !== null && "code" in error) {
    const { code } = error as { code: unknown };
    if (typeof code === "string") return code;
  }
  return "unexpected";
}

/** Every command rejects with a plain `CommandError`, as over the desktop's bridge. */
export function asCommandError(error: unknown): CommandError {
  if (error instanceof ApiFailure) return failure(error.code, error.detail, error.body);
  if (typeof error === "object" && error !== null && !(error instanceof Error)) {
    const { code } = error as { code?: unknown };
    if (typeof code === "string") return error as CommandError;
  }
  return failure("unexpected", error instanceof Error ? error.message : String(error));
}
