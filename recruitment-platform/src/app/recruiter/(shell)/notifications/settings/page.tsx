import { NotificationSettingsBody } from "@/notifications/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/notifications/settings");
export default guardedPage("/notifications/settings", NotificationSettingsBody);
