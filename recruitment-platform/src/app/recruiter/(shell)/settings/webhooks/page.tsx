import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { WebhooksSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/webhooks");
export default guardedPage("/settings/webhooks", WebhooksSettingsBody);
