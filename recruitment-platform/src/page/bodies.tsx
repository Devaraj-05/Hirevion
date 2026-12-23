import { EmptyState } from "@hirevion/ui";
import { Construction, LayoutGrid } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { type ManifestRoute, ROUTES, SETTINGS_GROUPS } from "@/auth/manifest";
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

/** A section's own page: links to the section's pages the session may open, in the section's parts
 * when it has them (Settings). */
export async function SectionIndexBody({ session, route }: PageBodyProps) {
  const pages = ROUTES.filter(
    (entry) =>
      entry.section === route.section &&
      entry !== route &&
      !entry.detail &&
      can(session, entry.permission),
  );
  const parts = await getTranslations("settings.groups");
  const groups = SETTINGS_GROUPS.map((key) => ({
    key,
    pages: pages.filter((page) => page.group === key),
  })).filter((group) => group.pages.length > 0);
  if (groups.length === 0) return <PageCards pages={pages} />;
  return (
    <div className="grid gap-8">
      {groups.map((group) => (
        <section key={group.key} aria-labelledby={`part-${group.key}`} className="grid gap-3">
          <h2 id={`part-${group.key}`} className="font-semibold text-[1.0625rem]">
            {parts(group.key)}
          </h2>
          <PageCards pages={group.pages} />
        </section>
      ))}
    </div>
  );
}

async function PageCards({ pages }: { pages: readonly ManifestRoute[] }) {
  const titles = await getTranslations("routes");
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
