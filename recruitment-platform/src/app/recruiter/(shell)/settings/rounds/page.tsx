import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { RoundsSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/rounds");
export default guardedPage("/settings/rounds", RoundsSettingsBody);
