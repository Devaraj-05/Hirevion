import { SectionIndexBody } from "@/page/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/settings");
export default guardedPage("/settings", SectionIndexBody);
