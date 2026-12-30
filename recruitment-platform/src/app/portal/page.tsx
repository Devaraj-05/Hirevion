import { EmptyState } from "@hirevion/ui";
import { CalendarClock } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { InterviewCard } from "@/portal/interview-card";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { ProtectedDetailsLink } from "@/portal/protected-details-link";
import { getPortalInterviews, getPortalUpdates, requirePortalSession } from "@/portal/server";
import { TextMessagesLink } from "@/portal/text-messages-link";
import { Updates } from "@/portal/updates";
import { Welcome } from "@/portal/welcome";

export const generateMetadata = portalMetadata("status");

/** The candidate's interviews, their windows and countdowns (master plan §6.3). */
export default async function PortalHomePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const session = await requirePortalSession();
  const first = (await searchParams).welcome === "1";
  const t = await getTranslations("portal.interviews");
  const [list, updates] = await Promise.all([getPortalInterviews(), getPortalUpdates()]);
  const choose = list?.interviews.some((one) => one.booking && !one.booking.booked) ?? false;
  const browser = list?.interviews.some((one) => one.browser_link) ?? false;
  return (
    <>
      <PortalHeading page="status" intro={t("intro")} />
      {first ? <Welcome email={session.account.email} choose={choose} browser={browser} /> : null}
      {list === null ? (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      ) : list.interviews.length === 0 ? (
        <EmptyState icon={<CalendarClock />} title={t("empty")} description={t("emptyHint")} />
      ) : (
        <ul className="grid gap-4">
          {list.interviews.map((interview) => (
            <li key={interview.id}>
              <InterviewCard interview={interview} serverNow={list.now} />
            </li>
          ))}
        </ul>
      )}
      <Updates updates={updates} />
      <TextMessagesLink />
      <ProtectedDetailsLink />
    </>
  );
}
