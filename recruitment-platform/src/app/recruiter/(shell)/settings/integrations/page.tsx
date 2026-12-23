import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { IntegrationsSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/integrations");
export default guardedPage("/settings/integrations", IntegrationsSettingsBody);
