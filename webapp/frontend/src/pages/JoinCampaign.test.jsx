import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import JoinCampaign from "./JoinCampaign.jsx";
import * as invitesApi from "../api/invites.js";
import * as campaignsApi from "../api/campaigns.js";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ code: "ABC123" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => mockAuth,
}));

vi.mock("../api/invites.js", () => ({ fetchInvite: vi.fn() }));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: vi.fn(),
  joinCampaign: vi.fn(),
}));

const invite = (overrides = {}) => ({
  campaign_id: "campaign-1",
  campaign_name: "The Lost Mine",
  gm_display_name: "Ariadne",
  member_count: 3,
  archived: false,
  ...overrides,
});

function renderPage() {
  return render(
    <MemoryRouter>
      <JoinCampaign />
    </MemoryRouter>,
  );
}

describe("JoinCampaign", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockAuth = { user: null, loading: false };
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("names the campaign and the GM who invited you", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    expect(await screen.findByRole("heading", { name: "The Lost Mine" })).toBeInTheDocument();
    expect(screen.getByText("You've been invited to")).toBeInTheDocument();
    expect(screen.getByText("3 members by Ariadne")).toBeInTheDocument();
  });

  it("resolves the code without a session", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    await screen.findByRole("heading", { name: "The Lost Mine" });
    expect(invitesApi.fetchInvite).toHaveBeenCalledWith("ABC123", expect.anything());
  });

  it("sends a signed-out visitor to sign in and back to the same link", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    const link = await screen.findByRole("link", { name: "Sign in to join" });
    expect(link).toHaveAttribute(
      "href",
      `/auth/login?next=${encodeURIComponent("/join/ABC123")}`,
    );
  });

  it("offers Join to a signed-in visitor who is not a member", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.fetchCampaigns.mockResolvedValue([{ id: "other-campaign" }]);

    renderPage();

    expect(await screen.findByRole("button", { name: "Join campaign" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in to join" })).not.toBeInTheDocument();
  });

  it("joins and goes to the campaign", async () => {
    const user = userEvent.setup();
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockResolvedValue({ id: "campaign-1" });

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join campaign" }));

    expect(campaignsApi.joinCampaign).toHaveBeenCalledWith("ABC123");
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1");
    });
  });

  it("says so, with a way in, when you are already a member", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.fetchCampaigns.mockResolvedValue([{ id: "campaign-1" }]);

    renderPage();

    expect(await screen.findByText("You're already in this campaign.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open The Lost Mine" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1",
    );
    expect(screen.queryByRole("button", { name: "Join campaign" })).not.toBeInTheDocument();
  });

  it("folds a lost race on the join into the already-a-member answer", async () => {
    const user = userEvent.setup();
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockRejectedValue(
      new Error("You are already a member of this campaign"),
    );

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join campaign" }));

    expect(await screen.findByText("You're already in this campaign.")).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("surfaces any other join failure without losing the page", async () => {
    const user = userEvent.setup();
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockRejectedValue(new Error("Something broke"));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join campaign" }));

    expect(await screen.findByText("Something broke")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Join campaign" })).toBeInTheDocument();
  });

  it("explains an archived campaign instead of offering to join it", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    invitesApi.fetchInvite.mockResolvedValue(invite({ archived: true }));

    renderPage();

    expect(await screen.findByText(/This campaign is archived/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Join campaign" })).not.toBeInTheDocument();
  });

  it("says a dead link is dead without guessing why", async () => {
    invitesApi.fetchInvite.mockRejectedValue(new Error("This invite link is not valid."));

    renderPage();

    expect(
      await screen.findByRole("heading", { name: "This invite link doesn't work" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Quest Board" })).toBeInTheDocument();
  });

  it("drops the 'by …' clause when the campaign has no GM to name", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite({ gm_display_name: null, member_count: 1 }));

    renderPage();

    expect(await screen.findByText("1 member")).toBeInTheDocument();
  });
});
