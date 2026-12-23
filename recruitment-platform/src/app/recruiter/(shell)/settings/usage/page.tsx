import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { UsageSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/usage");
export default guardedPage("/settings/usage", UsageSettingsBody);
