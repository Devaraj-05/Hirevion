import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type Branding = components["schemas"]["Branding"];

export const brandingKeys = { all: ["organization", "branding"] as const };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getBranding(): Promise<Branding> {
  return required((await apiClient().GET("/api/v1/organization/branding")).data);
}

export async function saveBranding(body: {
  display_name: string | null;
  accent_color: string | null;
}): Promise<Branding> {
  return required((await apiClient().PUT("/api/v1/organization/branding", { body })).data);
}

export async function uploadLogo(file: File): Promise<Branding> {
  const form = new FormData();
  form.append("file", file);
  return required(
    (
      await apiClient().PUT("/api/v1/organization/branding/logo", {
        body: { file: "" },
        bodySerializer: () => form,
      })
    ).data,
  );
}

export async function removeLogo(): Promise<Branding> {
  return required((await apiClient().DELETE("/api/v1/organization/branding/logo")).data);
}

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

/** White text's WCAG contrast on `color` (`#rrggbb`), as the API checks it; null if malformed. */
export function contrastWithWhite(color: string): number | null {
  if (!/^#[0-9a-fA-F]{6}$/.test(color)) return null;
  const [r, g, b] = [1, 3, 5].map((i) => Number.parseInt(color.slice(i, i + 2), 16)) as [
    number,
    number,
    number,
  ];
  const luminance = 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  return 1.05 / (luminance + 0.05);
}
