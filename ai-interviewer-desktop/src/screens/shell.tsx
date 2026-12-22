import type { ReactNode } from "react";
import { useTranslations } from "use-intl";
import type { SupportContact } from "../checks/app-list";
import { organizationLabel, organizationLogo } from "../native/brand";
import type { Profile } from "../native/commands";
import { Mark } from "../ui/brand";
import { HelpAnswered, HelpButton } from "../ui/help";
import { Button } from "../ui/kit";

/**
 * The frame every screen sits in. The window itself never scrolls (a desktop app, product
 * owner, 2026-11-16): the bar stays put and a screen's content scrolls under it only when it
 * can't fit. `immersive` (the interview) hands the whole window to the screen; `bare` keeps the bar
 * and hands over the rest (the page before the interview, which has a bar of its own at the foot).
 */
export function Shell({
  profile,
  support,
  onSignOut,
  immersive = false,
  bare = false,
  children,
}: {
  profile?: Profile | undefined;
  /** Who to write to for help; unknown before sign-in. */
  support: SupportContact | null;
  onSignOut?: (() => void) | undefined;
  immersive?: boolean;
  bare?: boolean;
  children: ReactNode;
}) {
  const t = useTranslations("app");
  if (immersive) return <div className="h-full overflow-hidden">{children}</div>;
  const logo = profile ? organizationLogo(profile.organization) : null;
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="bar">
        <Mark />
        <span className="font-semibold text-[1.05rem] tracking-[-0.005em]">{t("wordmark")}</span>
        {profile ? (
          <>
            <span aria-hidden className="bar-rule" />
            {logo ? <img src={logo} alt="" className="bar-logo" /> : null}
            <span className="bar-title text-muted-foreground">
              {organizationLabel(profile.organization)}
            </span>
          </>
        ) : null}
        <div className="ml-auto flex min-w-0 items-center gap-1 text-[0.93rem]">
          {profile ? (
            <span className="mr-2 truncate text-muted-foreground max-md:sr-only">
              {profile.candidate.email}
            </span>
          ) : null}
          <HelpButton support={support} />
          {profile && onSignOut ? (
            <Button variant="quiet" className="px-2.5" onClick={onSignOut}>
              {t("signOut")}
            </Button>
          ) : null}
        </div>
      </header>
      <HelpAnswered />
      {bare ? (
        <main className="min-h-0 flex-1">{children}</main>
      ) : (
        <main className="relative min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex min-h-full w-full max-w-5xl flex-col px-6 py-9">
            {children}
          </div>
        </main>
      )}
    </div>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="text-[0.93rem] text-danger">
      {children}
    </p>
  );
}
