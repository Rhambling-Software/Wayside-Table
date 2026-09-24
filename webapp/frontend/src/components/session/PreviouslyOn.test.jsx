/**
 * Previously on (#730; from This week): the two pages' cuts of one recap, and
 * the rules both keep. This week's own tests cover its variant in place.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PreviouslyOn, { closingOf, hasRecap, pageKey } from "./PreviouslyOn.jsx";
import * as shelfApi from "../../api/shelf.js";

vi.mock("../../api/shelf.js", () => ({ fetchShelfColdOpen: vi.fn() }));

const routed = (href) => ({ href, onClick: (e) => e.preventDefault() });

const COLD = {
  previously_on: {
    session_id: "s-13",
    number: 13,
    title: "The Drowned Halls",
    summary: "The road north.\n\nThe halls.\n\nThe ledger.",
    truncated: false,
  },
  open_loops: [],
  carried_count: 1,
};

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

it("falls back to the summary's last two paragraphs from an older server", () => {
  expect(closingOf(COLD.previously_on)).toEqual(["The halls.", "The ledger."]);
  expect(closingOf({ ...COLD.previously_on, closing_paragraphs: ["Whole."] })).toEqual(["Whole."]);
});

it("counts a failure as something to show, and a first session as nothing", () => {
  expect(hasRecap({ failed: true })).toBe(true);
  expect(hasRecap({ status: "done", result: COLD })).toBe(true);
  expect(hasRecap({ status: "done", result: { previously_on: null } })).toBe(false);
  expect(hasRecap({ status: "busy" })).toBe(false);
});

it("asks for itself when not handed a read, and says one card was carried", async () => {
  shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD);
  render(<PreviouslyOn variant="page" sessionId="s-14" me="u-dana" routed={routed} id="prev" />);
  expect(await screen.findByText("One card carried forward from last time.")).toBeInTheDocument();
  expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalledWith("s-14");
  expect(screen.getByRole("link", { name: "Read all of Session 13" })).toBeInTheDocument();
});

it("keeps a hidden recap hidden for that reader on that session only", async () => {
  shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD);
  localStorage.setItem(pageKey("s-14", "u-dana"), "1");
  render(<PreviouslyOn variant="page" sessionId="s-14" me="u-dana" routed={routed} id="prev" />);
  const show = await screen.findByRole("button", { name: "Show" });
  expect(show).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText("The ledger.")).not.toBeInTheDocument();
  await userEvent.click(show);
  expect(screen.getByText("The ledger.")).toBeInTheDocument();
  expect(localStorage.getItem(pageKey("s-14", "u-priya"))).toBeNull();
});
