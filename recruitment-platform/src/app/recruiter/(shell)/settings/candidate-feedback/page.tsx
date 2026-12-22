import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { CandidateFeedbackSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/candidate-feedback");
export default guardedPage("/settings/candidate-feedback", CandidateFeedbackSettingsBody);
