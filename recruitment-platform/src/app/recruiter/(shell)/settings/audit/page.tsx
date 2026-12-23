import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { AuditSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/audit");
export default guardedPage("/settings/audit", AuditSettingsBody);
