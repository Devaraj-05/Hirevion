import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { getPortalTimes, requirePortalSession } from "@/portal/server";
import { TimePicker } from "@/portal/time-picker";

export const generateMetadata = portalMetadata("times");

/** The candidate's own choice of time for one interview (Q109, ADR-0122). */
export default async function PortalTimesPage({ params }: { params: Promise<{ id: string }> }) {
  const session = await requirePortalSession();
  const t = await getTranslations("portal.times");
  const times = await getPortalTimes((await params).id);
  return (
    <>
      <PortalHeading
        page="times"
        {...(times
          ? { intro: t("intro", { job: times.job_title, minutes: times.duration_minutes }) }
          : {})}
      />
      {times ? (
        <TimePicker initial={times} company={session.organization.brand.name} />
      ) : (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      )}
      <p className="mt-8 text-sm">
        <Link href="/" className="font-medium text-primary underline">
          {t("back")}
        </Link>
      </p>
    </>
  );
}
