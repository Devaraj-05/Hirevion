import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { ProctoringSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/proctoring");
export default guardedPage("/settings/proctoring", ProctoringSettingsBody);
