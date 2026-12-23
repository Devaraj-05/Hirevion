"use client";

import { newIdempotencyKey } from "@hirevion/api-client";
import { useRef, useState } from "react";

/** An `Idempotency-Key` for a form: one per attempt, kept while the form is open so a retry of
 * the same submit is the same request, and made on first use (not on every render). */
export function useIdempotencyKey() {
  const key = useRef<string | null>(null);
  return {
    /** The key for this attempt. */
    current(): string {
      key.current ??= newIdempotencyKey();
      return key.current;
    },
    /** After a success: the next submit is a new request. */
    renew(): void {
      key.current = null;
    },
  };
}

/** A key for each different request of a form that sends several, or that may be changed after a
 * failed try: the same request again has the same key, a changed one a new key. */
export function useRequestKeys(): (request: unknown) => string {
  const [keyFor] = useState(() => {
    const keys = new Map<string, string>();
    return (request: unknown) => {
      const text = JSON.stringify(request);
      const key = keys.get(text) ?? newIdempotencyKey();
      keys.set(text, key);
      return key;
    };
  });
  return keyFor;
}
