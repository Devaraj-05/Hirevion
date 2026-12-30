import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { EmailDomainSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/email-domain");
export default guardedPage("/settings/email-domain", EmailDomainSettingsBody);
