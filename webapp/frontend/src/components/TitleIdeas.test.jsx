/**
 * The session form's title ideas (CAMP-3: `CA-125`–`CA-128`, `SE-012`).
 *
 * The drawing gives the four states different shapes, and the differences are
 * what this file is about: asking keeps the chips, being generated drops them,
 * a failed ask keeps them and says they are still the ideas you had, and a
 * failed *read* is the shared failure pattern with a way to try again (#377).
 *
 * The fiction is the prototype's: the ideas come from The Amberwake Accord's
 * last recap.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TitleIdeas, { IDEAS_HINT } from "./TitleIdeas.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  fetchSessionTitleSuggestions: vi.fn(),
  regenerateSessionTitleSuggestions: vi.fn(),
}));

const IDEAS = [
  { title: "The Coast Road", description: "The fog road north, and a bell somewhere ahead of them." },
  { title: "What the Surveyors Want", description: "The Tidewatch wants its ledger back." },
  { title: "Ninety Miles of Fog", description: null },
];

function setup({ suggestions = IDEAS, isGm = true, onSelect = vi.fn() } = {}) {
  campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions });
  render(<TitleIdeas campaignId="campaign-1" isGm={isGm} onSelect={onSelect} />);
  return onSelect;
}

afterEach(() => {
  vi.clearAllMocks();
});

/* ── Ideas ready (`CA-125`, `CA-126`) ─────────────────────────────────────── */

describe("TitleIdeas · ideas ready", () => {
  it("offers each one as a chip, and says where they came from", async () => {
    setup();

    expect(await screen.findByRole("button", { name: "The Coast Road" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "What the Surveyors Want" })).toBeInTheDocument();
    expect(screen.getByText(IDEAS_HINT)).toBeInTheDocument();
    // No session number: the product has none (#760).
    expect(IDEAS_HINT).not.toMatch(/\d/);
  });

  it("fills the title in, and the description with it, when one is picked", async () => {
    const user = userEvent.setup();
    const onSelect = setup();

    await user.click(await screen.findByRole("button", { name: "The Coast Road" }));

    expect(onSelect).toHaveBeenCalledWith(
      "The Coast Road",
      "The fog road north, and a bell somewhere ahead of them.",
    );
  });

  it("says what an idea would be about, on hover and on focus (CA-126)", async () => {
    const user = userEvent.setup();
    setup();

    const chip = await screen.findByRole("button", { name: "The Coast Road" });
    await user.hover(chip);

    expect(
      screen.getByText(/The fog road north, and a bell somewhere ahead of them\./, {
        selector: ".tipbub",
      }),
    ).toBeInTheDocument();

    await user.unhover(chip);
    await waitFor(() => expect(document.querySelector(".tipbub")).toBeNull());
  });

  it("says the same sentence to a screen reader, which has no hover", async () => {
    setup();

    const chip = await screen.findByRole("button", { name: "The Coast Road" });
    expect(chip).toHaveAccessibleDescription(
      "The fog road north, and a bell somewhere ahead of them.",
    );
    // An idea with nothing to say about it describes nothing.
    expect(screen.getByRole("button", { name: "Ninety Miles of Fog" })).not.toHaveAttribute(
      "aria-describedby",
    );
  });

  it("draws nothing for a player with no ideas to look at", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [] });
    const { container } = render(<TitleIdeas campaignId="campaign-1" isGm={false} />);

    await waitFor(() => expect(campaignsApi.fetchSessionTitleSuggestions).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps asking for new ones to the GM", async () => {
    setup({ isGm: false });

    await screen.findByRole("button", { name: "The Coast Road" });
    expect(screen.queryByRole("button", { name: /Regenerate/ })).not.toBeInTheDocument();
  });
});

/* ── Asking for new ones (`CA-128`) ───────────────────────────────────────── */

