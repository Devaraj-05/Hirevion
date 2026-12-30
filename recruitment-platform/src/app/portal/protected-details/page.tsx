import { getTranslations } from "next-intl/server";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { ProtectedDetailsForm } from "@/portal/protected-details";
import { getPortalProtectedDetails, requirePortalSession } from "@/portal/server";

export const generateMetadata = portalMetadata("protectedDetails");

/** Details a candidate may choose to give so that the company can check its hiring is fair
 * (ADR-0143): nothing to do with an application, and only the candidate ever sees them. */
export default async function PortalProtectedDetailsPage() {
  await requirePortalSession();
  const t = await getTranslations("portal.protectedDetails");
  const details = await getPortalProtectedDetails();
  return (
    <>
      <PortalHeading page="protectedDetails" intro={t("intro")} />
      {details === null ? (
        <p className="text-sm">{t("notAsked")}</p>
      ) : (
        <ProtectedDetailsForm details={details} />
      )}
    </>
  );
}
