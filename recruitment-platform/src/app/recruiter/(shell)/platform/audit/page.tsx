import { PlatformAuditBody } from "@/admin/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/platform/audit");
export default guardedPage("/platform/audit", PlatformAuditBody);
