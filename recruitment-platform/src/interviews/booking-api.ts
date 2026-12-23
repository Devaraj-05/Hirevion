import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Times candidates choose from (Q109, ADR-0122). */

type Schemas = components["schemas"];
export type BookingOffer = Schemas["BookingOffer"];
export type BookingPage = Schemas["BookingPageResponse"];
export type OfferedTime = Schemas["OfferedTimeItem"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export const bookingKeys = {
  pages: (jobId: string) => ["interviews", "booking", jobId] as const,
  preview: (offer: BookingOffer) => ["interviews", "booking-preview", offer] as const,
};

/** What an offer comes to: when each of its times starts. */
export async function previewTimes(offer: BookingOffer): Promise<string[]> {
  return required((await apiClient().POST("/api/v1/booking-pages/preview", { body: offer })).data)
    .times;
}

export async function listBookingPages(jobId: string): Promise<BookingPage[]> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/booking-pages", {
        params: { path: { job_id: jobId } },
        // It is read again by itself, which doesn't count as somebody using the app.
        headers: { "X-Hirevion-Background": "1" },
      })
    ).data,
  );
}

export async function addTimes(pageId: string, times: string[]): Promise<BookingPage> {
  return required(
    (
      await apiClient().POST("/api/v1/booking-pages/{page_id}/times", {
        params: { path: { page_id: pageId } },
        body: { times, leave_out: [] },
      })
    ).data,
  );
}

export async function removeTime(pageId: string, timeId: string): Promise<BookingPage> {
  return required(
    (
      await apiClient().DELETE("/api/v1/booking-pages/{page_id}/times/{time_id}", {
        params: { path: { page_id: pageId, time_id: timeId } },
      })
    ).data,
  );
}

export async function setPageOpen(pageId: string, isOpen: boolean): Promise<BookingPage> {
  return required(
    (
      await apiClient().PATCH("/api/v1/booking-pages/{page_id}", {
        params: { path: { page_id: pageId } },
        body: { is_open: isOpen },
      })
    ).data,
  );
}
