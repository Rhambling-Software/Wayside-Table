/**
 * Analytics (CAMP-7, D14), with the server stubbed.
 *
 * Two things here are worth a test each on their own: that a rate is never
 * the colour alone (IS-295), and that a player is not handed the whole table
 * or the share link (D14, #671). The rest is the share panel's four states and
 * the two nobody draws — still loading, and would not load.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignAnalytics from "./CampaignAnalytics.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchCampaignAnalytics: vi.fn(),
  generateAnalyticsShareToken: vi.fn(),
  revokeAnalyticsShareToken: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

vi.mock("../hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
  useAuth: () => ({ user: { id: "u-priya", display_name: "Priya Raghunathan" } }),
}));

const CAMPAIGN = "c1";

const member = (over) => ({
  role: "player",
  sessions_eligible: 11,
  sessions_attended: 11,
  attendance_rate: 1,
  vote_sessions_eligible: 6,
  vote_sessions_participated: 6,
  vote_participation_rate: 1,
  ...over,
});

const MEMBERS = [
  member({ user_id: "u-dana", display_name: "Dana Whitlock", role: "gm", vote_sessions_eligible: 0, vote_sessions_participated: 0, vote_participation_rate: null }),
  member({ user_id: "u-priya", display_name: "Priya Raghunathan", sessions_attended: 10, attendance_rate: 10 / 11 }),
  member({ user_id: "u-ines", display_name: "Ines Okonkwo", sessions_attended: 8, attendance_rate: 8 / 11, vote_sessions_participated: 4, vote_participation_rate: 4 / 6 }),
  member({ user_id: "u-juno", display_name: "Juno Adeyemi", sessions_eligible: 10, sessions_attended: 3, attendance_rate: 0.3, vote_sessions_eligible: 0, vote_sessions_participated: 0, vote_participation_rate: null }),
];

const NUMBERS = {
  total_sessions: 14,
  proposed_sessions: 0,
  confirmed_sessions: 1,
  completed_sessions: 11,
  cancelled_sessions: 2,
  average_gap_days: 14.2,
  sessions_last_30_days: 2,
  sessions_last_12_months: 11,
  members: MEMBERS,
};

const broke = () => Object.assign(new Error("Server error"), { status: 500 });
const TOKEN = "amberwake-4q8k";

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/analytics`]}>
      <Routes>
        <Route path="/campaigns/:id/analytics" element={<CampaignAnalytics />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
  api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: null });
  api.fetchCampaignAnalytics.mockResolvedValue(NUMBERS);
  api.generateAnalyticsShareToken.mockResolvedValue({ share_token: TOKEN });
  api.revokeAnalyticsShareToken.mockResolvedValue(undefined);
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Analytics · the numbers (CA-238, CA-239)", () => {
  it("counts the sessions four ways", async () => {
    renderPage();
    const top = (await screen.findByText("sessions")).closest(".stat-row");
    for (const [value, label] of [["14", "sessions"], ["11", "played"], ["1", "coming up"], ["2", "canceled"]]) {
      expect(within(top).getByText(label).previousSibling).toHaveTextContent(value);
    }
  });

  it("says how often they play, and how lately", async () => {
    renderPage();
    expect(await screen.findByText("between sessions, on average")).toBeInTheDocument();
    expect(screen.getByText("14 days")).toBeInTheDocument();
    expect(screen.getByText("played in the last 30 days")).toBeInTheDocument();
  });

  it("has no gap to report under two played, and says why", async () => {
    api.fetchCampaignAnalytics.mockResolvedValue({
      ...NUMBERS,
      completed_sessions: 1,
      average_gap_days: null,
      sessions_last_30_days: 1,
    });
    renderPage();

    expect(await screen.findByText("between sessions")).toBeInTheDocument();
    expect(
      screen.getByText("The gap between sessions needs at least 2 played."),
    ).toBeInTheDocument();
  });
});

describe("Analytics · a rate is never the colour alone (CA-240, IS-295)", () => {
  it("prints the percentage and the fraction it came from", async () => {
    asGm();
    renderPage();

    const row = (await screen.findByText("Ines Okonkwo")).closest("tr");
    expect(within(row).getByText("73%")).toHaveClass("rate--mid");
    expect(within(row).getByText("8 of 11")).toBeInTheDocument();
    expect(within(row).getByText("67%")).toHaveClass("rate--mid");
  });

  it("bands the three the same way the public page does", async () => {
    asGm();
    renderPage();
    await screen.findByText("Dana Whitlock");

    const rate = (name, text) =>
      within(screen.getByText(name).closest("tr")).getByText(text);
    expect(rate("Dana Whitlock", "100%")).toHaveClass("rate--hi");
    expect(rate("Priya Raghunathan", "91%")).toHaveClass("rate--hi");
    expect(rate("Juno Adeyemi", "30%")).toHaveClass("rate--lo");
  });

  it("says in words what the dash means, for a reader who cannot see it", async () => {
    asGm();
    renderPage();

    const row = (await screen.findByText("Juno Adeyemi")).closest("tr");
    const dash = within(row).getByText("—");
    expect(dash).toHaveAttribute("aria-hidden", "true");
    expect(within(row).getByText("Nothing counted yet")).toHaveClass("sr-only");
  });

  it("names whose row each line is, for a reader moving cell by cell", async () => {
    asGm();
    renderPage();

    const row = (await screen.findByText("Dana Whitlock")).closest("tr");
    expect(within(row).getAllByRole("rowheader")).toHaveLength(1);
    expect(within(row).getByText("GM")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Who comes" })).toBeInTheDocument();
  });

  it("says what it counts", async () => {
    renderPage();
    expect(
      await screen.findByText("Only sessions after each person joined count."),
    ).toBeInTheDocument();
  });
});

describe("Analytics · what a player gets (D14)", () => {
  it("is their own line and nobody else's", async () => {
    renderPage();

    expect(await screen.findByRole("heading", { name: "You" })).toBeInTheDocument();
    expect(screen.getByText("Priya Raghunathan")).toBeInTheDocument();
    expect(screen.queryByText("Dana Whitlock")).toBeNull();
    expect(screen.queryByText("Ines Okonkwo")).toBeNull();
  });

  it("has no share panel at all", async () => {
    renderPage();
    await screen.findByRole("heading", { name: "You" });
    expect(screen.queryByRole("heading", { name: "Share these numbers" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Make a link" })).toBeNull();
  });

  it("still gets the campaign-wide numbers", async () => {
    renderPage();
    expect(await screen.findByText("14 days")).toBeInTheDocument();
  });
});

describe("Analytics · the share link (CA-233 to CA-237)", () => {
  it("says what a link would let in before there is one", async () => {
    asGm();
    renderPage();

    expect(
      await screen.findByText(
        /No link yet\. Anyone with a link can see this page without signing in\./,
      ),
    ).toBeInTheDocument();
  });

  it("makes one, and says so while it is making it", async () => {
    const user = userEvent.setup();
    asGm();
    let release;
    api.generateAnalyticsShareToken.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve({ share_token: TOKEN });
      }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make a link" }));
    expect(await screen.findByRole("button", { name: /Making it…/ })).toBeInTheDocument();

    release();
    const link = await screen.findByLabelText("The share link");
    expect(link).toHaveValue(`${window.location.origin}/analytics/share/${TOKEN}`);
    expect(link).toHaveAttribute("readonly");
  });

  it("says so when the link could not be made", async () => {
    const user = userEvent.setup();
    asGm();
    api.generateAnalyticsShareToken.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make a link" }));
    expect(await screen.findByText("Wayside Table couldn’t make the link.")).toBeInTheDocument();
  });

  it("copies it, and says Copied (CA-235)", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: TOKEN });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Copy" }));
    expect(await screen.findByText("Copied")).toBeInTheDocument();
    expect(await navigator.clipboard.readText()).toBe(
      `${window.location.origin}/analytics/share/${TOKEN}`,
    );
  });

  it("says what to do instead when the clipboard refuses", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: TOKEN });
    renderPage();

    const copy = await screen.findByRole("button", { name: "Copy" });
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("denied"));
    await user.click(copy);
    expect(await screen.findByText("Select the link above and copy it yourself.")).toBeInTheDocument();
  });

  it("says what a new link costs before making one (CA-236)", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: TOKEN });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make a new link…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "The current link stops working at once. Anyone who had it needs the new one.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Make a new link" }));
    await waitFor(() => expect(api.generateAnalyticsShareToken).toHaveBeenCalledWith(CAMPAIGN));
  });

  it("says what turning it off costs, and turns it off (CA-237)", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: TOKEN });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Turn it off…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "Anyone with the current link loses access at once. You can make another later.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Turn it off" }));
    await waitFor(() => expect(api.revokeAnalyticsShareToken).toHaveBeenCalledWith(CAMPAIGN));
    expect(await screen.findByText(/No link yet/)).toBeInTheDocument();
  });
});

describe("Analytics · waiting, and a read that failed", () => {
  it("says what it is waiting for", async () => {
    api.fetchCampaignAnalytics.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the numbers…")).toBeInTheDocument();
  });

  it("offers Try again when the numbers will not load", async () => {
    const user = userEvent.setup();
    api.fetchCampaignAnalytics.mockRejectedValueOnce(broke());
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load the numbers")).closest(".banner");
    expect(banner).toHaveTextContent("Try again in a moment.");

    api.fetchCampaignAnalytics.mockResolvedValue(NUMBERS);
    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("14 days")).toBeInTheDocument();
  });

  it("says so when nobody has been in a session yet", async () => {
    asGm();
    api.fetchCampaignAnalytics.mockResolvedValue({ ...NUMBERS, members: [] });
    renderPage();
    expect(await screen.findByText("Nobody has been in a session yet.")).toBeInTheDocument();
  });
});

describe("a refused answer to a share-link question (#1681)", () => {
  beforeEach(() => {
    asGm();
    api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, analytics_share_token: TOKEN });
  });

  it("is said inside the question about a new link", async () => {
    api.generateAnalyticsShareToken.mockRejectedValue(broke());
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Make a new link…" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Make a new link" }));
    expect(
      await within(dialog).findByText("Wayside Table couldn’t make a new link. The current link still works."),
    ).toBeVisible();
  });

  it("is said inside the question about turning it off, and not again next time", async () => {
    api.revokeAnalyticsShareToken.mockRejectedValue(broke());
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Turn it off…" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Turn it off" }));
    const said = "Wayside Table couldn’t turn the link off. It still works.";
    expect(await within(dialog).findByText(said)).toBeVisible();

    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Turn it off…" }));
    expect(screen.queryByText(said)).not.toBeInTheDocument();
  });
});
