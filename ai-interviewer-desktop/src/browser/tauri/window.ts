import { browser } from "../runtime";

/** Stands in for `@tauri-apps/api/window` in the browser build (ADR-0164). */
export function getCurrentWindow() {
  return {
    setFullscreen: (on: boolean): Promise<void> => browser().page.setFullscreen(on),
    close: (): Promise<void> => browser().page.leave(),
    destroy: (): Promise<void> => browser().page.leave(),
  };
}
