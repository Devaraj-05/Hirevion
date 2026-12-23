import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { EmailTextsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/emails");
export default guardedPage("/settings/emails", EmailTextsBody);
