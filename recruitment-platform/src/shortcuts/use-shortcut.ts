"use client";

import { useEffect, useRef } from "react";
import { onPage, shortcutKey } from "./keys";

/** Runs `run` when `key` is pressed on the page (not in a dialog over it), for an action whose
 * button isn't in sight; a button in sight names its key itself (`aria-keyshortcuts`). */
export function useShortcut(key: string, run: () => void, enabled = true): void {
  const latest = useRef(run);
  useEffect(() => {
    latest.current = run;
  });
  useEffect(() => {
    if (!enabled) return;
    const pressed = (event: KeyboardEvent) => {
      if (event.repeat || shortcutKey(event) !== key || !onPage()) return;
      event.preventDefault();
      latest.current();
    };
    window.addEventListener("keydown", pressed);
    return () => window.removeEventListener("keydown", pressed);
  }, [key, enabled]);
}
