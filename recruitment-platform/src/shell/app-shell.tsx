"use client";

import { IconButton, Sheet, SheetContent, SheetTrigger } from "@hirevion/ui";
import { Menu } from "lucide-react";
import { useTranslations } from "next-intl";
import { type ReactNode, useState } from "react";
import { can, type Session } from "@/auth/permissions";
import { HelpDesk } from "@/help/help-desk";
import { NotificationBell } from "@/notifications/bell";
import { Shortcuts } from "@/shortcuts/shortcuts";
import { TechnicalDesk } from "@/support/technical-desk";
import { OrganizationMark } from "./brand-mark";
import { CandidateSearch } from "./candidate-search";
import { Sidebar } from "./sidebar";
import { UserMenu } from "./user-menu";

interface AppShellProps {
  session: Session;
  devTools: boolean;
  children: ReactNode;
}

const SKIP_LINK =
  "sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-md";

/**
 * The recruiter host's frame, as a Mac app lays out a window: a sidebar of its own material with
 * the pages and, at its foot, the account; the page beside it. A narrow window folds the
 * sidebar into a sheet behind a bar that content scrolls under.
 */
export function AppShell({ session, devTools, children }: AppShellProps) {
  const t = useTranslations("shell");
  const app = useTranslations("app");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [keysShown, setKeysShown] = useState(false);
  // A development session has no account behind it: there is nobody it could find.
  const searches = session.source !== "dev" && can(session, "candidates.view");
  const finds = { jobs: can(session, "jobs.view"), interviews: can(session, "interviews.view") };
  const isTold = session.source !== "dev" && can(session, "notifications.view");

  return (
    <div className="flex min-h-dvh">
      <a href="#main" className={SKIP_LINK}>
        {t("skipToContent")}
      </a>
      <aside className="sticky top-0 hidden h-dvh w-60 shrink-0 flex-col border-separator border-r bg-sidebar md:flex">
        <div className="flex h-16 items-center gap-2.5 px-5 font-semibold text-[1.0625rem] tracking-tight">
          <OrganizationMark session={session} collapsed={false} fallback={app("name")} />
          {isTold ? (
            <span className="ml-auto">
              <NotificationBell />
            </span>
          ) : null}
        </div>
        {searches ? (
          <div className="px-3 pb-1">
            <CandidateSearch {...finds} />
          </div>
        ) : null}
        <div className="flex-1 overflow-y-auto px-3 py-2">
          <Sidebar session={session} />
        </div>
        <div className="border-separator border-t p-2">
          <UserMenu session={session} devTools={devTools} onShortcuts={() => setKeysShown(true)} />
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="chrome sticky top-0 z-30 flex h-14 items-center gap-2 border-separator border-b px-4 md:hidden">
          <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
            <SheetTrigger asChild>
              <IconButton label={t("openNavigation")} icon={<Menu aria-hidden />} />
            </SheetTrigger>
            <SheetContent title={t("navigationTitle")} closeLabel={t("close")}>
              <div className="flex h-full flex-col gap-4">
                <Sidebar session={session} onNavigate={() => setMobileNavOpen(false)} />
                <div className="mt-auto border-separator border-t pt-2">
                  <UserMenu
                    session={session}
                    devTools={devTools}
                    onShortcuts={() => {
                      setMobileNavOpen(false);
                      setKeysShown(true);
                    }}
                  />
                </div>
              </div>
            </SheetContent>
          </Sheet>
          <span className="flex items-center gap-2 font-semibold tracking-tight">
            <OrganizationMark session={session} collapsed={false} fallback={app("name")} />
          </span>
          <span className="ml-auto flex items-center gap-1">
            {searches ? <CandidateSearch compact {...finds} /> : null}
            {isTold ? <NotificationBell /> : null}
          </span>
        </header>
        {/* A development session has no account behind it, so nobody can ask it for help. */}
        {session.source !== "dev" && can(session, "interviews.manage") ? (
          <>
            <HelpDesk />
            <TechnicalDesk />
          </>
        ) : null}
        <main id="main" tabIndex={-1} className="flex-1 outline-none">
          <div className="mx-auto w-full max-w-[1280px] px-6 pt-8 pb-12 lg:px-10">{children}</div>
        </main>
      </div>
      <Shortcuts help={keysShown} onHelp={setKeysShown} />
    </div>
  );
}
