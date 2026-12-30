import Link from "next/link";
import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";
import { brandLook, PortalBrand } from "@/portal/brand";
import { LanguageSwitcher } from "@/shell/language-switcher";
import type { CareersOrganization } from "./server";

const LINK = "inline-flex min-h-6 items-center text-primary underline";
const FOOT = "inline-flex min-h-6 items-center hover:text-foreground hover:underline";

function webLink(value: string | null): string | null {
  return value && /^https:\/\//i.test(value) ? value : null;
}

/** A careers page: the organisation's name and logo at the top, where its data notices are at the
 * foot, and nothing of the product's own navigation. */
export async function CareersFrame({
  organization,
  children,
}: {
  organization: CareersOrganization | null;
  children: ReactNode;
}) {
  const t = await getTranslations("careers");
  const app = await getTranslations("app");
  const shell = await getTranslations("shell");
  const brand = organization?.brand ?? null;
  const { accent } = brandLook(brand);
  const company = brand?.name ?? "";
  const website = webLink(organization?.website ?? null);
  const privacy = webLink(organization?.privacy_url ?? null);
  const mark = <PortalBrand brand={brand} fallback={app("name")} />;
  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:shadow-md"
      >
        {shell("skipToContent")}
      </a>
      <header
        className="border-border border-b bg-surface"
        style={accent ? { borderTop: `3px solid ${accent}` } : undefined}
      >
        <div className="mx-auto flex min-h-14 max-w-4xl flex-wrap items-center justify-between gap-3 px-4 py-2">
          {organization ? (
            <Link href={`/careers/${organization.slug}`} className="min-w-0 rounded-md">
              {mark}
            </Link>
          ) : (
            mark
          )}
          <div className="flex items-center gap-3 text-sm">
            {website ? (
              <a href={website} className={LINK}>
                {t("website", { company })}
              </a>
            ) : null}
            <LanguageSwitcher />
          </div>
        </div>
      </header>
      <main
        id="main"
        tabIndex={-1}
        className="mx-auto w-full max-w-4xl flex-1 px-4 py-10 outline-none"
      >
        {children}
      </main>
      <footer className="border-border border-t">
        <div className="mx-auto flex max-w-4xl flex-wrap gap-x-5 gap-y-1 px-4 py-5 text-muted-foreground text-sm">
          {privacy ? (
            <a href={privacy} className={FOOT}>
              {t("privacy", { company })}
            </a>
          ) : null}
          <Link href="/notices" className={FOOT}>
            {t("notices")}
          </Link>
          <Link href="/login" className={FOOT}>
            {t("signIn")}
          </Link>
          {organization ? (
            <span className="inline-flex min-h-6 items-center">
              {t("help", { email: organization.support_email })}
            </span>
          ) : null}
        </div>
      </footer>
    </div>
  );
}

/** Said in the page's place: there is none, or it can't be shown just now. */
export async function CareersNotice({ kind }: { kind: "missing" | "failed" }) {
  const t = await getTranslations("careers");
  return (
    <CareersFrame organization={null}>
      <h1 className="font-semibold text-2xl tracking-tight">{t(`${kind}Title`)}</h1>
      <p className="mt-2 text-muted-foreground">{t(`${kind}Text`)}</p>
    </CareersFrame>
  );
}
