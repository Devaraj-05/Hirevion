import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { plain, QuotasDialog, validLimit } from "@/platform/organizations/quotas-dialog";
import { renderAdmin } from "@/test/render";
import { AiPanel, UsagePanel } from "./ai-panel";
import { getAiPage, getQuotas, getUsage, saveAlertPercent, saveQuotas } from "./api";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getAiPage: vi.fn(),
  saveAlertPercent: vi.fn(),
  getUsage: vi.fn(),
  getQuotas: vi.fn(),
  saveQuotas: vi.fn(),
}));

const CONFIGURATION = {
  profile: "dev",
  routes: {
    screening: {
      provider: "openrouter",
      fast: "model-fast",
      strong: "model-strong",
      vision: "model-vision",
    },
    interview: { provider: "nemotron", fast: "nemo-fast", strong: "nemo-strong" },
  },
  embedding: { provider: "nemotron", model: "nemo-embed" },
  screening_fallback: "nemotron",
  speech: { stt: "nova-3", tts: "aura-2" },
  default_monthly_budget_usd: 50,
};
const PAGE = {
  configuration: CONFIGURATION,
  budget: {
    budget_usd: 10,
    set_by_platform: true,
    spent_usd: 8.5,
    alert_percent: 80,
    alert: true,
    spent_up: false,
    estimated_usd: 2.25,
    unpriced_calls: 0,
    assumed_usd: 0,
    without_price: [],
  },
  purposes: [
    {
      purpose: "screening.assess",
      calls: 12,
      failures: 1,
      p95_latency_ms: 1400,
      input_tokens: 1000,
      output_tokens: 200,
      cost_usd: 0.42,
      models: ["model-strong"],
      prompt_versions: ["screening-v2"],
      estimated_calls: 12,
      unpriced_calls: 0,
    },
  ],
  window_days: 30,
  vectors: {
    model: "nemo-embed",
    dimensions: 1536,
    vectors: 1200,
    of_another_model: 0,
    status: "current" as const,
    reason: null,
    total: 0,
    done: 0,
    refused: 0,
    cost_usd: 0,
    estimated_usd: null,
    started_at: null,
    finished_at: null,
  },
};
const USAGE = {
  month: "2026-12-01",
  meters: [
    {
      meter: "storage.bytes",
      unit: "bytes",
      this_month: 5000,
      last_month: 1000,
      limit: 10000,
      used_percent: 50,
    },
    {
      meter: "ai.cost.usd",
      unit: "usd",
      this_month: 8.5,
      last_month: 0,
      limit: null,
      used_percent: null,
    },
  ],
};
const ORGANIZATION = {
  id: "org-1",
  name: "Acme",
  slug: "acme",
  status: "active" as const,
  user_count: 3,
  created_at: "2026-10-01T00:00:00Z",
};

beforeEach(() => {
  vi.mocked(getAiPage).mockResolvedValue(PAGE);
  vi.mocked(saveAlertPercent).mockResolvedValue({ budget_alert_percent: 60 });
  vi.mocked(getUsage).mockResolvedValue(USAGE);
  vi.mocked(getQuotas).mockResolvedValue(USAGE);
  vi.mocked(saveQuotas).mockResolvedValue({ limits: {} });
});

describe("AiPanel", () => {
  it("says which part of the spend is an estimate", async () => {
    renderAdmin(<AiPanel />);
    expect(await screen.findByText(/\$2\.25 of it is at estimated prices/)).toBeVisible();
    expect(screen.getByText("Estimated price")).toBeVisible();
  });

  it("says what a spent budget stops, and names what has no price", async () => {
    vi.mocked(getAiPage).mockResolvedValue({
      ...PAGE,
      budget: {
        ...PAGE.budget,
        spent_usd: 11,
        spent_up: true,
        unpriced_calls: 3,
        assumed_usd: 1.5,
        without_price: ["new-model"],
      },
    });
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("Used up")).toBeVisible();
    expect(screen.queryByText("Over the warning share")).toBeNull();
    expect(
      screen.getByText(/New AI work waits .* Interviews that are running go on/),
    ).toBeVisible();
    expect(screen.getByText(/3 calls have no price\. The budget counts \$1\.50/)).toBeVisible();
    expect(screen.getByText(/Without a price: new-model/)).toBeVisible();
  });

  it("shows the budget, the routes by name and use by purpose, and saves the warning", async () => {
    const user = userEvent.setup();
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("Over the warning share")).toBeVisible();
    expect(screen.getByText("Set for your organisation by the platform.")).toBeVisible();
    expect(screen.getByRole("img", { name: "85% of this month's AI budget spent" })).toBeVisible();
    expect(screen.getByText("model-vision")).toBeVisible();
    expect(screen.getAllByText("Vision and page reading")).toHaveLength(1);
    expect(
      screen.getByText("Embeddings (every stored vector): nemotron, nemo-embed"),
    ).toBeVisible();
    expect(screen.getByRole("rowheader", { name: "screening.assess" })).toBeVisible();
    expect(screen.getByText("model-strong, screening-v2")).toBeVisible();
    const percent = screen.getByLabelText("Warn administrators at (%)");
    await user.clear(percent);
    await user.type(percent, "0");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(percent);
    await user.type(percent, "60");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(saveAlertPercent).toHaveBeenCalledWith(60);
  });
});

