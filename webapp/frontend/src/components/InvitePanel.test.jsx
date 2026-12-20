import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import InvitePanel, { describeExpiry, describeUses, inviteUrl } from "./InvitePanel.jsx";
import * as invitesApi from "../api/invites.js";

vi.mock("../api/invites.js", () => ({
  listCampaignInvites: vi.fn(),
  createCampaignInvite: vi.fn(),
  revokeCampaignInvite: vi.fn(),
  setJoinApproval: vi.fn(),
}));

const DAY = 24 * 60 * 60 * 1000;

const invite = (overrides = {}) => ({
  id: "invite-1",
  code: "ABC123",
  label: null,
  created_at: new Date().toISOString(),
  // A little over three days, so "3 days" survives the test's own runtime.
  expires_at: new Date(Date.now() + 3 * DAY + 60_000).toISOString(),
  max_uses: 5,
  use_count: 2,
  is_live: true,
  ...overrides,
});

function installClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined);
  // Install AFTER userEvent.setup(), which attaches its own clipboard stub to
  // the jsdom view and would otherwise shadow this one. jsdom exposes
  // navigator.clipboard as a getter-only property, hence defineProperty.
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText },
    configurable: true,
  });
  return writeText;
}

describe("InvitePanel", () => {
  beforeEach(() => {
    invitesApi.listCampaignInvites.mockResolvedValue([invite()]);
  });

  afterEach(() => {
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  it("builds an absolute join URL from the code", () => {
    expect(inviteUrl("ABC123")).toBe(`${window.location.origin}/join/ABC123`);
  });

  describe("describing an invite", () => {
    const now = Date.parse("2026-09-13T12:00:00Z");

    it("says how long is left in the largest whole unit", () => {
      expect(describeExpiry(new Date(now + 3 * DAY + 5).toISOString(), now)).toBe("expires in 3 days");
      expect(describeExpiry(new Date(now + DAY + 5).toISOString(), now)).toBe("expires in 1 day");
      expect(describeExpiry(new Date(now + 5 * 3_600_000 + 5).toISOString(), now)).toBe("expires in 5 hours");
      expect(describeExpiry(new Date(now + 90_000).toISOString(), now)).toBe("expires in 1 minute");
      expect(describeExpiry(new Date(now - 1).toISOString(), now)).toBe("expired");
    });

    it("counts uses against the limit, or says there is none", () => {
      expect(describeUses({ use_count: 2, max_uses: 5 })).toBe("2 of 5 used");
      expect(describeUses({ use_count: 3, max_uses: null })).toBe("3 used · no limit");
    });
  });

  it("lists each invite with its label, link, expiry and uses", async () => {
    invitesApi.listCampaignInvites.mockResolvedValue([invite({ label: "for Sam" })]);

    render(<InvitePanel campaignId="campaign-1" />);

    const row = await screen.findByTestId("invite-row");
    expect(within(row).getByText("for Sam")).toBeInTheDocument();
    expect(within(row).getByText("expires in 3 days")).toBeInTheDocument();
    expect(within(row).getByText("2 of 5 used")).toBeInTheDocument();
    expect(within(row).getByTestId("invite-link")).toHaveTextContent(
      `${window.location.origin}/join/ABC123`,
    );
    expect(invitesApi.listCampaignInvites).toHaveBeenCalledWith("campaign-1", expect.anything());
  });

  it("copies the link", async () => {
    const user = userEvent.setup();
    const writeText = installClipboard();
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Copy link" }));

    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/join/ABC123`);
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
  });

  it("survives a browser that refuses the clipboard", async () => {
    const user = userEvent.setup();
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) },
      configurable: true,
    });
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Copy link" }));

    expect(screen.getByRole("button", { name: "Copy link" })).toBeInTheDocument();
  });

  it("marks a dead invite and offers no link to copy", async () => {
    invitesApi.listCampaignInvites.mockResolvedValue([
      invite({ id: "spent", max_uses: 1, use_count: 1, is_live: false }),
      invite({ id: "old", expires_at: new Date(Date.now() - DAY).toISOString(), max_uses: null, is_live: false }),
    ]);

    render(<InvitePanel campaignId="campaign-1" />);

    const [spent, old] = await screen.findAllByTestId("invite-row");
    expect(within(spent).getByText("Used up")).toBeInTheDocument();
    expect(within(old).getByText("Expired")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Remove link" })).toHaveLength(2);
  });

  it("creates a link with a seven-day expiry and unlimited uses by default", async () => {
    const user = userEvent.setup();
    invitesApi.listCampaignInvites.mockResolvedValue([]);
    invitesApi.createCampaignInvite.mockResolvedValue(invite({ id: "new", code: "NEW999" }));
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Create an invite link" }));
    expect(screen.getByRole("combobox", { name: "Expires after" })).toHaveValue("7");
    expect(screen.getByRole("combobox", { name: "Can be used" })).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Create link" }));

    expect(invitesApi.createCampaignInvite).toHaveBeenCalledWith("campaign-1", {
      label: null,
      expires_in_days: 7,
      max_uses: null,
    });
    expect(await screen.findByTestId("invite-link")).toHaveTextContent("/join/NEW999");
  });

  it("offers exactly the expiry and use choices, and sends the ones picked", async () => {
    const user = userEvent.setup();
    invitesApi.listCampaignInvites.mockResolvedValue([]);
    invitesApi.createCampaignInvite.mockResolvedValue(invite({ id: "new" }));
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Create an invite link" }));
    const expiry = screen.getByRole("combobox", { name: "Expires after" });
    const uses = screen.getByRole("combobox", { name: "Can be used" });
    expect(within(expiry).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "1 day",
      "7 days",
      "30 days",
    ]);
    expect(within(uses).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "1 use",
      "5 uses",
      "10 uses",
      "Unlimited",
    ]);

    await user.type(screen.getByRole("textbox", { name: "Label (optional)" }), "for Sam");
    await user.selectOptions(expiry, "30");
    await user.selectOptions(uses, "1");
    await user.click(screen.getByRole("button", { name: "Create link" }));

    expect(invitesApi.createCampaignInvite).toHaveBeenCalledWith("campaign-1", {
      label: "for Sam",
      expires_in_days: 30,
      max_uses: 1,
    });
  });

  it("revokes a live link after asking, and drops it from the list", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    invitesApi.revokeCampaignInvite.mockResolvedValue(null);
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Revoke link" }));

    expect(window.confirm).toHaveBeenCalled();
    expect(invitesApi.revokeCampaignInvite).toHaveBeenCalledWith("campaign-1", "invite-1");
    await waitFor(() => expect(screen.queryByTestId("invite-row")).not.toBeInTheDocument());
  });

  it("leaves the link alone when the GM changes their mind", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<InvitePanel campaignId="campaign-1" />);

    await user.click(await screen.findByRole("button", { name: "Revoke link" }));

    expect(invitesApi.revokeCampaignInvite).not.toHaveBeenCalled();
    expect(screen.getByTestId("invite-row")).toBeInTheDocument();
  });

  it("has no Regenerate any more", async () => {
    render(<InvitePanel campaignId="campaign-1" />);
    await screen.findByTestId("invite-row");
    expect(screen.queryByRole("button", { name: "Regenerate" })).not.toBeInTheDocument();
  });

  it("toggles approval and reports the updated campaign", async () => {
    const user = userEvent.setup();
    const onApprovalChange = vi.fn();
    invitesApi.setJoinApproval.mockResolvedValue({ id: "campaign-1", join_requires_approval: true });
    render(
      <InvitePanel campaignId="campaign-1" joinRequiresApproval={false} onApprovalChange={onApprovalChange} />,
    );

    const toggle = await screen.findByRole("checkbox", { name: /New members need my approval/ });
    expect(toggle).not.toBeChecked();
    await user.click(toggle);

    expect(invitesApi.setJoinApproval).toHaveBeenCalledWith("campaign-1", true);
    await waitFor(() =>
      expect(onApprovalChange).toHaveBeenCalledWith({ id: "campaign-1", join_requires_approval: true }),
    );
  });

  it("shows the toggle on when the campaign already requires approval", async () => {
    render(<InvitePanel campaignId="campaign-1" joinRequiresApproval />);
    expect(
      await screen.findByRole("checkbox", { name: /New members need my approval/ }),
    ).toBeChecked();
  });

  describe("compact", () => {
    it("shows the newest live link and nothing else", async () => {
      invitesApi.listCampaignInvites.mockResolvedValue([
        invite({ id: "dead", code: "DEAD00", is_live: false }),
        invite({ id: "live", code: "LIVE11" }),
      ]);

      render(<InvitePanel campaignId="campaign-1" compact />);

      expect(await screen.findByTestId("invite-link")).toHaveTextContent("/join/LIVE11");
      expect(screen.queryByText(/Send a link to your players/)).not.toBeInTheDocument();
      expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    });

    it("offers to make a link when there is no live one", async () => {
      const user = userEvent.setup();
      invitesApi.listCampaignInvites.mockResolvedValue([]);
      invitesApi.createCampaignInvite.mockResolvedValue(invite({ code: "FRESH1" }));
      render(<InvitePanel campaignId="campaign-1" compact />);

      await user.click(await screen.findByRole("button", { name: "Create an invite link" }));

      expect(invitesApi.createCampaignInvite).toHaveBeenCalledWith("campaign-1", {
        expires_in_days: 7,
        max_uses: null,
        label: null,
      });
      expect(await screen.findByTestId("invite-link")).toHaveTextContent("/join/FRESH1");
    });
  });

  it("renders nothing without a campaign", () => {
    const { container } = render(<InvitePanel campaignId={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
