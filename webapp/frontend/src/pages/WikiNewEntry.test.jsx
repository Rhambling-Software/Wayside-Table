/**
 * WikiNewEntry — the link-suggestion helper on the new-article form.
 *
 * "Check for link suggestions" is a button whose commonest successful answer
 * is an empty list, and an empty list used to render as no change at all —
 * which is exactly what a dead button looks like (#377).
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import WikiNewEntry from "./WikiNewEntry.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useParams: () => ({ id: "campaign-1" }),
    useNavigate: () => vi.fn(),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "user-1", display_name: "GM" } }),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchMilestones: vi.fn(),
  createLoreEntry: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
}));

async function renderForm(entries = []) {
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchMembers.mockResolvedValue([
    { user_id: "user-1", role: "gm", display_name: "GM" },
  ]);
  campaignsApi.fetchLoreEntries.mockResolvedValue(entries);
  campaignsApi.fetchMilestones.mockResolvedValue([]);
  sessionsApi.fetchSessions.mockResolvedValue([]);

  render(
    <MemoryRouter>
      <WikiNewEntry />
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { name: "New wiki article" });
}

describe("WikiNewEntry — checking for link suggestions (#377)", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("says so when a check finds nothing", async () => {
    await renderForm();

    await userEvent.type(
      screen.getByPlaceholderText("Describe this entry…"),
      "Nothing here links anywhere.",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Check for link suggestions" }),
    );

    expect(await screen.findByText("No link suggestions found.")).toBeInTheDocument();
  });

  it("shows the suggestions themselves when there are any", async () => {
    await renderForm([
      { id: "entry-2", entry_type: "settlement", title: "Blackwake", aliases: [] },
    ]);

    await userEvent.type(
      screen.getByPlaceholderText("Describe this entry…"),
      "She grew up in Blackwake.",
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Check for link suggestions" }),
    );

    expect(await screen.findByText(/Link suggestions \(1\)/)).toBeInTheDocument();
    expect(screen.queryByText("No link suggestions found.")).not.toBeInTheDocument();
  });

  it("forgets a 'nothing found' answer once the body changes", async () => {
    await renderForm();

    const body = screen.getByPlaceholderText("Describe this entry…");
    await userEvent.type(body, "Nothing here links anywhere.");
    await userEvent.click(
      screen.getByRole("button", { name: "Check for link suggestions" }),
    );
    await screen.findByText("No link suggestions found.");

    await userEvent.type(body, " Still nothing.");

    expect(screen.queryByText("No link suggestions found.")).not.toBeInTheDocument();
  });

  // #382 — the block was a bare sentence on an empty page with nowhere to go.
  it("tells a player why they cannot add an article, and where to go", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "someone-else", role: "gm", display_name: "GM" },
      { user_id: "user-1", role: "player", display_name: "Player" },
    ]);
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
    campaignsApi.fetchMilestones.mockResolvedValue([]);
    sessionsApi.fetchSessions.mockResolvedValue([]);

    render(
      <MemoryRouter>
        <WikiNewEntry />
      </MemoryRouter>,
    );

    expect(
      await screen.findByText("Only the GM can add a new wiki article."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the wiki" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki",
    );
    expect(screen.getByRole("link", { name: "Back to dashboard" })).toBeInTheDocument();
  });
});
