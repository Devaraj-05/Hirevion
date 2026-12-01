import { PlatformSecurityBody } from "@/admin/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/platform/security");
export default guardedPage("/platform/security", PlatformSecurityBody);
