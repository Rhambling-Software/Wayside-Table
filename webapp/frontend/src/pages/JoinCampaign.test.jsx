/**
 * The invitation (PUB-3). Every state a real link reaches, including the two
 * that are easy to skip: the dead link, which is a stop and not a failure to
 * retry, and the recording line, which has to be there *before* anyone joins
 * and absent on a table that does not record.
 */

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

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));
const ways = vi.hoisted(() => ({ fetchWays: vi.fn() }));
vi.mock("../api/auth.js", () => ways);

/** The Amberwake Accord, as `GET /api/invites/{code}` answers for it. */
const invite = (overrides = {}) => ({
  campaign_id: "campaign-1",
  campaign_name: "The Amberwake Accord",
  gm_display_name: "Dana",
  member_count: 6,
  game_system: "Pathfinder 2e",
  records_sessions: true,
  ...overrides,
});

const outcome = (kind = "joined") => ({
  outcome: kind,
  campaign_id: "campaign-1",
  campaign_name: "The Amberwake Accord",
});

function refused(message, status = 400) {
  const err = new Error(message);
  err.status = status;
  return err;
}

const signedIn = () => {
  mockAuth = { user: { id: "user-1" }, loading: false };
};

function renderPage(path = "/join/ABC123") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <JoinCampaign />
    </MemoryRouter>,
  );
}

