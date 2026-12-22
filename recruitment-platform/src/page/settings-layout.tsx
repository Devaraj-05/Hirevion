import { cn } from "@hirevion/ui";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { ROUTES, type RoutePath } from "@/auth/manifest";
import { can, type Session } from "@/auth/permissions";

/**
 * A settings page (C9): the list of the settings the reader may open, then the page. The list
 * comes from the manifest, so a new settings page appears here once it has an entry. In a narrow
 * window the list is a row above the page.
 */
export async function SettingsLayout({
  session,
  path,
  children,
}: {
  session: Session;
  path: RoutePath;
  children: ReactNode;
}) {
  const t = await getTranslations("settings");
  const titles = await getTranslations("routes");
  const pages = ROUTES.filter(
    (entry) =>
      entry.section === "settings" && !entry.nav && !entry.detail && can(session, entry.permission),
  );
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[12rem_minmax(0,1fr)] lg:gap-8">
      <nav aria-label={t("navigation")} className="min-w-0 overflow-x-auto">
        <ul className="flex gap-1 lg:grid lg:gap-0.5">
          {pages.map((page) => (
            <li key={page.path}>
              <Link
                href={page.path}
                aria-current={page.path === path ? "page" : undefined}
                className={cn(
                  "flex h-9 items-center whitespace-nowrap rounded-md px-3 text-sm transition-colors",
                  page.path === path
                    ? "bg-surface-sunken font-medium"
                    : "text-foreground/80 hover:bg-surface-sunken/60 hover:text-foreground",
                )}
              >
                {titles(page.titleKey)}
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="min-w-0 max-w-3xl">{children}</div>
    </div>
  );
}
