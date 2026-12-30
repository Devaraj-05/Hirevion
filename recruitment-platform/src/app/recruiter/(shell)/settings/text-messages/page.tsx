import { guardedPage, routeMetadata } from "@/page/guarded-page";
import { TextMessagesSettingsBody } from "@/settings/bodies";

export const generateMetadata = routeMetadata("/settings/text-messages");
export default guardedPage("/settings/text-messages", TextMessagesSettingsBody);
