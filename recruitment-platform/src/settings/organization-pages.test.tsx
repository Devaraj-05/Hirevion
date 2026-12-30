import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Link from "next/link";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as adminApi from "@/admin/api";
import * as securityApi from "@/admin/security/api";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import { OrganizationSettings } from "./organization-settings";
import { SecuritySettings } from "./security-settings";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/admin/api", async (original) => ({
  ...(await original<typeof adminApi>()),
  getOrganization: vi.fn(),
  updateOrganization: vi.fn(),
  getCandidateAccess: vi.fn(),
  saveCandidateAccess: vi.fn(),
  listRoles: vi.fn(),
}));
vi.mock("@/admin/security/api", async (original) => ({
  ...(await original<typeof securityApi>()),
  getSecurity: vi.fn(),
  saveSecurity: vi.fn(),
  getSso: vi.fn(),
  saveSsoConnection: vi.fn(),
  removeSsoConnection: vi.fn(),
  addSsoDomain: vi.fn(),
  verifySsoDomain: vi.fn(),
  removeSsoDomain: vi.fn(),
  issueScimToken: vi.fn(),
  revokeScimToken: vi.fn(),
}));

const PROFILE: adminApi.OrganizationProfile = {
  id: "o1",
  name: "Acme",
  slug: "acme",
  status: "active",
  website: null,
  country: "IN",
  timezone: "Asia/Kolkata",
  default_locale: "en-IN",
  support_email: null,
};
const ROLE: adminApi.Role = {
  id: "role-1",
  key: "recruiter",
  name: "Recruiter",
  description: null,
  system: true,
  permissions: [],
  member_count: 3,
};
const SSO: securityApi.SsoSettings = {
  connection: null,
  domains: [],
  callback_url: "https://app.example.test/api/v1/auth/sso/callback",
  saml: {
    entity_id: "https://app.example.test/saml",
    acs_urls: ["https://app.example.test/acs"],
    metadata_url: "https://app.example.test/metadata",
  },
  scim: { base_url: "https://app.example.test/scim/v2", token: null },
};
const CONNECTION: securityApi.SsoConnection = {
  id: "s1",
  protocol: "oidc",
  provider: "oidc",
  name: "Acme sign-in",
  issuer: "https://login.example.test",
  tenant_id: null,
  client_id: "hirevion",
  enabled: true,
  jit_enabled: true,
  default_role_id: null,
  role_claim: "groups",
  role_mapping: { hiring: "role-1" },
  updated_at: "2026-12-01T10:00:00Z",
  sso_url: null,
  certificates: [],
  email_attribute: null,
};
const problem = (status: number, code: string, title: string) =>
  new ApiProblem({ type: `urn:hirevion:problem:${code}`, title, status, code });

beforeEach(() => {
  vi.clearAllMocks();
  resetNavigation("/settings/organization");
  vi.mocked(adminApi.getOrganization).mockResolvedValue(PROFILE);
  vi.mocked(adminApi.updateOrganization).mockImplementation(async (changes) => ({
    ...PROFILE,
    ...(changes as Partial<adminApi.OrganizationProfile>),
  }));
  vi.mocked(adminApi.getCandidateAccess).mockResolvedValue({
    new_device_otp: false,
    browser_interviews: false,
  });
  vi.mocked(adminApi.listRoles).mockResolvedValue([ROLE]);
  vi.mocked(securityApi.getSecurity).mockResolvedValue({ mfa: "admins", sso_only: false });
  vi.mocked(securityApi.saveSecurity).mockImplementation(async (body) => body);
  vi.mocked(securityApi.getSso).mockResolvedValue(SSO);
});

describe("Organisation settings", () => {
  it("saves only what was changed", async () => {
    renderAdmin(<OrganizationSettings />);
    const support = await screen.findByLabelText("Support email");
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    await userEvent.type(support, "help@acme.example");
    expect(screen.getByText("You have changes that aren't saved.")).toBeVisible();
    await userEvent.click(save);
    expect(adminApi.updateOrganization).toHaveBeenCalledWith({
      support_email: "help@acme.example",
    });
    await waitFor(() => expect(save).toBeDisabled());
  });

  it("asks before a link takes unsaved changes away", async () => {
    renderAdmin(
      <>
        <Link href="/jobs">Jobs</Link>
        <OrganizationSettings />
      </>,
    );
    const name = await screen.findByLabelText("Organisation name");
    await userEvent.type(name, " Ltd");
    await userEvent.click(screen.getByRole("link", { name: "Jobs" }));
    const dialog = screen.getByRole("dialog", { name: "Leave without saving?" });
    expect(router.push).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByText("Stay on this page"));
    expect(name).toHaveValue("Acme Ltd");
    await userEvent.click(screen.getByRole("link", { name: "Jobs" }));
    await userEvent.click(screen.getByRole("button", { name: "Leave without saving" }));
    expect(router.push).toHaveBeenCalledWith("/jobs");
  });
});

