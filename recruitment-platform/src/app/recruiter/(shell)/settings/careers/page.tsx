import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { CareersSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/careers");
export default guardedPage("/settings/careers", CareersSettingsBody);
