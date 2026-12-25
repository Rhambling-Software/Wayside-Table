/** Sweeping the shelf: where the keyboard is once a card's buttons go (#1735). */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SweepPanel } from "./SweepPanel.jsx";
import * as api from "../../api/shelf.js";

vi.mock("../../api/shelf.js", () => ({
  deleteShelfCard: vi.fn(),
  pinShelfCard: vi.fn(),
  promoteShelfCard: vi.fn(),
  restoreShelfCard: vi.fn(),
}));

const note = (id, title) => ({ id, card_kind: "note", snapshot: { kind: "note", title, summary: "" } });
const CARDS = [note("c-1", "Surveyor’s warrant"), note("c-2", "The ferryman’s letter")];

const open = () => {
  render(
    <SweepPanel cards={CARDS} sessionId="s-14" campaignId="camp-1" next={null} routed={(href) => ({ href })} setCards={() => {}} onClose={() => {}} />,
  );
  return screen.getByText("Surveyor’s warrant").closest("li");
};

beforeEach(() => vi.resetAllMocks());

it("goes to Undo once a card is discarded", async () => {
  api.deleteShelfCard.mockResolvedValue(null);
  const row = open();
  await userEvent.click(within(row).getByRole("button", { name: "Discard it" }));
  await waitFor(() => expect(within(row).getByRole("button", { name: "Undo" })).toHaveFocus());
});

it("goes to the draft's link once a card is kept", async () => {
  api.promoteShelfCard.mockResolvedValue({ entry_id: "e-1" });
  const row = open();
  await userEvent.click(within(row).getByRole("button", { name: "Keep in the wiki" }));
  await waitFor(() => expect(within(row).getByRole("link", { name: "Review it" })).toHaveFocus());
});

it("stays on the row when there is nothing left on it to press", async () => {
  api.pinShelfCard.mockResolvedValue(CARDS[0]);
  const row = open();
  await userEvent.click(within(row).getByRole("button", { name: "Carry to the next session" }));
  await waitFor(() => expect(row).toHaveFocus());
  expect(row).toHaveTextContent("Carried to the next session");
});
