import { EmptyState } from "@hirevion/ui";
import { BellOff, Construction, LayoutGrid } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { type ManifestRoute, ROUTES } from "@/auth/manifest";
import { can, type Session } from "@/auth/permissions";
import { INDEX_ICONS, indexed } from "./section-index";

/** What a guarded page renders below its header and tabs. */
export interface PageBodyProps {
  session: Session;
  route: ManifestRoute;
  params: URLSearchParams;
}

/** Until a page's sub-project lands: an empty state naming it. */
export async function PlaceholderBody({ route }: PageBodyProps) {
  const t = await getTranslations("placeholder");
  return (
    <EmptyState
      icon={<Construction />}
      title={t("title")}
      description={t("description", { owner: route.owner })}
    />
  );
}

/** A section's own page: links to the section's pages the session may open. */
export async function SectionIndexBody({ session, route }: PageBodyProps) {
  const titles = await getTranslations("routes");
  const pages = ROUTES.filter(
    (entry) =>
      entry.section === route.section &&
      entry !== route &&
      !entry.detail &&
      can(session, entry.permission),
  );
  const hints = await getTranslations("routeHints");
  return (
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {pages.map((page) => {
        const key = page.titleKey;
        const Icon = indexed(key) ? INDEX_ICONS[key] : LayoutGrid;
        return (
          <li key={page.path}>
            <Link
              href={page.path}
              className="surface-card group flex h-full items-start gap-3.5 p-4 transition-colors hover:border-accent/60"
            >
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-accent-subtle text-accent">
                <Icon className="size-[1.05rem]" aria-hidden />
              </span>
              <span className="grid gap-0.5">
                <span className="font-medium">{titles(page.titleKey)}</span>
                {indexed(key) ? (
                  <span className="text-muted-foreground text-sm">{hints(key)}</span>
                ) : null}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

export async function NotificationsBody() {
  const t = await getTranslations("shell.notifications");
  return <EmptyState icon={<BellOff />} title={t("empty")} description={t("emptyHint")} />;
}
