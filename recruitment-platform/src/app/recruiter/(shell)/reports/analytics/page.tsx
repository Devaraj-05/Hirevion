import { AnalyticsBody } from "@/page/feature-bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/reports/analytics");
export default guardedPage("/reports/analytics", AnalyticsBody);
