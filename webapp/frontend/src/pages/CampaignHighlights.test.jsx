import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import CampaignHighlights from "./CampaignHighlights.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as highlightsApi from "../api/highlights.js";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useParams: () => ({ id: "campaign-1" }),
  };
});

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
}));

vi.mock("../api/highlights.js", () => ({
  fetchCampaignQuotes: vi.fn(),
}));

function buildQuote(overrides = {}) {
  return {
    id: "quote-1",
    session_id: "session-1",
    session_title: "The Sunken Crypt",
    speaker: "Rogue",
    text: "I roll to disbelieve.",
    timestamp_ref: "1:02:03",
    created_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

async function renderPage(quotes = []) {
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  highlightsApi.fetchCampaignQuotes.mockResolvedValue(quotes);

  render(
    <MemoryRouter>
      <CampaignHighlights />
    </MemoryRouter>
  );

  await screen.findByText("Quote Board");
}

describe("CampaignHighlights", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows an empty state when there are no approved quotes yet", async () => {
    await renderPage([]);

    expect(await screen.findByText("No approved quotes yet.")).toBeInTheDocument();
  });

  it("renders approved quotes with speaker and a link to the session", async () => {
    await renderPage([buildQuote()]);

    const item = (await screen.findByText(/I roll to disbelieve\./)).closest("li");
    expect(within(item).getByText(/Rogue/)).toBeInTheDocument();
    const link = within(item).getByRole("link", { name: "The Sunken Crypt" });
    expect(link).toHaveAttribute("href", "/sessions/session-1");
  });

  it("fetches unfiltered quotes on initial load", async () => {
    await renderPage([buildQuote()]);

    expect(highlightsApi.fetchCampaignQuotes).toHaveBeenCalledWith(
      "campaign-1",
      { speaker: undefined },
      expect.objectContaining({ signal: expect.anything() })
    );
  });

  it("re-queries with the selected speaker filter", async () => {
    const user = userEvent.setup();
    highlightsApi.fetchCampaignQuotes
      .mockResolvedValueOnce([buildQuote(), buildQuote({ id: "quote-2", speaker: "Bard", text: "A tale begins." })])
      .mockResolvedValueOnce([buildQuote({ id: "quote-2", speaker: "Bard", text: "A song of victory." })]);

    await renderPage();

    await screen.findByText(/I roll to disbelieve\./);

    await user.selectOptions(screen.getByLabelText("Speaker"), "Bard");

    expect(await screen.findByText(/A song of victory\./)).toBeInTheDocument();
    expect(highlightsApi.fetchCampaignQuotes).toHaveBeenLastCalledWith(
      "campaign-1",
      { speaker: "Bard" },
      expect.objectContaining({ signal: expect.anything() })
    );
  });
});
