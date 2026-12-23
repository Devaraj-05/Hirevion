import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { ApiKeysSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/api-keys");
export default guardedPage("/settings/api-keys", ApiKeysSettingsBody);
