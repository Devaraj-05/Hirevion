import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { ProtectedDetailsSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/protected-details");
export default guardedPage("/settings/protected-details", ProtectedDetailsSettingsBody);
