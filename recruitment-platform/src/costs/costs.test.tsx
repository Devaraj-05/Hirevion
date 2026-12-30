import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { getCosts, getInterviewCost, saveCurrency } from "./api";
import { CostAverages } from "./cost-averages";
import { CostCurrencySettings } from "./currency-settings";
import { InterviewCost } from "./interview-cost";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getInterviewCost: vi.fn(),
  getCosts: vi.fn(),
  saveCurrency: vi.fn(),
}));

const DOLLARS = { code: "USD", usd_rate: 1, rate_date: null };
const RUPEES = { code: "INR", usd_rate: 90, rate_date: "2026-12-01" };
const COST = {
  interview_id: "i-1",
  currency: RUPEES,
  usd: 0.61,
  amount: 54.9,
  estimated_amount: 31.5,
  unpriced_calls: 0,
  price_version: "2026-12-23",
  parts: [
    {
      part: "voice" as const,
      quantity: 4200,
      unit: "characters" as const,
      usd: 0.168,
      amount: 15.12,
      basis: "priced" as const,
      calls: 22,
      unpriced_calls: 0,
      models: ["eleven_flash_v2_5"],
    },
    {
      part: "call" as const,
      quantity: 30,
      unit: "minutes" as const,
      usd: 0.35,
      amount: 31.5,
      basis: "estimated" as const,
      calls: 0,
      unpriced_calls: 0,
      models: [],
    },
  ],
};
const COSTS = {
  currency: DOLLARS,
  months: 12,
  interviews: 3,
  average: 0.61,
  rows: [
    {
      month: "2026-12",
      job_id: "j-1",
      number: 4,
      title: "Backend Engineer",
      interviews: 3,
      average: 0.61,
      total: 1.83,
      estimated: 1.05,
      unpriced_calls: 0,
    },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("an interview's cost", () => {
  it("shows each part's measured use, its price's basis and the exchange rate's date", async () => {
    vi.mocked(getInterviewCost).mockResolvedValue(COST);
    renderAdmin(<InterviewCost interviewId="i-1" />);
    const call = (await screen.findByRole("rowheader", { name: "Call" })).closest("tr");
    expect(call).not.toBeNull();
    expect(within(call as HTMLElement).getByText("30 minutes")).toBeInTheDocument();
    expect(within(call as HTMLElement).getByText("Estimate")).toBeInTheDocument();
    expect(screen.getByText("4,200 characters")).toBeInTheDocument();
    expect(screen.getByText("₹54.90")).toBeInTheDocument();
    expect(screen.getByText("of which ₹31.50 at estimated prices")).toBeInTheDocument();
    expect(screen.getByText(/1 US dollar = 90 INR, on 1 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Price list 2026-12-23/)).toBeInTheDocument();
  });

  it("says when calls have no price, and when nothing was used", async () => {
    vi.mocked(getInterviewCost).mockResolvedValue({ ...COST, unpriced_calls: 2 });
    const { unmount } = renderAdmin(<InterviewCost interviewId="i-1" />);
    expect(await screen.findByText(/2 AI calls have no price/)).toBeInTheDocument();
    unmount();
    vi.mocked(getInterviewCost).mockResolvedValue({ ...COST, amount: 0, parts: [] });
    renderAdmin(<InterviewCost interviewId="i-2" />);
    expect(await screen.findByText(/Nothing that costs money/)).toBeInTheDocument();
  });
});

describe("the averages", () => {
  it("lists each job and month and offers every interview as a file", async () => {
    vi.mocked(getCosts).mockResolvedValue(COSTS);
    renderAdmin(<CostAverages />);
    const row = (await screen.findByRole("rowheader", { name: "Backend Engineer" })).closest("tr");
    expect(within(row as HTMLElement).getByText("Dec 2026")).toBeInTheDocument();
    expect(within(row as HTMLElement).getByText("$1.83")).toBeInTheDocument();
    expect(screen.getByText(/\$0\.61 on average, over 3 interviews in 12 months/)).toBeVisible();
    expect(screen.getByRole("link", { name: /Download every interview/ })).toHaveAttribute(
      "href",
      "/api/v1/organization/costs/export",
    );
  });
});

describe("the currency", () => {
  it("is saved with its rate and the rate's date", async () => {
    const user = userEvent.setup();
    vi.mocked(getCosts).mockResolvedValue(COSTS);
    vi.mocked(saveCurrency).mockResolvedValue(RUPEES);
    renderAdmin(<CostCurrencySettings />);
    const code = await screen.findByLabelText("Currency");
    const rate = screen.getByLabelText("1 US dollar is");
    expect(rate).toBeDisabled(); // a dollar is a dollar
    await user.clear(code);
    await user.type(code, "inr");
    await user.clear(rate);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await user.type(rate, "90.5");
    const date = screen.getByLabelText("On");
    await user.clear(date);
    await user.type(date, "2026-12-01");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(vi.mocked(saveCurrency).mock.calls[0]?.[0]).toEqual({
        code: "INR",
        usd_rate: "90.5",
        rate_date: "2026-12-01",
      }),
    );
  });
});
