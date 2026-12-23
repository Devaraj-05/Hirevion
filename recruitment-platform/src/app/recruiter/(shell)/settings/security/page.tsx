import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { SecuritySettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/security");
export default guardedPage("/settings/security", SecuritySettingsBody);
