import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { BriefingSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/briefing");
export default guardedPage("/settings/briefing", BriefingSettingsBody);
