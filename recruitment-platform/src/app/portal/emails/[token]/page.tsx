import { getTranslations } from "next-intl/server";
import { EmailPreference } from "@/portal/email-preference";
import { PortalCard, portalMetadata } from "@/portal/portal-page";
import { type EmailPreferenceState, portalGet } from "@/portal/server";

export const generateMetadata = portalMetadata("emails");

/** Where the link at the foot of a recruiter's email leads (Q42; ADR-0121): the candidate stops
 * those emails, or gets them again. Opening it changes nothing, since mail programs open links
 * by themselves; no sign-in is needed. */
export default async function PortalEmailsPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const pages = await getTranslations("portal.pages");
  const state = await portalGet<EmailPreferenceState>(
    `/mail/preferences/${encodeURIComponent(token)}`,
    undefined,
  );
  return (
    <PortalCard>
      <h1 className="font-semibold text-xl">{pages("emails")}</h1>
      <EmailPreference token={token} initial={state} />
    </PortalCard>
  );
}
