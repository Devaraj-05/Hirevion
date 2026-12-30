import { getTranslations } from "next-intl/server";
import { ConsentCard } from "@/portal/consent-card";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { ProtectedDetailsLink } from "@/portal/protected-details-link";
import { getPortalConsents, requirePortalSession } from "@/portal/server";
import { TextMessagesLink } from "@/portal/text-messages-link";

export const generateMetadata = portalMetadata("consent");

/** What the candidate agreed to before each interview, and taking any of it back (ADR-0128): the
 * notice they read in the app names this page. */
export default async function PortalConsentPage() {
  await requirePortalSession();
  const t = await getTranslations("portal.consent");
  const records = await getPortalConsents();
  return (
    <>
      <PortalHeading page="consent" intro={t("intro")} />
      {records === null ? (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      ) : records.length === 0 ? (
        <p className="text-muted-foreground">{t("empty")}</p>
      ) : (
        <ul className="grid gap-6">
          {records.map((record) => (
            <li key={record.interview_id}>
              <ConsentCard record={record} />
            </li>
          ))}
        </ul>
      )}
      <TextMessagesLink />
      <ProtectedDetailsLink />
    </>
  );
}
