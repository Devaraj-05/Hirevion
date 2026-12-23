import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** The addresses of the organisation's own systems that hear about what happens here (ADR-0127). */

export type WebhookView = components["schemas"]["WebhookView"];
export type WebhookList = components["schemas"]["WebhookList"];
export type WebhookSecret = components["schemas"]["WebhookSecret"];
export type WebhookDelivery = components["schemas"]["WebhookDeliveryView"];
export type DeliveryStatus = WebhookDelivery["status"];

export const webhookKeys = {
  all: ["organization", "webhooks"] as const,
  deliveries: (id: string) => ["organization", "webhook-deliveries", id] as const,
  log: (id: string, status: DeliveryStatus | null) =>
    [...webhookKeys.deliveries(id), status] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listWebhooks(): Promise<WebhookList> {
  return required((await apiClient().GET("/api/v1/organization/webhooks")).data);
}

export async function createWebhook(body: {
  name: string;
  url: string;
  events: string[];
}): Promise<WebhookSecret> {
  return required((await apiClient().POST("/api/v1/organization/webhooks", { body })).data);
}

export async function updateWebhook(
  id: string,
  body: components["schemas"]["WebhookChanges"],
): Promise<WebhookView> {
  return required(
    (
      await apiClient().PATCH("/api/v1/organization/webhooks/{webhook_id}", {
        params: { path: { webhook_id: id } },
        body,
      })
    ).data,
  );
}

export async function removeWebhook(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/organization/webhooks/{webhook_id}", {
    params: { path: { webhook_id: id } },
  });
}

export async function changeWebhookSecret(
  id: string,
  overlapHours: number,
): Promise<WebhookSecret> {
  return required(
    (
      await apiClient().POST("/api/v1/organization/webhooks/{webhook_id}/secret", {
        params: { path: { webhook_id: id } },
        body: { overlap_hours: overlapHours },
      })
    ).data,
  );
}

export async function testWebhook(id: string): Promise<WebhookDelivery> {
  return required(
    (
      await apiClient().POST("/api/v1/organization/webhooks/{webhook_id}/test", {
        params: { path: { webhook_id: id } },
      })
    ).data,
  );
}

export async function listDeliveries(
  id: string,
  status: DeliveryStatus | null,
  cursor: string | null,
): Promise<components["schemas"]["Page_WebhookDeliveryView_"]> {
  return required(
    (
      await apiClient().GET("/api/v1/organization/webhooks/{webhook_id}/deliveries", {
        params: {
          path: { webhook_id: id },
          query: { ...(status ? { status } : {}), ...(cursor ? { cursor } : {}) },
        },
      })
    ).data,
  );
}

export async function sendAgain(id: string, deliveryId: string): Promise<WebhookDelivery> {
  return required(
    (
      await apiClient().POST(
        "/api/v1/organization/webhooks/{webhook_id}/deliveries/{delivery_id}/again",
        { params: { path: { webhook_id: id, delivery_id: deliveryId } } },
      )
    ).data,
  );
}
