import { Badge, EmptyState } from "@hirevion/ui";
import { Briefcase } from "lucide-react";
import { getFormatter, getTranslations } from "next-intl/server";
import { PortalHeading, portalMetadata } from "@/portal/portal-page";
import { getPortalApplications, requirePortalSession } from "@/portal/server";

export const generateMetadata = portalMetadata("applications");

/** The jobs a candidate applied for (ADR-0151). It says how far each application is, never a
 * score or what the team thinks of it. */
export default async function PortalApplicationsPage() {
  await requirePortalSession();
  const t = await getTranslations("portal.applications");
  const format = await getFormatter();
  const applications = await getPortalApplications();
  const day = (moment: string) => format.dateTime(new Date(moment), { dateStyle: "long" });
  return (
    <>
      <PortalHeading page="applications" intro={t("intro")} />
      {applications === null ? (
        <p role="alert" className="text-sm">
          {t("loadFailed")}
        </p>
      ) : applications.length === 0 ? (
        <EmptyState icon={<Briefcase />} title={t("none")} />
      ) : (
        <ul className="surface-card divide-y divide-border">
          {applications.map((application) => (
            <li
              key={application.id}
              className="flex flex-wrap items-start justify-between gap-3 px-5 py-4"
            >
              <div className="grid gap-1">
                <h2 className="font-semibold">{application.job_title}</h2>
                <p className="text-muted-foreground text-sm">
                  {t("applied", { date: day(application.applied_at) })}
                  {` · ${t("changed", { date: day(application.updated_at) })}`}
                  {application.job_open ? null : ` · ${t("closed")}`}
                </p>
              </div>
              <Badge tone={application.state === "received" ? "neutral" : "info"}>
                {t(`states.${application.state}`)}
              </Badge>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
