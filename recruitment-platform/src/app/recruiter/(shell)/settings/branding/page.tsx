import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { BrandingSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/branding");
export default guardedPage("/settings/branding", BrandingSettingsBody);
