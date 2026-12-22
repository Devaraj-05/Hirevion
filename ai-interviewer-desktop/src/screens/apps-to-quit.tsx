import { useEffect, useRef } from "react";
import { useTranslations } from "use-intl";
import { holdingStart, type NamedApp } from "../checks/apps";
import type { Support } from "../native/brand";
import type { AppsToClose } from "../native/commands";

/**
 * The apps that hold Start (or a rejoin) back, by name (owner, 2026-12-18; ADR-0104 amends
 * ADR-0074's "no names"): the open windows, the blocked apps running without one, how to quit
 * each kind, and whom to ask about one that can't be stopped. Only apps found running are named,
 * and nothing says which open windows the policy blocks.
 */
export function AppsToQuit({ apps, support }: { apps: AppsToClose; support: Support }) {
  const t = useTranslations("apps");
  const { windows, background } = holdingStart(apps);
  return (
    <div className="grid gap-4 text-left text-[0.92rem]">
      <p role="status" className="font-medium">
        {t("count", { count: windows.length + background.length })}
      </p>
      {windows.length > 0 ? (
        <AppGroup title={t("windows")} how={t("windowsHow")} apps={windows} />
      ) : null}
      {background.length > 0 ? (
        <AppGroup title={t("background")} how={t("backgroundHow")} apps={background} />
      ) : null}
      <p className="select-text text-muted-foreground">
        {support.email
          ? t("support", { company: support.company, email: support.email })
          : t("supportNoEmail", { company: support.company })}
      </p>
    </div>
  );
}

function AppGroup({ title, how, apps }: { title: string; how: string; apps: NamedApp[] }) {
  return (
    <div className="grid gap-1.5">
      <h3 className="font-semibold">{title}</h3>
      <ul className="grid divide-y divide-border/70 rounded-xl border border-border/70 bg-surface">
        {apps.map(({ name, title: window }) => (
          <li key={name} className="flex min-w-0 items-baseline gap-3 px-4 py-2.5">
            <span className="shrink-0 font-medium">{name}</span>
            {window ? (
              <span className="min-w-0 truncate text-muted-foreground">{window}</span>
            ) : null}
          </li>
        ))}
      </ul>
      <p className="max-w-[60ch] text-muted-foreground leading-relaxed">{how}</p>
    </div>
  );
}

/** Looks again when the candidate comes back to this window from closing the others. */
export function useCheckOnReturn(check: () => void, active: boolean): void {
  const latest = useRef(check);
  latest.current = check;
  useEffect(() => {
    if (!active) return;
    const back = () => latest.current();
    window.addEventListener("focus", back);
    return () => window.removeEventListener("focus", back);
  }, [active]);
}
