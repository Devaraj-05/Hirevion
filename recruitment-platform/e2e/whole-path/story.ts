import { expect, type Page } from "@playwright/test";
import { made } from "./run";

/** Who and what this walk is about; `hv whole-path` made them up for this run. */

export const [best, , worst] = made.people;
export const firstName = best.name.split(" ")[0];
export const RECRUITER = { name: "Asha Nair", email: `asha.nair.${made.mark}@example.test` };
/** The colleague who scores by themselves: one of the seeded people. */
export const SECOND = { name: "Hema Manager", email: "hiring-manager@acme.example.test" };
export const JOB = made.job.title;
export const zone = { timezoneId: "Asia/Kolkata" };

export const heading = (page: Page) => page.getByRole("heading", { level: 1 });

/** Waits until the page has what it asked for: no grey placeholder is left. */
export async function loaded(page: Page): Promise<void> {
  await expect(page.locator(".animate-pulse, .animate-shimmer")).toHaveCount(0);
}
