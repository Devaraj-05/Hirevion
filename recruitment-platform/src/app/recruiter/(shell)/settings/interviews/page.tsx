import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { InterviewSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/interviews");
export default guardedPage("/settings/interviews", InterviewSettingsBody);
