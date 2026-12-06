import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { RecruitersActions, RecruitersBody } from "@/recruiters/bodies";

export const generateMetadata = routeMetadata("/recruiters");
export default guardedPage("/recruiters", RecruitersBody, RecruitersActions);
