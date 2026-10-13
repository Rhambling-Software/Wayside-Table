/**
 * The preview beside the table (D53, IS-380, IS-177): a Find hit that is not
 * yet a card draws its whole face and adds itself only when spotlit, shown or
 * asked to; one already on the shelf draws its own snapshot with nothing to
 * fetch.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Preview } from "./Preview.jsx";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { fetchReferenceEntry } from "../../api/contentPacks.js";
import { addShelfCard } from "../../api/shelf.js";

vi.mock("../../api/campaigns.js", () => ({ fetchLoreEntry: vi.fn() }));
vi.mock("../../api/contentPacks.js", () => ({ fetchReferenceEntry: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({ addShelfCard: vi.fn() }));

const ADDER_CARD = {
  id: "c-adder",
  lore_entry_id: "entry-adder",
  snapshot: {
    kind: "lore",
    entry_type: "creature",
    title: "Blackfen adder",
    summary: "A small amphibious snake.",
    stats: { values: { ac: 19 }, visibility: "gm" },
  },
};

/** `GET /campaigns/{id}/lore/{entry}` answers with the article view's shape. */
const article = (entry) => ({ entry, relationships: [], sessions: [] });

function renderPreview(props = {}) {
  const onAdded = vi.fn();
  const onStage = vi.fn();
  const onShowTable = vi.fn();
  const onClose = vi.fn();
  render(
    <Preview
      target={{ kind: "wiki", id: "entry-adder" }}
      cards={[]}
      campaignId="camp1"
      sessionId="s-14"
      sceneId={null}
      statLabel={() => null}
      onAdded={onAdded}
      onStage={onStage}
      onShowTable={onShowTable}
      onClose={onClose}
      {...props}
    />,
  );
  return { onAdded, onStage, onShowTable, onClose };
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("Preview", () => {
  it("draws an already-added card's own snapshot, with nothing to fetch", () => {
    renderPreview({ target: { kind: "wiki", id: "entry-adder" }, cards: [ADDER_CARD] });
    expect(screen.getByText("Blackfen adder")).toBeInTheDocument();
    expect(screen.getByText("On the shelf")).toBeInTheDocument();
    expect(fetchLoreEntry).not.toHaveBeenCalled();
  });

  it("fetches and draws a wiki entry not yet on the shelf, with Add to the shelf", async () => {
    fetchLoreEntry.mockResolvedValue(
      article({
        entry_type: "creature",
        title: "Blackfen adder",
        summary: "A small amphibious snake.",
        pronouns: null,
        stats: null,
      }),
    );
    renderPreview();
    expect(await screen.findByText("Blackfen adder")).toBeInTheDocument();
    // The article view's read: the entry, not its wrapper (J4 found "Untitled").
    expect(screen.getByText("A small amphibious snake.")).toBeInTheDocument();
    expect(fetchLoreEntry).toHaveBeenCalledWith("camp1", "entry-adder");
    expect(screen.getByRole("button", { name: /Add to the shelf/ })).toBeInTheDocument();
    expect(screen.queryByText("On the shelf")).not.toBeInTheDocument();
  });

  it("fetches a rules entry from the reference endpoint", async () => {
    fetchReferenceEntry.mockResolvedValue({
      name: "Marsh viper",
      kind: "creature",
      summary: "A patient ambush snake.",
      level: 2,
      traits: [],
      stats: null,
    });
    renderPreview({ target: { kind: "rule", id: "ref-viper" } });
    expect(await screen.findByText("Marsh viper")).toBeInTheDocument();
    expect(fetchReferenceEntry).toHaveBeenCalledWith("ref-viper", { campaignId: "camp1" });
    expect(screen.getByRole("region", { name: "From the rules" })).toBeInTheDocument();
  });

  it("adds it, filed into the scene being shown (D130), and says so", async () => {
    fetchLoreEntry.mockResolvedValue(article({ entry_type: "creature", title: "Blackfen adder", summary: "" }));
    addShelfCard.mockResolvedValue(ADDER_CARD);
    const { onAdded } = renderPreview({ sceneId: "sc-ferry" });
    await userEvent.click(await screen.findByRole("button", { name: /Add to the shelf/ }));
    expect(addShelfCard).toHaveBeenCalledWith("s-14", {
      card_kind: "lore",
      lore_entry_id: "entry-adder",
      scene_id: "sc-ferry",
    });
    expect(onAdded).toHaveBeenCalledWith(ADDER_CARD);
  });

  it("Spotlights straight from the preview, adding it first", async () => {
    fetchLoreEntry.mockResolvedValue(article({ entry_type: "creature", title: "Blackfen adder", summary: "" }));
    addShelfCard.mockResolvedValue(ADDER_CARD);
    const { onStage } = renderPreview();
    await userEvent.click(await screen.findByRole("button", { name: "Spotlight" }));
    await waitFor(() => expect(onStage).toHaveBeenCalledWith("c-adder"));
  });

  it("Shows the table straight from the preview, adding it first", async () => {
    fetchLoreEntry.mockResolvedValue(article({ entry_type: "creature", title: "Blackfen adder", summary: "" }));
    addShelfCard.mockResolvedValue(ADDER_CARD);
    const { onShowTable } = renderPreview();
    await userEvent.click(await screen.findByRole("button", { name: "Show the table" }));
    await waitFor(() => expect(onShowTable).toHaveBeenCalledWith(ADDER_CARD));
  });

  it("does not add it again to Spotlight or Show what is already a card", async () => {
    const { onStage } = renderPreview({ cards: [ADDER_CARD] });
    await userEvent.click(screen.getByRole("button", { name: "Spotlight" }));
    expect(addShelfCard).not.toHaveBeenCalled();
    expect(onStage).toHaveBeenCalledWith("c-adder");
  });

  it("says an add that failed did not happen, and stays offered", async () => {
    fetchLoreEntry.mockResolvedValue(article({ entry_type: "creature", title: "Blackfen adder", summary: "" }));
    addShelfCard.mockRejectedValue(new Error("boom"));
    renderPreview();
    await userEvent.click(await screen.findByRole("button", { name: /Add to the shelf/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not added/);
    expect(screen.getByRole("button", { name: /Add to the shelf/ })).toBeInTheDocument();
  });

  it("says a rule that could not load, with Try again", async () => {
    fetchReferenceEntry.mockRejectedValueOnce(new Error("boom"));
    renderPreview({ target: { kind: "rule", id: "ref-viper" } });
    expect(await screen.findByText("This would not load")).toBeInTheDocument();
    fetchReferenceEntry.mockResolvedValueOnce({ name: "Marsh viper", kind: "creature", summary: "", traits: [] });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Marsh viper")).toBeInTheDocument();
  });

  it("says a rule already on the shelf gives players only what you write (IS-177)", () => {
    renderPreview({
      target: { kind: "rule", id: "ref-viper" },
      cards: [{ id: "c-viper", reference_entry_id: "ref-viper", snapshot: { kind: "rule", title: "Marsh viper", entry_kind: "creature", summary: "" } }],
    });
    expect(screen.getByText(/Players see only its name and what you write/)).toBeInTheDocument();
  });

  describe("coming into view (#1020)", () => {
    let scroll;
    beforeEach(() => {
      scroll = vi.fn();
      Element.prototype.scrollIntoView = scroll;
    });
    afterEach(() => {
      delete Element.prototype.scrollIntoView;
    });

    it("is brought into view once when it opens with a card's own snapshot, and not again on a later render", async () => {
      addShelfCard.mockResolvedValue(ADDER_CARD);
      const { onStage } = renderPreview({ cards: [ADDER_CARD] });
      expect(scroll).toHaveBeenCalledTimes(1);
      // Instant, and only as far as it must go (D237).
      expect(scroll).toHaveBeenCalledWith({ block: "nearest", behavior: "instant" });
      expect(scroll.mock.contexts[0]).toBe(screen.getByRole("region", { name: "From the wiki" }));
      // Pressing a button inside re-renders the panel (busy, then not): the
      // page does not move for it.
      await userEvent.click(screen.getByRole("button", { name: "Spotlight" }));
      await waitFor(() => expect(onStage).toHaveBeenCalled());
      expect(scroll).toHaveBeenCalledTimes(1);
    });

    it("is brought into view again when a fetched entry arrives and the panel has grown, and then no more", async () => {
      fetchLoreEntry.mockResolvedValue(article({ entry_type: "creature", title: "Blackfen adder", summary: "A snake." }));
      addShelfCard.mockRejectedValue(new Error("boom"));
      renderPreview();
      // Open, still loading.
      expect(scroll).toHaveBeenCalledTimes(1);
      expect(await screen.findByText("Blackfen adder")).toBeInTheDocument();
      // Drawn: its actions are now where the bottom of the panel is. The
      // text is there at commit and the scroll comes from a passive effect
      // after it, so wait for the call itself (#1039).
      await waitFor(() => expect(scroll).toHaveBeenCalledTimes(2));
      await userEvent.click(screen.getByRole("button", { name: /Add to the shelf/ }));
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(scroll).toHaveBeenCalledTimes(2);
    });
  });

  it("closes on the head's Close button", async () => {
    const { onClose } = renderPreview({ cards: [ADDER_CARD] });
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });
});
