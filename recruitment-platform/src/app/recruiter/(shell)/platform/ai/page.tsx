import { PlatformAiBody } from "@/admin/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/platform/ai");
export default guardedPage("/platform/ai", PlatformAiBody);
