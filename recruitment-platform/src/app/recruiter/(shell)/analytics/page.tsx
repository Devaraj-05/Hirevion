import { AnalyticsBody } from "@/analytics/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/analytics");
export default guardedPage("/analytics", AnalyticsBody);
