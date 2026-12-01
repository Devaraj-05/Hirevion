import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { getHealth, getSecurity } from "./api";
import { HealthPanel, SecurityPanel } from "./health-panel";

vi.mock("./api", () => ({ getHealth: vi.fn(), getSecurity: vi.fn() }));

beforeEach(() => {
  vi.mocked(getHealth).mockResolvedValue({
    checked_at: "2026-12-01T10:00:00Z",
    state: "degraded",
    checks: [
      { name: "database", state: "ok", detail: "answering", latency_ms: 3 },
      { name: "dead_letters", state: "degraded", detail: "2 events gave up after their retries" },
    ],
    streams: [{ name: "hv:events:mail", length: 4 }],
    dead_letters: [{ name: "hv:dead:mail", length: 2 }],
    organizations: { active: 3, suspended: 1 },
  });
  vi.mocked(getSecurity).mockResolvedValue([
    { key: "staff_sessions", settings: [{ key: "idle_minutes", value: "30" }] },
  ]);
});

describe("HealthPanel", () => {
  it("says each state in words and lists streams and dead letters", async () => {
    renderAdmin(<HealthPanel />);
    expect(await screen.findByText("Dead letters", { selector: "span" })).toBeVisible();
    expect(screen.getAllByText("Degraded").length).toBeGreaterThan(0);
    expect(screen.getByText("hv:dead:mail")).toBeVisible();
    expect(screen.getByText("3 active organisations, 1 suspended.")).toBeVisible();
  });
});

describe("SecurityPanel", () => {
  it("shows each setting with a readable label", async () => {
    renderAdmin(<SecurityPanel />);
    expect(await screen.findByText("Signed out after idle (minutes)")).toBeVisible();
    expect(screen.getByText("Staff sessions")).toBeVisible();
    expect(screen.getByText("30")).toBeVisible();
  });
});
