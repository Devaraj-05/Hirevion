import { Markdown } from "@hirevion/ui";
import Link from "next/link";
import { getLocale, getTranslations } from "next-intl/server";
import { isDisclosure } from "@/portal/disclosures";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { getNotices, getPortalSession } from "@/portal/server";

export const generateMetadata = portalMetadata("notices");

const AI_POINTS = ["resume", "interview", "never", "person", "ask"] as const;

/** PRD §83: what an interview may collect, and the six policies as they are now. Public, as the
 * invitation links here before the candidate has a password. */
export default async function PortalNoticesPage() {
  const t = await getTranslations("portal.noticesPage");
  // The policies in the reader's language where it has its own text (PRD §102).
  const [notices, session] = await Promise.all([getNotices(await getLocale()), getPortalSession()]);
  return (
    <>
      <PortalHeading page="notices" intro={t("intro")} />
      {notices === null ? (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      ) : (
        <div className="grid gap-10">
          <section aria-labelledby="collected" className="grid gap-2">
            <h2 id="collected" className="font-semibold text-lg">
              {t("collectedTitle")}
            </h2>
            <ul className="grid list-disc gap-1 pl-6 text-sm">
              {notices.disclosures.filter(isDisclosure).map((item) => (
                <li key={item}>{t(`disclosures.${item}`)}</li>
              ))}
            </ul>
          </section>
          {/* Audit Q150: AI's part in a decision, said apart from what is collected. */}
          <section aria-labelledby="ai" className="grid gap-2">
            <h2 id="ai" className="font-semibold text-lg">
              {t("ai.title")}
            </h2>
            <ul className="grid list-disc gap-1 pl-6 text-sm">
              {AI_POINTS.map((point) => (
                <li key={point}>{t(`ai.${point}`)}</li>
              ))}
            </ul>
            <p className="text-sm">
              <Link
                href="/requests"
                className="inline-flex min-h-6 items-center text-primary underline"
              >
                {t("ai.requests")}
              </Link>
            </p>
          </section>
          <nav aria-labelledby="contents" className="grid gap-2">
            <h2 id="contents" className="font-semibold text-lg">
              {t("policiesTitle")}
            </h2>
            <ul className="grid gap-1 text-sm">
              {notices.policies.map((policy) => (
                <li key={policy.key}>
                  <a
                    href={`#policy-${policy.key}`}
                    className="inline-flex min-h-6 items-center text-primary underline"
                  >
                    {policy.title}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          {notices.policies.map((policy) => (
            <section
              key={policy.key}
              id={`policy-${policy.key}`}
              aria-labelledby={`policy-${policy.key}-title`}
              className="grid scroll-mt-4 gap-3 border-border border-t pt-6"
            >
              <h2 id={`policy-${policy.key}-title`} className="font-semibold text-lg">
                {policy.title}
              </h2>
              <Markdown source={policy.body} idPrefix={policy.key} />
              <p className="text-sm">
                <Link
                  href={`/notices/${policy.key}`}
                  className="inline-flex min-h-6 items-center text-primary underline"
                >
                  {t("versions", { title: policy.title })}
                </Link>
              </p>
            </section>
          ))}
          {session ? (
            <p className="text-sm">{t("support", { email: session.organization.support_email })}</p>
          ) : null}
        </div>
      )}
    </>
  );
}
