import { CandidateRequestsBody } from "@/candidates/bodies";
import { guardedPage, routeMetadata } from "@/page/guarded-page";

export const generateMetadata = routeMetadata("/requests");
export default guardedPage("/requests", CandidateRequestsBody);
