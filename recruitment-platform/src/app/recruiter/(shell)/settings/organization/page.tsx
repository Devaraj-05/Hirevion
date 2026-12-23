import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { OrganizationSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/organization");
export default guardedPage("/settings/organization", OrganizationSettingsBody);
