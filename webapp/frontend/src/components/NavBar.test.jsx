import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import NavBar from "./NavBar.jsx";
import { CampaignProvider, useDeclareCampaign } from "./CampaignContext.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { display_name: "Rhea", is_admin: false } }),
}));

vi.mock("../hooks/useTheme.jsx", () => ({
  useTheme: () => ({ theme: "dark", toggle: vi.fn() }),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: vi.fn(),
}));

const CAMPAIGNS = [
  { id: "c1", name: "The Sunless Reach", my_role: "gm" },
  { id: "c2", name: "Salt & Sorrow", my_role: "player" },
];

/** Stands in for a session page: knows its campaign, declares it to the bar. */
function DeclaringPage({ campaignId }) {
  useDeclareCampaign(campaignId);
  return <p>Session page</p>;
}

function renderNav(path, { campaigns = CAMPAIGNS, children = null } = {}) {
  campaignsApi.fetchCampaigns.mockResolvedValue(campaigns);
  return render(
    <MemoryRouter initialEntries={[path]}>
      <CampaignProvider>
        <NavBar />
        {children}
      </CampaignProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("NavBar", () => {
  it("links home from a page that is not inside a campaign", async () => {
    renderNav("/profile");

    expect(screen.getByRole("link", { name: "Quest Board" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    await waitFor(() => expect(campaignsApi.fetchCampaigns).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: "Sessions" })).not.toBeInTheDocument();
  });

  it("shows the campaign's destinations when the route is inside one", async () => {
    renderNav("/campaigns/c1/wiki");

    expect(await screen.findByRole("link", { name: "Prep" })).toHaveAttribute(
      "href",
      "/campaigns/c1/planning",
    );
    expect(screen.getByRole("link", { name: "Sessions" })).toHaveAttribute(
      "href",
      "/campaigns/c1",
    );
    expect(screen.getByRole("link", { name: "Wiki" })).toHaveAttribute(
      "href",
      "/campaigns/c1/wiki",
    );
    expect(screen.getByRole("link", { name: "Highlights" })).toHaveAttribute(
      "href",
      "/campaigns/c1/highlights",
    );
  });

  it("does not offer Prep to a player — the workspace would bounce them", async () => {
    renderNav("/campaigns/c2");

    expect(await screen.findByRole("link", { name: "Sessions" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Prep" })).not.toBeInTheDocument();
  });

  it("offers a switcher only when the user is in more than one campaign", async () => {
    const { unmount } = renderNav("/campaigns/c1");
    expect(
      await screen.findByRole("combobox", { name: "Switch campaign" }),
    ).toHaveValue("c1");
    unmount();

    renderNav("/campaigns/c1", { campaigns: [CAMPAIGNS[0]] });
    // The one campaign is named instead, so the bar still says where you are.
    expect(await screen.findByText("The Sunless Reach")).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "Switch campaign" }),
    ).not.toBeInTheDocument();
  });

  it("switches campaign by navigating to the chosen one", async () => {
    const user = userEvent.setup();
    renderNav("/campaigns/c1", {
      children: (
        <Routes>
          <Route path="/campaigns/c1" element={<p>Campaign one</p>} />
          <Route path="/campaigns/c2" element={<p>Campaign two</p>} />
        </Routes>
      ),
    });

    await user.selectOptions(
      await screen.findByRole("combobox", { name: "Switch campaign" }),
      "c2",
    );

    expect(await screen.findByText("Campaign two")).toBeInTheDocument();
  });

  it("uses the campaign a session page declares, since the URL has no id", async () => {
    renderNav("/sessions/s1", {
      children: (
        <Routes>
          <Route path="/sessions/:id" element={<DeclaringPage campaignId="c1" />} />
        </Routes>
      ),
    });

    expect(await screen.findByRole("link", { name: "Sessions" })).toHaveAttribute(
      "href",
      "/campaigns/c1",
    );
  });

  it("drops a declared campaign as soon as you leave the page that declared it", async () => {
    const user = userEvent.setup();
    renderNav("/sessions/s1", {
      children: (
        <Routes>
          <Route path="/sessions/:id" element={<DeclaringPage campaignId="c1" />} />
          <Route path="/dashboard" element={<p>Dashboard</p>} />
        </Routes>
      ),
    });
    await screen.findByRole("link", { name: "Sessions" });

    await user.click(screen.getByRole("link", { name: "Quest Board" }));

    expect(await screen.findByText("Dashboard")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sessions" })).not.toBeInTheDocument();
  });

  it("keeps the user cluster it has always had", async () => {
    renderNav("/dashboard");

    expect(screen.getByText("Rhea")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Profile" })).toHaveAttribute(
      "href",
      "/profile",
    );
    expect(screen.getByRole("link", { name: "Sign out" })).toHaveAttribute(
      "href",
      "/auth/logout",
    );
    await waitFor(() => expect(campaignsApi.fetchCampaigns).toHaveBeenCalled());
  });
});
