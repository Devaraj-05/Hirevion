import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The notification centre (ADR-0152): what the signed-in person should know. */

type Schemas = components["schemas"];
export type Notification = Schemas["NotificationView"];
export type NotificationPage = Schemas["Page_NotificationView_"];
export type NotificationKind = Notification["kind"];
export type NotificationSettings = Schemas["NotificationSettingsView"];
export type NotificationSettingsBody = Schemas["NotificationSettingsBody"];
export type EmailChoice = Schemas["NotificationChoice"]["email"];

/** Reads nobody asked for don't count as somebody using the app, so an unattended browser is
 * still signed out. */
const BY_ITSELF = { "X-Hirevion-Background": "1" };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function countUnread(): Promise<number> {
  const answer = await apiClient().GET("/api/v1/notifications/unread-count", {
    headers: BY_ITSELF,
  });
  return required(answer.data).count;
}

export interface NotificationFilter {
  unread: boolean;
  kind: NotificationKind | null;
}

export async function listNotifications(
  { unread, kind }: NotificationFilter,
  cursor: string | null,
  limit: number,
): Promise<NotificationPage> {
  const answer = await apiClient().GET("/api/v1/notifications", {
    params: {
      query: { unread, limit, ...(kind ? { kind } : {}), ...(cursor ? { cursor } : {}) },
    },
    headers: BY_ITSELF,
  });
  return required(answer.data);
}

export async function markNotification(id: string, read: boolean): Promise<Notification> {
  const answer = await apiClient().PATCH("/api/v1/notifications/{notification_id}", {
    params: { path: { notification_id: id } },
    body: { read },
  });
  return required(answer.data);
}

/** Everything that was there at `until`: what came after it hasn't been seen. */
export async function markAllRead(until: string, kind: NotificationKind | null): Promise<number> {
  const answer = await apiClient().POST("/api/v1/notifications/read-all", {
    body: { until, kind },
  });
  return required(answer.data).count;
}

export async function deleteNotification(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/notifications/{notification_id}", {
    params: { path: { notification_id: id } },
  });
}

export async function getNotificationSettings(): Promise<NotificationSettings> {
  return required((await apiClient().GET("/api/v1/notifications/settings")).data);
}

export async function saveNotificationSettings(
  body: NotificationSettingsBody,
): Promise<NotificationSettings> {
  return required((await apiClient().PUT("/api/v1/notifications/settings", { body })).data);
}

export const notificationKeys = {
  all: ["notifications"] as const,
  unread: ["notifications", "unread"] as const,
  latest: ["notifications", "latest"] as const,
  list: (filter: NotificationFilter) => ["notifications", "list", filter] as const,
  settings: ["notification-settings"] as const,
};
