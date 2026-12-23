import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { RetentionSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/retention");
export default guardedPage("/settings/retention", RetentionSettingsBody);
