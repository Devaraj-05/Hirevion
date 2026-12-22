import { cn } from "@hirevion/ui";
import { type Ref, useId } from "react";
import { useTranslations } from "use-intl";
import { appList, type ListedApp, type SupportContact } from "../../checks/app-list";
import type { AppsToClose } from "../../native/commands";
import { Button } from "../../ui/kit";

/**
 * The apps that hold Start back, by name (C8-42, owner 2026-12-18), with how to quit each kind.
 * The page looks again by itself every few seconds, so the candidate only closes them; "Check
 * again" stays for the keyboard. Used before Start, when Start is refused, and on rejoin.
 * On rejoin the words say so: the candidate's two minutes are running.
 * `"failed"`: the look didn't work, so the candidate is asked to close everything themselves.
 */
export function AppsPanel({
  apps,
  rejoining = false,
  checking,
  onCheckAgain,
  onContinue,
  onContinueTest,
  support,
  className,
  ref,
}: {
  apps: AppsToClose | "failed";
  rejoining?: boolean;
  /** A "Check again" the candidate asked for is running. */
  checking: boolean;
  onCheckAgain: () => void;
  /** After a failed look: go on (the monitor still records what runs). */
  onContinue?: (() => void) | undefined;
  /** A test server's way past open apps (C8-29). */
  onContinueTest?: (() => void) | undefined;
  support: SupportContact | null;
  className?: string;
  ref?: Ref<HTMLElement>;
}) {
  const t = useTranslations("prepare.apps");
  const id = useId();
  const list = apps === "failed" ? null : appList(apps);
  const count = list ? list.windows.length + list.background.length : 0;

  return (
    <section
      ref={ref}
      aria-labelledby={`${id}-title`}
      className={cn(
        "grid gap-4 rounded-[6px] border border-border bg-surface-muted p-5 text-left",
        className,
      )}
    >
      <div className="grid gap-1">
        <h3 id={`${id}-title`} className="font-semibold text-[1.05rem] leading-snug">
          {list ? t(rejoining ? "rejoinTitle" : "title") : t("failedTitle")}
        </h3>
        <p className="text-muted-foreground">
          {list ? t(rejoining ? "rejoinLead" : "lead") : t("failedLead")}
        </p>
      </div>

      {list && list.windows.length > 0 ? (
        <AppGroup title={t("windows")} how={t("windowsHow")} apps={list.windows} />
      ) : null}
      {list && list.background.length > 0 ? (
        <AppGroup title={t("background")} how={t("backgroundHow")} apps={list.background} />
      ) : null}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button variant="secondary" disabled={checking} onClick={onCheckAgain}>
          {checking ? t("checking") : t("again")}
        </Button>
        {!list && onContinue ? <Button onClick={onContinue}>{t("continue")}</Button> : null}
        {list && onContinueTest ? (
          <Button variant="quiet" onClick={onContinueTest}>
            {t("continueTest")}
          </Button>
        ) : null}
        {list ? (
          <p className="text-[0.93rem] text-muted-foreground" aria-live="polite">
            {t("left", { count })}
          </p>
        ) : null}
      </div>

      {support ? (
        <p className="border-border border-t pt-3 text-[0.93rem] text-muted-foreground">
          {t("support", { company: support.company })}{" "}
          <span className="select-all font-medium text-foreground">{support.email}</span>
        </p>
      ) : null}
    </section>
  );
}

function AppGroup({ title, how, apps }: { title: string; how: string; apps: ListedApp[] }) {
  const id = useId();
  return (
    <div className="grid gap-2">
      <h4 id={id} className="font-medium">
        {title}
      </h4>
      <ul
        aria-labelledby={id}
        className="grid divide-y divide-border overflow-hidden rounded-[4px] border border-border bg-surface"
      >
        {apps.map((app) => (
          <li key={app.name} className="flex min-w-0 items-baseline gap-2 px-3.5 py-2.5">
            <span className="shrink-0 font-medium">{app.name}</span>
            {app.title ? (
              <span className="min-w-0 truncate text-[0.93rem] text-muted-foreground">
                {app.title}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <p className="text-[0.93rem] text-muted-foreground">{how}</p>
    </div>
  );
}
