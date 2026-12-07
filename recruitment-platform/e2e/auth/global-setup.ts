import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

/**
 * The sign-in suite signs in, steps up and asks for resets many times from one address, so a
 * second run within the hour would meet the first one's rate limits. Start from none. The seed
 * runs first: it gives the seeded admins the two-step secrets the suite derives (ADR-0086).
 */
export default function globalSetup(): void {
  for (const command of ["seed-identity", "reset-limits"]) {
    execFileSync(process.env.HV_UV ?? "uv", ["run", "hv", command], {
      cwd: fileURLToPath(new URL("../../../", import.meta.url)),
      stdio: "inherit",
    });
  }
}
