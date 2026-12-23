import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { RankingSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/ranking");
export default guardedPage("/settings/ranking", RankingSettingsBody);
