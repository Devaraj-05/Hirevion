import { EvaluationBody } from "@/evaluation/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/evaluation");
export default guardedPage("/evaluation", EvaluationBody);