describe("TitleIdeas · asking for new ones", () => {
  it("keeps the chips while the ask is in flight, because nothing has changed yet", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    campaignsApi.regenerateSessionTitleSuggestions.mockImplementation(
      () => new Promise((r) => { release = r; }),
    );

    await user.click(await screen.findByRole("button", { name: /Regenerate/ }));

    expect(await screen.findByRole("button", { name: /Requesting…/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "The Coast Road" })).toBeInTheDocument();
    release({});
  });

  it("drops them once the ask lands, and says to come back", async () => {
    const user = userEvent.setup();
    setup();
    campaignsApi.regenerateSessionTitleSuggestions.mockResolvedValue({});

    await user.click(await screen.findByRole("button", { name: /Regenerate/ }));

    expect(await screen.findByText(/Generating title ideas\. Check back in a moment\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "The Coast Road" })).not.toBeInTheDocument();
  });

  it("fetches the new set when Refresh is pressed", async () => {
    const user = userEvent.setup();
    setup();
    campaignsApi.regenerateSessionTitleSuggestions.mockResolvedValue({});

    await user.click(await screen.findByRole("button", { name: /Regenerate/ }));
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({
      suggestions: [{ title: "A Bell, Slowly Rung", description: null }],
    });
    await user.click(await screen.findByRole("button", { name: "Refresh" }));

    expect(await screen.findByRole("button", { name: "A Bell, Slowly Rung" })).toBeInTheDocument();
  });

  it("keeps the old ideas when the ask failed, and says they are the old ones", async () => {
    const user = userEvent.setup();
    setup();
    campaignsApi.regenerateSessionTitleSuggestions.mockRejectedValue(new Error("model is down"));

    await user.click(await screen.findByRole("button", { name: /Regenerate/ }));

    expect(
      await screen.findByText("Wayside Table didn’t answer, so it didn’t ask for title ideas. These are the earlier ideas."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "The Coast Road" })).toBeInTheDocument();
    expect(screen.queryByText(IDEAS_HINT)).not.toBeInTheDocument();
  });
});

/* ── The read that failed (`CA-127`) ──────────────────────────────────────── */

describe("TitleIdeas · the LLM is not answering", () => {
  it("says so, with a way to try again — which is not the same as having none", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockRejectedValue(new Error("network down"));
    render(<TitleIdeas campaignId="campaign-1" isGm onSelect={vi.fn()} />);

    expect(await screen.findByText(/Wayside Table couldn’t fetch title ideas\./)).toBeInTheDocument();

    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: IDEAS });
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByRole("button", { name: "The Coast Road" })).toBeInTheDocument();
  });

  it("is a state a player sees too, because a player reads the chips", async () => {
    campaignsApi.fetchSessionTitleSuggestions.mockRejectedValue(new Error("network down"));
    render(<TitleIdeas campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />);

    expect(await screen.findByText(/Wayside Table couldn’t fetch title ideas\./)).toBeInTheDocument();
  });
});

describe("TitleIdeas · by keyboard and by ear (#1686)", () => {
  const box = () => screen.getByRole("group", { name: "Title ideas" });

  it("keeps the focus when Try again takes itself away, and reads out what came", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchSessionTitleSuggestions.mockRejectedValueOnce(new Error("no"));
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [] });
    render(<TitleIdeas campaignId="campaign-1" isGm={false} onSelect={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: "Try again" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("No title ideas yet."));
    expect(box()).toHaveFocus();
  });

  it("says the ask landed in a region that was there before it", async () => {
    const user = userEvent.setup();
    campaignsApi.regenerateSessionTitleSuggestions.mockResolvedValue(undefined);
    setup();
    await screen.findByRole("button", { name: "The Coast Road" });
    const region = screen.getByRole("status");
    expect(region).toHaveTextContent("");

    await user.click(screen.getByRole("button", { name: /Regenerate/ }));

    await waitFor(() => expect(region).toHaveTextContent("Generating title ideas. Check back in a moment."));
    expect(region).toBeInTheDocument();
    expect(box()).toHaveFocus();
  });
});
