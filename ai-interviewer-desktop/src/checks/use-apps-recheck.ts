import { useEffect, useRef } from "react";

/** How often the apps are looked at again while the candidate closes them. */
export const APPS_RECHECK_MS = 4_000;

/**
 * While `active`, looks at the running apps again every few seconds and whenever the window
 * comes back to the front (the candidate has been closing apps), never two looks at once
 * (C8-42: the candidate closes the apps and the page notices by itself).
 */
export function useAppsRecheck(active: boolean, look: () => Promise<void>): void {
  const current = useRef(look);
  current.current = look;
  useEffect(() => {
    if (!active) return;
    let busy = false;
    const again = () => {
      if (busy) return;
      busy = true;
      void current.current().finally(() => {
        busy = false;
      });
    };
    const timer = window.setInterval(again, APPS_RECHECK_MS);
    window.addEventListener("focus", again);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", again);
    };
  }, [active]);
}
