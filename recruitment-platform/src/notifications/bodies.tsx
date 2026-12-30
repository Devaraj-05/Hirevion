import { AdminDevNotice } from "@/admin/dev-notice";
import type { PageBodyProps } from "@/page/bodies";
import { NotificationsPage } from "./notifications-page";
import { NotificationSettingsPage } from "./settings-page";

/** What the reader was told (ADR-0152). A development session has no account behind it, so there
 * is nobody to tell. */
export async function NotificationsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <NotificationsPage />;
}

/** How they are told. */
export async function NotificationSettingsBody({ session }: PageBodyProps) {
  return session.source === "dev" ? <AdminDevNotice /> : <NotificationSettingsPage />;
}
