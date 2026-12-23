import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { PortalLink } from "@/portal/forms";
import { PortalCard, portalMetadata } from "@/portal/portal-page";

export const generateMetadata = portalMetadata("invitation");

/** The invitation email's link (PRD §25), which works once: the candidate chooses their password
 * here, which confirms their email address and signs them in (ADR-0123). */
export default async function PortalInvitationPage({
  params,
}: {
  params: Promise<{ token: string }>;
}) {
  const { token } = await params;
  const pages = await getTranslations("portal.pages");
  const nav = await getTranslations("portal.nav");
  return (
    <PortalCard>
      <h1 className="font-semibold text-xl">{pages("invitation")}</h1>
      <PortalLink mode="set" token={token} />
      <Link href="/notices" className="text-primary text-sm underline">
        {nav("notices")}
      </Link>
    </PortalCard>
  );
}
