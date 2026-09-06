import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TitleSuggestions from "./TitleSuggestions.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  fetchSessionTitleSuggestions: vi.fn(),
  regenerateSessionTitleSuggestions: vi.fn(),
}));

function buildSuggestions(overrides = []) {
  return {
    suggestions: overrides.length
      ? overrides
      : [
          { title: "The Shattered Crown", description: "A tense throne-room confrontation." },
          { title: "Echoes in the Deep", description: "The party delves further underground." },
        ],
    generated_at: "2026-07-01T00:00:00Z",
  };
}

describe("TitleSuggestions", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders nothing for a non-GM when there are no suggestions", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [], generated_at: null });
    const { container } = render(
      <TitleSuggestions campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />
    );

    await waitFor(() => expect(campaignsApi.fetchSessionTitleSuggestions).toHaveBeenCalled());
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });

  it("renders chips from suggestions for a non-GM member", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue(buildSuggestions());
    render(<TitleSuggestions campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />);

    expect(await screen.findByText("The Shattered Crown")).toBeInTheDocument();
    expect(screen.getByText("Echoes in the Deep")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Regenerate/ })).not.toBeInTheDocument();
  });

  it("fills the title when a chip is clicked", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue(buildSuggestions());
    const onSelect = vi.fn();
    render(<TitleSuggestions campaignId="campaign-1" isGm={false} onSelect={onSelect} />);

    const chip = await screen.findByText("The Shattered Crown");
    await user.click(chip);

    expect(onSelect).toHaveBeenCalledWith("The Shattered Crown");
  });

  it("shows a regenerate control for a GM but not a non-GM", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue(buildSuggestions());
    render(<TitleSuggestions campaignId="campaign-1" isGm={true} onSelect={vi.fn()} />);

    expect(await screen.findByText("The Shattered Crown")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Regenerate/ })).toBeInTheDocument();
  });

  it("shows a generating hint after a GM triggers regeneration, without blocking", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue(buildSuggestions());
    campaignsApi.regenerateSessionTitleSuggestions.mockResolvedValue({ detail: "queued" });
    render(<TitleSuggestions campaignId="campaign-1" isGm={true} onSelect={vi.fn()} />);

    await screen.findByText("The Shattered Crown");
    await user.click(screen.getByRole("button", { name: /Regenerate/ }));

    expect(campaignsApi.regenerateSessionTitleSuggestions).toHaveBeenCalledWith("campaign-1");
    expect(await screen.findByText(/Generating… check back in a moment\./)).toBeInTheDocument();
    // Chips from before are still shown — regeneration doesn't clear/block the UI.
    expect(screen.getByText("The Shattered Crown")).toBeInTheDocument();
  });

  it("manually refreshes suggestions after regeneration via the Refresh link", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValueOnce(buildSuggestions());
    campaignsApi.regenerateSessionTitleSuggestions.mockResolvedValue({ detail: "queued" });
    render(<TitleSuggestions campaignId="campaign-1" isGm={true} onSelect={vi.fn()} />);

    await screen.findByText("The Shattered Crown");
    await user.click(screen.getByRole("button", { name: /Regenerate/ }));
    await screen.findByText(/Generating… check back in a moment\./);

    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValueOnce(
      buildSuggestions([{ title: "A Fresh Dawn", description: "New title." }])
    );
    await user.click(screen.getByRole("button", { name: "Refresh" }));

    expect(await screen.findByText("A Fresh Dawn")).toBeInTheDocument();
  });

  it("still shows the regenerate affordance for a GM with no suggestions yet", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [], generated_at: null });
    render(<TitleSuggestions campaignId="campaign-1" isGm={true} onSelect={vi.fn()} />);

    expect(await screen.findByRole("button", { name: /Regenerate/ })).toBeInTheDocument();
  });

  // #377 — a failed read used to look exactly like "this campaign has none".
  it("says the suggestions could not be read, rather than showing none", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockRejectedValue(new Error("boom"));
    render(<TitleSuggestions campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't load title suggestions.",
    );
  });

  it("re-reads them from the retry and clears the note", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockRejectedValueOnce(new Error("boom"));
    render(<TitleSuggestions campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />);
    await screen.findByRole("alert");

    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValueOnce(buildSuggestions());
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("The Shattered Crown")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
