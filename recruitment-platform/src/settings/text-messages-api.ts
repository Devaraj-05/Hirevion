import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Text and WhatsApp messages to candidates (ADR-0153): the organisation's settings. */

type Schemas = components["schemas"];
export type TextSettings = Schemas["TextSettingsView"];
export type TextSettingsChanges = Schemas["TextSettingsChanges"];
export type TextToRegister = Schemas["TextToRegister"];
export type TextKey = TextSettings["keys_present"][number];

export const textSettingsKey = ["settings", "text-messages"] as const;

export async function getTextSettings(): Promise<TextSettings> {
  const { data } = await apiClient().GET("/api/v1/organization/text-messages");
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function saveTextSettings(body: TextSettingsChanges): Promise<TextSettings> {
  const { data } = await apiClient().PUT("/api/v1/organization/text-messages", { body });
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}
