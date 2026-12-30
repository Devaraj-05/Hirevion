import { browser } from "../runtime";

/** Stands in for `@tauri-apps/api/event` in the browser build (ADR-0164). */
export async function listen<T>(
  event: string,
  handler: (message: { event: string; id: number; payload: T }) => void,
): Promise<() => void> {
  return browser().bus.on(event, (payload) => handler({ event, id: 0, payload: payload as T }));
}
