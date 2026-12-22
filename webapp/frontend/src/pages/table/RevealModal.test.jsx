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
