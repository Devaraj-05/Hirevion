import { failure } from "../failure";
import { browser } from "../runtime";

/**
 * Stands in for `@tauri-apps/api/core` in the browser build (ADR-0164): `vite.browser.config.ts`
 * points that import here. The screens call the same commands by the same names; this looks the
 * name up among the browser's own and never talks to a native side.
 */

export interface InvokeOptions {
  headers?: Record<string, string> | Headers;
}
export type InvokeArgs = Record<string, unknown> | Uint8Array | ArrayBuffer | number[];

export async function invoke<T>(
  name: string,
  args?: InvokeArgs,
  options?: InvokeOptions,
): Promise<T> {
  const command = browser().commands[name];
  if (!command) throw failure("not-in-a-browser", name);
  const answer = await command(args ?? {}, new Headers(options?.headers));
  return answer as T;
}

/** Progress of a command. Nothing in the browser reports any: there is no update to download. */
export class Channel<T = unknown> {
  onmessage: (message: T) => void = () => undefined;
}
