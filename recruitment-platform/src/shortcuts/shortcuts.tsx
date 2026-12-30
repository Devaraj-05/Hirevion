"use client";

import { Dialog, DialogContent, Label, Switch } from "@hirevion/ui";
import { useTranslations } from "next-intl";
import { useEffect, useId } from "react";
import { layerOnTop, shortcutKey, useSingleKeys } from "./keys";

/** What each key does, by where it works. */
const GROUPS = [
  { id: "anywhere", keys: ["find", "help"] },
  { id: "lists", keys: ["down", "up", "open", "tick"] },
  { id: "candidates", keys: ["next", "previous", "yes", "no", "close"] },
] as const;
const CAPS = {
  find: "Ctrl K",
  help: "?",
  down: "J",
  up: "K",
  open: "Enter",
  tick: "X",
  next: "J",
  previous: "K",
  yes: "S",
  no: "R",
  close: "Esc",
} as const;

const inSight = (element: Element) => !element.closest("[hidden]");

/** What a row opens, which is what gets the focus: its first link or button. */
function opener(row: Element): HTMLElement | null {
  return row.querySelector<HTMLElement>("a[href], button:not([role=checkbox])");
}

/** The focus on the next or previous row of the lists in sight; from outside them, the first. */
function moveRow(layer: HTMLElement, step: 1 | -1): boolean {
  const rows = [...layer.querySelectorAll("tbody tr")].filter((row) => inSight(row) && opener(row));
  if (rows.length === 0) return false;
  const at = rows.findIndex((row) => row.contains(document.activeElement));
  const to = at === -1 ? 0 : Math.min(Math.max(at + step, 0), rows.length - 1);
  const target = opener(rows[to] as Element);
  target?.focus();
  target?.scrollIntoView({ block: "nearest" });
  return true;
}

/**
 * The app's single-key shortcuts and the list of them (C9-12). A key presses the button or link
 * in sight that names it (`aria-keyshortcuts`), in the dialog on top or else on the page, so a
 * shortcut only ever does what the screen offers, with the same questions asked. J and K
 * otherwise move between the rows of a list; `?` shows the list of keys.
 */
export function Shortcuts({ help, onHelp }: { help: boolean; onHelp: (open: boolean) => void }) {
  const t = useTranslations("shell.shortcuts");
  const id = useId();
  const [single, setSingle] = useSingleKeys();

  useEffect(() => {
    const pressed = (event: KeyboardEvent) => {
      const key = shortcutKey(event);
      if (!key) return;
      const layer = layerOnTop();
      if (!layer) return;
      if (key === "?") {
        event.preventDefault();
        onHelp(true);
        return;
      }
      const moves = key === "j" || key === "k";
      if (event.repeat && !moves) return;
      const named = /^[a-z]$/.test(key)
        ? [...layer.querySelectorAll<HTMLElement>(`[aria-keyshortcuts="${key.toUpperCase()}"]`)]
        : [];
      const found = named.find((one) => inSight(one));
      if (found) {
        event.preventDefault();
        if (!found.matches(":disabled")) found.click();
        return;
      }
      if (moves && moveRow(layer, key === "j" ? 1 : -1)) event.preventDefault();
    };
    window.addEventListener("keydown", pressed);
    return () => window.removeEventListener("keydown", pressed);
  }, [onHelp]);

  return (
    <Dialog open={help} onOpenChange={onHelp}>
      <DialogContent title={t("title")} description={t("lead")} closeLabel={t("close")}>
        <div className="grid gap-5">
          {GROUPS.map((group) => (
            <section key={group.id} aria-labelledby={`${id}-${group.id}`} className="grid gap-1.5">
              <h3 id={`${id}-${group.id}`} className="font-semibold text-sm">
                {t(`groups.${group.id}`)}
              </h3>
              <dl className="grid divide-y divide-separator text-sm">
                {group.keys.map((key) => (
                  <div key={key} className="flex items-center justify-between gap-4 py-1.5">
                    <dt>{t(`keys.${key}`)}</dt>
                    <dd>
                      <kbd className="inline-grid min-w-7 place-items-center rounded-md border border-border bg-surface-muted px-1.5 py-0.5 font-sans text-xs">
                        {CAPS[key]}
                      </kbd>
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          <div className="flex items-start justify-between gap-4 border-separator border-t pt-4">
            <div className="grid gap-0.5">
              <Label htmlFor={`${id}-single`}>{t("single")}</Label>
              <p id={`${id}-hint`} className="text-muted-foreground text-xs">
                {t("singleHint")}
              </p>
            </div>
            <Switch
              id={`${id}-single`}
              checked={single}
              onCheckedChange={setSingle}
              aria-describedby={`${id}-hint`}
            />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