describe("The vectors", () => {
  const vectors = {
    ...PAGE.vectors,
    model: "newer-embed",
    of_another_model: 900,
    status: "rebuilding" as "rebuilding" | "waiting" | "current",
    reason: null as "budget-exceeded" | null,
    total: 1200,
    done: 300,
    cost_usd: 0.004,
    estimated_usd: 0.02 as number | null,
    started_at: "2026-12-23T09:00:00Z",
  };

  it("says which model they are of", async () => {
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("1,200 vectors, all made with nemo-embed.")).toBeVisible();
    expect(screen.queryByText("Being rebuilt")).toBeNull();
  });

  it("shows how far a rebuild is and what it costs", async () => {
    vi.mocked(getAiPage).mockResolvedValue({ ...PAGE, vectors });
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("Being rebuilt")).toBeVisible();
    expect(screen.getByText("300 of 1,200 made again")).toBeVisible();
    expect(screen.getByText("Cost so far: less than $0.01, of about $0.02")).toBeVisible();
    expect(screen.getByRole("img", { name: "25% made again" })).toBeVisible();
  });

  it("says why it waits", async () => {
    vi.mocked(getAiPage).mockResolvedValue({
      ...PAGE,
      vectors: { ...vectors, status: "waiting", reason: "budget-exceeded" },
    });
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("Paused")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("This month's AI budget is spent.");
  });

  it("says when it was done, and what the AI refused", async () => {
    vi.mocked(getAiPage).mockResolvedValue({
      ...PAGE,
      vectors: {
        ...vectors,
        status: "current",
        of_another_model: 1,
        vectors: 1200,
        done: 1199,
        refused: 1,
        finished_at: "2026-12-23T09:30:00Z",
      },
    });
    renderAdmin(<AiPanel />);
    expect(await screen.findByText("1,199 vectors, all made with newer-embed.")).toBeVisible();
    expect(
      screen.getByText(/^1,199 were last made again on .*, for less than \$0\.01\.$/),
    ).toBeVisible();
    expect(screen.getByText(/1 couldn't be made again/)).toBeVisible();
  });
});

describe("UsagePanel", () => {
  it("shows each meter against its limit, and one without a limit", async () => {
    renderAdmin(<UsagePanel />);
    expect(await screen.findByText("Storage (bytes)")).toBeVisible();
    expect(screen.getByText("5,000 of 10,000")).toBeVisible();
    expect(screen.getByText("8.5 · no limit")).toBeVisible();
    expect(screen.getByRole("img", { name: "50% of the limit used" })).toBeVisible();
  });
});

describe("QuotasDialog", () => {
  it("fills the current limits and sends every meter, empty as no limit", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    renderAdmin(<QuotasDialog organization={ORGANIZATION} onClose={onClose} />);
    const storage = await screen.findByLabelText("Storage (bytes)");
    expect(storage).toHaveValue("10000");
    const spend = screen.getByLabelText("AI spend (USD)");
    await user.type(spend, "abc");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.clear(spend);
    await user.type(spend, "25");
    await user.clear(storage);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(saveQuotas).toHaveBeenCalledWith("org-1", {
      "ai.cost.usd": "25",
      "ai.llm.input_tokens": null,
      "ai.llm.output_tokens": null,
      "storage.bytes": null,
    });
  });

  it("accepts empty or a number of zero or more", () => {
    expect(validLimit("")).toBe(true);
    expect(validLimit("0")).toBe(true);
    expect(validLimit("12.5")).toBe(true);
    expect(validLimit("-1")).toBe(false);
    expect(validLimit("1e3")).toBe(false);
    expect(plain(1e-7)).toBe("0.0000001");
    expect(validLimit(plain(1e-7))).toBe(true);
    expect(plain(1000000)).toBe("1000000");
  });
});
