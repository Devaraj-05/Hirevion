import { getTranslations } from "next-intl/server";
import { FutureJobsPanel } from "@/portal/future-jobs";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { getPortalFutureJobs, requirePortalSession } from "@/portal/server";

export const generateMetadata = portalMetadata("futureJobs");

/** Whether the company may keep the candidate's details for other jobs, and the jobs it asked
 * them about (ADR-0144): the invitation email links here. */
export default async function PortalFutureJobsPage() {
  await requirePortalSession();
  const t = await getTranslations("portal.futureJobs");
  const state = await getPortalFutureJobs();
  return (
    <>
      <PortalHeading page="futureJobs" intro={t("intro")} />
      {state === null ? (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      ) : (
        <FutureJobsPanel state={state} />
      )}
    </>
  );
}
