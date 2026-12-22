import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { ScoringSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/scoring");
export default guardedPage("/settings/scoring", ScoringSettingsBody);
