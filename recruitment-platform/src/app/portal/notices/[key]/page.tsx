import { Markdown } from "@hirevion/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { getFormatter, getLocale, getTranslations } from "next-intl/server";
import { getPolicy } from "@/portal/server";

interface PolicyPageProps {
  params: Promise<{ key: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

async function load({ params, searchParams }: PolicyPageProps) {
  const [{ key }, query] = await Promise.all([params, searchParams]);
  const version = typeof query.version === "string" ? query.version : null;
  return getPolicy(key, version, await getLocale());
}

export async function generateMetadata(props: PolicyPageProps): Promise<Metadata> {
  const [policy, t] = await Promise.all([load(props), getTranslations("portal.pages")]);
  return {
    title: policy.ok ? policy.data.title : t("policy"),
    robots: { index: false, follow: false },
  };
}

/** One policy, as it is now or as an earlier version said it (ADR-0128). Public, like the notices:
 * a consent links to the exact text the candidate was shown. */
export default async function PortalPolicyPage(props: PolicyPageProps) {
  const answer = await load(props);
  if (!answer.ok) {
    if (answer.missing) notFound();
    // The API is away for a moment: the policy exists, so this isn't a page that's missing.
    const pages = await getTranslations("portal.pages");
    const notices = await getTranslations("portal.noticesPage");
    return (
      <div className="grid gap-2">
        <h1 className="font-semibold text-2xl tracking-tight">{pages("policy")}</h1>
        <p role="alert" className="text-sm">
          {notices("loadFailed")}
        </p>
      </div>
    );
  }
  const policy = answer.data;
  const t = await getTranslations("portal.policyPage");
  const format = await getFormatter();
  const day = (version: string) =>
    format.dateTime(new Date(`${version}T00:00:00Z`), { dateStyle: "long", timeZone: "UTC" });
  return (
    <article className="grid gap-6">
      <div className="grid gap-2">
        <h1 className="font-semibold text-2xl tracking-tight">{policy.title}</h1>
        <p className="text-muted-foreground">{t("version", { date: day(policy.version) })}</p>
      </div>
      {policy.current ? null : (
        <p className="rounded-md bg-warning-subtle px-3 py-2 text-sm">
          {t("older")}{" "}
          <Link href={`/notices/${policy.key}`} className="font-medium underline">
            {t("readCurrent")}
          </Link>
        </p>
      )}
      <Markdown source={policy.body} idPrefix={policy.key} policiesAt="/notices/" />
      <section aria-labelledby="versions" className="grid gap-2 border-border border-t pt-6">
        <h2 id="versions" className="font-semibold text-lg">
          {t("versions")}
        </h2>
        <ul className="grid gap-3 text-sm">
          {policy.versions.map((version) => (
            <li key={version.version} className="grid gap-0.5">
              {version.version === policy.version ? (
                <span className="font-medium">{day(version.version)}</span>
              ) : (
                <Link
                  href={`/notices/${policy.key}?version=${version.version}`}
                  className="inline-flex min-h-6 w-fit items-center font-medium text-primary underline"
                >
                  {day(version.version)}
                </Link>
              )}
              <span className="text-muted-foreground">{version.changes}</span>
            </li>
          ))}
        </ul>
      </section>
    </article>
  );
}
