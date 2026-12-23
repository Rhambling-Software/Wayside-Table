import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RevealModal } from "./RevealModal.jsx";
import * as shelfApi from "../../api/shelf.js";

vi.mock("../../api/shelf.js", () => ({ revealShelfCard: vi.fn() }));

const CARD = { id: "c-1", player_text: "Fog to the knee.", snapshot: { kind: "note", title: "The Coast Road" } };
const CAMPAIGN = { id: "camp-1", guild_id: null, notification_channel_id: null };

const open = (props = {}) =>
  render(
    <RevealModal card={CARD} sessionId="s-14" campaign={CAMPAIGN} onRevealed={vi.fn()} onFailed={vi.fn()} onClose={vi.fn()} {...props} />,
  );

describe("RevealModal's words", () => {
  const WIKI = {
    id: "c-2",
    player_text: null,
    default_player_text: "A noblewoman.",
    snapshot: { kind: "lore", title: "Lady Vex" },
  };
  const box = () => screen.getByRole("textbox", { name: "What they see" });
  const show = () => userEvent.click(screen.getByRole("button", { name: "Show to the table" }));

  beforeEach(() => shelfApi.revealShelfCard.mockReset().mockResolvedValue({ id: "r-1" }));

  it("opens with what the players would see, and lets the server read the page again", async () => {
    open({ card: WIKI });
    expect(box()).toHaveValue("A noblewoman.");
    await show();
    expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("s-14", "c-2", { playerText: null, targets: ["players"] });
  });

  it("sends the GM's own words", async () => {
    open({ card: WIKI });
    await userEvent.clear(box());
    await userEvent.type(box(), "A pale guest.");
    await show();
    expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("s-14", "c-2", {
      playerText: "A pale guest.",
      targets: ["players"],
    });
  });

  it("promises no default when the card has none", () => {
    open({ card: { ...WIKI, default_player_text: null } });
    expect(box()).toHaveValue("");
    expect(box()).not.toHaveAttribute("placeholder");
  });
});

describe("RevealModal and the shared screen", () => {
  it("offers The shared screen only while one is paired", () => {
    open();
    expect(screen.queryByRole("checkbox", { name: /The shared screen/ })).not.toBeInTheDocument();
  });

  it("offers it, ticked, once a screen is paired, and sends it as a target", async () => {
    shelfApi.revealShelfCard.mockResolvedValue({ id: "r-1" });
    open({ screenPaired: true });
    expect(screen.getByRole("checkbox", { name: /The shared screen/ })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Show to the table" }));
    expect(shelfApi.revealShelfCard).toHaveBeenCalledWith("s-14", "c-1", {
      playerText: "Fog to the knee.",
      targets: ["players", "screen"],
    });
  });
});
