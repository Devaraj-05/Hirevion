import { getTranslations } from "next-intl/server";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { getPortalTexts, requirePortalSession } from "@/portal/server";
import { TextMessages } from "@/portal/text-messages";

export const generateMetadata = portalMetadata("texts");

/** Texts and WhatsApp messages about the candidate's interviews: theirs to turn on and off
 * (ADR-0153). */
export default async function PortalTextsPage() {
  await requirePortalSession();
  const t = await getTranslations("portal.texts");
  const channels = await getPortalTexts();
  return (
    <>
      <PortalHeading page="texts" intro={t("intro")} />
      {channels.length === 0 ? (
        <p className="text-sm">{t("notOffered")}</p>
      ) : (
        <TextMessages channels={channels} />
      )}
    </>
  );
}