describe("JoinCampaign", () => {
  beforeEach(() => {
    ways.fetchWays.mockResolvedValue({ email: false, provider: true, provider_name: "" });
    mockNavigate.mockReset();
    mockAuth = { user: null, loading: false };
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    // The footer's version is the frame's business and is tested there.
    meta.fetchMeta.mockReturnValue(new Promise(() => {}));
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("says what you have been invited to, and who by (SH-083)", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    expect(
      await screen.findByRole("heading", { name: "The Amberwake Accord" }),
    ).toBeInTheDocument();
    expect(screen.getByText("An invitation")).toBeInTheDocument();
    expect(screen.getByText(/Pathfinder 2e · 6 members · invited by/)).toBeInTheDocument();
    expect(screen.getByText("Dana")).toBeInTheDocument();
  });

  it("names itself plainly while it is still looking the code up, then adds the campaign (#796)", async () => {
    invitesApi.fetchInvite.mockReturnValue(new Promise(() => {}));
    const looking = renderPage();

    expect(document.title).toBe("An invitation · Wayside Table");
    expect(document.title).not.toMatch(/undefined/);
    looking.unmount();

    invitesApi.fetchInvite.mockResolvedValue(invite());
    renderPage();
    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    // The title is written by an effect, which can land a tick after the
    // heading does; asserting it synchronously raced under CI load.
    await waitFor(() =>
      expect(document.title).toBe("An invitation · The Amberwake Accord · Wayside Table"),
    );
  });

  it("resolves the code without a session", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    expect(invitesApi.fetchInvite).toHaveBeenCalledWith("ABC123", expect.anything());
  });

  it("drops the parts the server has no answer for (SH-083)", async () => {
    // A backend older than this lane sends neither new field; a campaign that
    // has never set a system sends null. Both read the same here.
    invitesApi.fetchInvite.mockResolvedValue(
      invite({ game_system: null, gm_display_name: null, member_count: 1 }),
    );

    renderPage();

    expect(await screen.findByText("1 member")).toBeInTheDocument();
    expect(screen.queryByText(/Pathfinder/)).not.toBeInTheDocument();
    expect(screen.queryByText(/invited by/)).not.toBeInTheDocument();
  });

  it("says the table records before anyone joins (IS-196)", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    expect(await screen.findByText(/By joining, you agree to be recorded/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "See what is kept and who can see it" }),
    ).toHaveAttribute("href", "/privacy");
  });

  it("says nothing about recording where the campaign does not (IS-196)", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite({ records_sessions: false }));

    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    expect(screen.queryByText(/agree to be recorded/)).not.toBeInTheDocument();
  });

  it("omits the recording line on a backend that has not caught up (IS-196)", async () => {
    const older = invite();
    delete older.records_sessions;
    delete older.game_system;
    invitesApi.fetchInvite.mockResolvedValue(older);

    renderPage();

    await screen.findByRole("heading", { name: "The Amberwake Accord" });
    expect(screen.queryByText(/agree to be recorded/)).not.toBeInTheDocument();
    expect(screen.getByText(/6 members · invited by/)).toBeInTheDocument();
  });

  it("says it is looking the invitation up (SH-081)", () => {
    invitesApi.fetchInvite.mockReturnValue(new Promise(() => {}));

    renderPage();

    expect(screen.getByRole("status")).toHaveTextContent("Looking up the invitation…");
  });

  it("stops on a dead link without guessing why, and says why it says no more (SH-082, D65)", async () => {
    invitesApi.fetchInvite.mockRejectedValue(refused("This invite link is not valid.", 404));

    renderPage();

    expect(
      await screen.findByRole("heading", { name: "This invitation no longer works." }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/used up, withdrawn, run out, or its campaign gone/),
    ).toBeInTheDocument();
    // The sentence that is the point of the state: why one line covers five
    // reasons.
    expect(screen.getByText(/nobody can try codes/)).toBeInTheDocument();
    // No reason offered — expired, used up, revoked and archived look alike.
    expect(screen.queryByText(/archived|expired|revoked/i)).not.toBeInTheDocument();
    // It is a stop, not a failure: there is nothing to retry.
    expect(screen.queryByRole("button", { name: /try again/i })).not.toBeInTheDocument();
  });

  it("goes through the sign-in page on a server that emails codes (#1148)", async () => {
    ways.fetchWays.mockResolvedValue({ email: true, provider: false, provider_name: "" });
    invitesApi.fetchInvite.mockResolvedValue(invite());
    renderPage();
    expect(await screen.findByRole("link", { name: "Sign in to join" })).toHaveAttribute(
      "href",
      `/login?next=${encodeURIComponent("/join/ABC123")}`,
    );
  });

  it("sends a signed-out visitor to sign in and back to the same link (SH-087)", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    const link = await screen.findByRole("link", { name: "Sign in to join" });
    await waitFor(() =>
      expect(link).toHaveAttribute(
        "href",
        `/auth/login?next=${encodeURIComponent("/join/ABC123")}`,
      ),
    );
    // The provider's, not a route: the frame must not swallow the click.
    expect(link).toHaveAttribute("rel", "external");
    expect(screen.getByText("You’ll come straight back here.")).toBeInTheDocument();
  });

  it("offers Join to a signed-in visitor who is not a member (SH-083)", async () => {
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.fetchCampaigns.mockResolvedValue([{ id: "other-campaign" }]);

    renderPage();

    expect(await screen.findByRole("button", { name: "Join the campaign" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in to join" })).not.toBeInTheDocument();
  });

  it("points a newcomer at the player's guide (SH-091)", async () => {
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage();

    expect(await screen.findByRole("link", { name: "joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
  });

  it("joins and goes straight into the campaign (SH-090)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockResolvedValue(outcome());

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    expect(campaignsApi.joinCampaign).toHaveBeenCalledWith("ABC123");
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1");
    });
  });

  it("says it is joining while it joins (SH-085)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockReturnValue(new Promise(() => {}));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    const button = await screen.findByRole("button", { name: /Joining/ });
    expect(button).toHaveAttribute("aria-busy", "true");
  });

  it("keeps the page and the button when a join does not go through (SH-086)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockRejectedValue(
      refused("This invite link is no longer valid.", 404),
    );

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    const said = await screen.findByRole("alert");
    expect(said).toHaveTextContent("Wayside Table couldn’t add you to the campaign.");
    expect(said).toHaveTextContent("This invite link is no longer valid.");
    expect(said).toHaveTextContent("Nothing has changed");
    expect(screen.getByRole("button", { name: "Join the campaign" })).toBeEnabled();
    expect(screen.getByRole("heading", { name: "The Amberwake Accord" })).toBeInTheDocument();
  });

  it("says plainly when the request never reached anybody (SH-086)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    // A dropped connection has no sentence of the server's to borrow.
    campaignsApi.joinCampaign.mockRejectedValue(new TypeError("Failed to fetch"));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Wayside Table didn’t answer, so you haven’t joined the campaign. Try again.",
    );
  });

  it("names the GM who to let you join when a campaign approves joins (SH-088)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockResolvedValue(outcome("requested"));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByText("You asked Dana to let you join")).toBeInTheDocument();
    expect(screen.getByText(/Its GM approves who joins/)).toBeInTheDocument();
    // Not a member yet, so there is no campaign to send them to.
    expect(mockNavigate).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Join the campaign" })).not.toBeInTheDocument();
    // A way onward, not just a wait (SH-088).
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
  });

  // #1680: any failure at all used to say the invitation was dead.
  it.each([
    ["the server failed", refused("Internal Server Error", 500)],
    ["there were too many tries", refused("Too many requests", 429)],
    ["nothing answered", new TypeError("Failed to fetch")],
  ])("doesn’t call the invitation dead when %s, and checks it again", async (_, err) => {
    invitesApi.fetchInvite.mockRejectedValueOnce(err);
    invitesApi.fetchInvite.mockResolvedValue(invite());
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText("Wayside Table couldn’t check this invitation")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "This invitation no longer works." }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Sign in to join" })).toBeInTheDocument();
  });

  it("still says the request is waiting when the link is now spent (SH-088)", async () => {
    signedIn();
    invitesApi.fetchInvite.mockRejectedValue(refused("This invite link is not valid.", 404));

    renderPage("/join/ABC123?requested=1");

    expect(await screen.findByText("You asked the GM to let you join")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "This invitation no longer works." }),
    ).not.toBeInTheDocument();
    expect(campaignsApi.joinCampaign).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/dashboard");
  });

  it("ignores ?requested=1 for someone who is not signed in", async () => {
    invitesApi.fetchInvite.mockResolvedValue(invite());

    renderPage("/join/ABC123?requested=1");

    expect(await screen.findByRole("link", { name: "Sign in to join" })).toBeInTheDocument();
    expect(screen.queryByText(/to let you join/)).not.toBeInTheDocument();
  });

  it("says so, with a way in, when you are already a member (SH-084)", async () => {
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.fetchCampaigns.mockResolvedValue([{ id: "campaign-1" }]);

    renderPage();

    expect(await screen.findByText("You’re already in this campaign.")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open The Amberwake Accord" }),
    ).toHaveAttribute("href", "/campaigns/campaign-1");
    expect(screen.queryByRole("button", { name: "Join the campaign" })).not.toBeInTheDocument();
    // Nothing to consent to: they are in it already.
    expect(screen.queryByText(/agree to be recorded/)).not.toBeInTheDocument();
  });

  it("folds a join that raced another tab into the same answer (SH-089)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockResolvedValue(outcome("already_member"));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    expect(await screen.findByText("You’re already in this campaign.")).toBeInTheDocument();
    expect(mockNavigate).not.toHaveBeenCalled();
  });

  it("takes the same path a pasted link on Home takes (IS-357, D46)", async () => {
    const user = userEvent.setup();
    signedIn();
    invitesApi.fetchInvite.mockResolvedValue(invite());
    campaignsApi.joinCampaign.mockResolvedValue(outcome("requested"));

    renderPage();
    await user.click(await screen.findByRole("button", { name: "Join the campaign" }));

    // One call, the bare code, and the outcome — not the preview — decides
    // what is said. Home's Join box calls the same function the same way.
    expect(campaignsApi.joinCampaign).toHaveBeenCalledTimes(1);
    expect(campaignsApi.joinCampaign).toHaveBeenCalledWith("ABC123");
    expect(await screen.findByText("You asked Dana to let you join")).toBeInTheDocument();
  });
});
