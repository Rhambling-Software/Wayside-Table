import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import ShelfPalette from "./ShelfPalette.jsx";

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(() => Promise.resolve([])),
}));

const cards = [
  {
    id: "c1",
    snapshot: {
      kind: "generation",
      title: "Ravenshade",
      output: { name: "Ravenshade", occupation: "shopkeeper" },
    },
  },
  {
    id: "c2",
    snapshot: { kind: "lore", title: "Whispering Lantern", summary: "A supply store." },
  },
];

function renderPalette() {
  const onPickCard = vi.fn();
  const onClose = vi.fn();
  render(
    <MemoryRouter>
      <ShelfPalette
        cards={cards}
        campaignId="camp1"
        onPickCard={onPickCard}
        onClose={onClose}
      />
    </MemoryRouter>,
  );
  return { onPickCard, onClose };
}

describe("ShelfPalette", () => {
  it("lists all shelf cards when the query is empty", () => {
    renderPalette();
    expect(screen.getByText("Ravenshade")).toBeInTheDocument();
    expect(screen.getByText("Whispering Lantern")).toBeInTheDocument();
  });

  it("filters cards by the query", async () => {
    renderPalette();
    await userEvent.type(screen.getByRole("textbox"), "raven");
    expect(screen.getByText("Ravenshade")).toBeInTheDocument();
    expect(screen.queryByText("Whispering Lantern")).not.toBeInTheDocument();
  });

  it("stages a card and closes when a hit is clicked", async () => {
    const { onPickCard, onClose } = renderPalette();
    await userEvent.click(screen.getByText("Ravenshade"));
    expect(onPickCard).toHaveBeenCalledWith("c1");
    expect(onClose).toHaveBeenCalled();
  });

  it("stages the top match on Enter", async () => {
    const { onPickCard } = renderPalette();
    await userEvent.type(screen.getByRole("textbox"), "whisper{Enter}");
    expect(onPickCard).toHaveBeenCalledWith("c2");
  });
});