describe("How candidates take their interviews", () => {
  it("lets recruiters offer a browser, and says what that costs (ADR-0164)", async () => {
    vi.mocked(adminApi.saveCandidateAccess).mockResolvedValue({
      new_device_otp: false,
      browser_interviews: true,
    });
    renderAdmin(<OrganizationSettings />);
    const browser = await screen.findByLabelText("Recruiters may allow a browser");
    expect(browser).not.toBeChecked();
    expect(browser).toHaveAccessibleDescription(/every report says what wasn't checked/);
    await userEvent.click(browser);
    // Only what was changed: the new-device code stays as it is.
    expect(adminApi.saveCandidateAccess).toHaveBeenCalledWith({ browser_interviews: true });
  });
});

describe("Sign-in and security", () => {
  it("changes who needs a second step", async () => {
    renderAdmin(<SecuritySettings />);
    await userEvent.selectOptions(
      await screen.findByLabelText("Who must use a second step"),
      "everyone",
    );
    // Without single sign-on, nobody could sign in if it were the only way.
    expect(screen.getByRole("switch", { name: "Only allow single sign-on" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(securityApi.saveSecurity).toHaveBeenCalledWith({ mfa: "everyone", sso_only: false });
  });

  it("connects a provider only with everything it needs", async () => {
    vi.mocked(securityApi.saveSsoConnection).mockResolvedValue(CONNECTION);
    renderAdmin(<SecuritySettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Connect single sign-on" }));
    const sheet = screen.getByRole("dialog", { name: "Connect single sign-on" });
    const save = within(sheet).getByRole("button", { name: "Save connection" });
    await userEvent.click(save);
    expect(within(sheet).getByLabelText("Client secret")).toHaveAccessibleDescription(
      "This is needed.",
    );
    expect(securityApi.saveSsoConnection).not.toHaveBeenCalled();
    await userEvent.type(within(sheet).getByLabelText("Name"), "Acme Entra");
    await userEvent.type(within(sheet).getByLabelText("Directory (tenant) ID"), "tenant");
    await userEvent.type(within(sheet).getByLabelText("Client ID"), "client");
    await userEvent.type(within(sheet).getByLabelText("Client secret"), "secret");
    await userEvent.click(save);
    expect(securityApi.saveSsoConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        provider: "entra",
        name: "Acme Entra",
        tenant_id: "tenant",
        client_id: "client",
        client_secret: "secret",
        issuer: null,
        metadata_xml: null,
        role_mapping: {},
      }),
    );
  });

  it("keeps the stored secret when a connection changes, and its groups", async () => {
    vi.mocked(securityApi.getSso).mockResolvedValue({ ...SSO, connection: CONNECTION });
    vi.mocked(securityApi.saveSsoConnection).mockResolvedValue(CONNECTION);
    renderAdmin(<SecuritySettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Change connection" }));
    const sheet = screen.getByRole("dialog", { name: "Change single sign-on" });
    expect(within(sheet).getByLabelText("Client secret")).toHaveValue("");
    await userEvent.type(within(sheet).getByLabelText("Name"), " 2");
    await userEvent.click(within(sheet).getByRole("button", { name: "Save connection" }));
    expect(securityApi.saveSsoConnection).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Acme sign-in 2",
        client_secret: null,
        role_claim: "groups",
        role_mapping: { hiring: "role-1" },
      }),
    );
  });

  it("says who is locked out before the only way in is removed", async () => {
    vi.mocked(securityApi.getSso).mockResolvedValue({ ...SSO, connection: CONNECTION });
    vi.mocked(securityApi.getSecurity).mockResolvedValue({ mfa: "admins", sso_only: true });
    renderAdmin(<SecuritySettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove connection…" }));
    expect(
      screen.getByRole("dialog", { name: "Remove Acme sign-in?" }),
    ).toHaveAccessibleDescription(/nobody but an administrator can sign in/);
    expect(securityApi.removeSsoConnection).not.toHaveBeenCalled();
  });

  it("gives the DNS record for a new domain and says when it isn't there yet", async () => {
    const domain = {
      id: "d1",
      domain: "acme.example",
      verified_at: null,
      txt_name: "_hirevion.acme.example",
      txt_value: "hirevion-verification=abc",
    };
    vi.mocked(securityApi.addSsoDomain).mockImplementation(async () => {
      vi.mocked(securityApi.getSso).mockResolvedValue({ ...SSO, domains: [domain] });
      return domain;
    });
    vi.mocked(securityApi.verifySsoDomain).mockRejectedValue(
      problem(409, "domain-unverified", "The TXT record isn't there yet"),
    );
    renderAdmin(<SecuritySettings />);
    await userEvent.type(await screen.findByLabelText("Add a domain"), "acme.example");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText("hirevion-verification=abc")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Check acme.example now" }));
    expect(securityApi.verifySsoDomain).toHaveBeenCalledWith("d1");
  });

  it("puts a refused domain's reason beside its box", async () => {
    vi.mocked(securityApi.addSsoDomain).mockRejectedValue(
      problem(409, "domain-claimed", "Another organisation verified it"),
    );
    renderAdmin(<SecuritySettings />);
    const box = await screen.findByLabelText("Add a domain");
    await userEvent.type(box, "taken.example");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(box).toHaveAccessibleDescription(/Another organisation has already verified/),
    );
  });

  it("shows a directory's token once, and asks before replacing it", async () => {
    vi.mocked(securityApi.issueScimToken).mockImplementation(async () => {
      vi.mocked(securityApi.getSso).mockResolvedValue({
        ...SSO,
        scim: {
          ...SSO.scim,
          token: { prefix: "hv_abc", created_at: "2026-12-01T10:00:00Z", last_used_at: null },
        },
      } as securityApi.SsoSettings);
      return "hv_abc_secret";
    });
    renderAdmin(<SecuritySettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Make a token" }));
    expect(await screen.findByText("hv_abc_secret")).toBeVisible();
    await userEvent.click(screen.getByText("I've stored it"));
    await waitFor(() => expect(screen.queryByText("hv_abc_secret")).toBeNull());
    await userEvent.click(await screen.findByRole("button", { name: "Replace token…" }));
    expect(securityApi.issueScimToken).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("dialog", { name: "Replace the token?" })).toBeVisible();
  });
});
