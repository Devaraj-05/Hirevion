import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./email-domain-api";
import { EmailDomainSettings } from "./email-domain-settings";

vi.mock("./email-domain-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./email-domain-api")>()),
  checkEmailDomain: vi.fn(),
}));

const report = (over: Partial<api.DomainCheck> = {}): api.DomainCheck => ({
  domain: "acme.in",
  return_path: "acme.in",
  provider: "Google Workspace",
  development: false,
  protected: false,
  checked_at: "2026-12-23T05:00:00Z",
  findings: [
    {
      part: "spf",
      status: "good",
      code: "spf_good",
      says: "acme.in allows Google Workspace to send for it.",
      found: ["v=spf1 include:_spf.google.com ~all"],
      add: [],
    },
    {
      part: "dmarc",
      status: "problem",
      code: "dmarc_missing",
      says: "acme.in has no DMARC record.",
      found: [],
      add: [
        {
          name: "_dmarc.acme.in",
          type: "TXT",
          value: "v=DMARC1; p=none; rua=mailto:dmarc@acme.in",
        },
      ],
    },
  ],
  ...over,
});

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.checkEmailDomain).mockResolvedValue(report());
});

describe("Settings > Email domain (ADR-0154)", () => {
  it("says what is missing, with the record to add, and looks again", async () => {
    const user = userEvent.setup();
    renderAdmin(<EmailDomainSettings />);
    expect(await screen.findByRole("status")).toHaveTextContent("acme.in isn't protected yet");
    const [spf, dmarc] = screen.getAllByRole("listitem");
    expect(spf).toHaveTextContent("Good");
    expect(spf).toHaveTextContent("v=spf1 include:_spf.google.com ~all");
    expect(dmarc).toHaveTextContent("Problem");
    await user.click(
      within(dmarc as HTMLElement).getByRole("button", {
        name: "Copy the value for _dmarc.acme.in",
      }),
    );
    expect(await navigator.clipboard.readText()).toBe("v=DMARC1; p=none; rua=mailto:dmarc@acme.in");
    vi.mocked(api.checkEmailDomain).mockResolvedValue(report({ protected: true }));
    await user.click(screen.getByRole("button", { name: "Check again" }));
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("acme.in is protected"),
    );
    expect(api.checkEmailDomain).toHaveBeenLastCalledWith(true);
  });

  it("has nothing to check for a development address", async () => {
    vi.mocked(api.checkEmailDomain).mockResolvedValue(
      report({ development: true, protected: null, domain: "hirevion.localhost", findings: [] }),
    );
    renderAdmin(<EmailDomainSettings />);
    expect(await screen.findByText(/a development address/)).toBeInTheDocument();
  });
});
