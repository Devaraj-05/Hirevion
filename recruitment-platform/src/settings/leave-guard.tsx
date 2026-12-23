"use client";

import { Button, Dialog, DialogContent } from "@hirevion/ui";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";

/** Asks before unsaved changes are lost: one guard at a time, the form that has changes. */
type Ask = (go: () => void) => void;
let guard: Ask | null = null;

/** Runs `go`, or first asks when a form on the page has unsaved changes. */
export function useMayLeave(): Ask {
  return (go) => (guard ? guard(go) : go());
}

/**
 * While `changed`, following a link in the app asks first, and closing the tab gets the browser's
 * own question. Going back in the browser's history isn't caught: Next.js gives no way to.
 */
export function LeaveGuard({ changed }: { changed: boolean }) {
  const t = useTranslations("settings.leave");
  const router = useRouter();
  const [going, setGoing] = useState<(() => void) | null>(null);

  useEffect(() => {
    if (!changed) return;
    const ask: Ask = (go) => setGoing(() => go);
    guard = ask;
    const closing = (event: BeforeUnloadEvent) => event.preventDefault();
    const clicked = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0) return;
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = (event.target as Element | null)?.closest?.("a[href]");
      if (!(link instanceof HTMLAnchorElement)) return;
      if (link.target === "_blank" || link.hasAttribute("download")) return;
      const to = new URL(link.href, window.location.href);
      if (to.origin !== window.location.origin || to.pathname.startsWith("/api/")) return;
      if (to.pathname === window.location.pathname) return;
      event.preventDefault();
      event.stopPropagation();
      ask(() => router.push(`${to.pathname}${to.search}${to.hash}`));
    };
    window.addEventListener("beforeunload", closing);
    document.addEventListener("click", clicked, true);
    return () => {
      if (guard === ask) guard = null;
      window.removeEventListener("beforeunload", closing);
      document.removeEventListener("click", clicked, true);
    };
  }, [changed, router]);

  if (!going) return null;
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : setGoing(null))}>
      <DialogContent title={t("title")} description={t("lead")} closeLabel={t("stay")}>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setGoing(null)}>
            {t("stay")}
          </Button>
          <Button
            variant="danger"
            onClick={() => {
              setGoing(null);
              going();
            }}
          >
            {t("leave")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
