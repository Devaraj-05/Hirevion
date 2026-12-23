import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { ROUTES, type RoutePath, SETTINGS_GROUPS } from "@/auth/manifest";
import { can, type Session } from "@/auth/permissions";
import { SettingsNav } from "./settings-nav";

/**
 * A settings page (C9): the list of the settings the reader may open, in its parts, then the
 * page. The list comes from the manifest, so a new settings page appears here once it has an
 * entry. In a narrow window the list is a menu above the page.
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
  const groups = SETTINGS_GROUPS.map((group) => ({
    key: group,
    label: t(`groups.${group}`),
    pages: ROUTES.filter((entry) => entry.group === group && can(session, entry.permission)).map(
      (entry) => ({ path: entry.path, title: titles(entry.titleKey) }),
    ),
  })).filter((group) => group.pages.length > 0);
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[12rem_minmax(0,1fr)] lg:gap-8">
      <SettingsNav label={t("navigation")} groups={groups} current={path} />
      <div className="min-w-0 max-w-3xl">{children}</div>
    </div>
  );
}
