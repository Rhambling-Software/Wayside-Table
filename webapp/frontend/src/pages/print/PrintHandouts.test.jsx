import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import PrintHandouts from "./PrintHandouts.jsx";
import { fetchPrintHandouts } from "../../api/handouts.js";

vi.mock("../../api/handouts.js", () => ({ fetchPrintHandouts: vi.fn() }));

const DATA = {
  campaign_name: "The Amberwake Accord",
  session_number: 14,
  session_title: "The coast road",
  handouts: [
    { id: "r1", kind: "handout", title: "Surveyor’s Warrant", player_text: "By order of the Tidewatch Company." },
    { id: "r2", kind: "stat_block", title: "The Gull", player_text: "AC 12" },
  ],
};

const show = (url = "/sessions/s1/print") =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/sessions/:id/print" element={<PrintHandouts />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  window.print = vi.fn();
  fetchPrintHandouts.mockReset();
});

it("draws a page per handout with the foot line and prints once", async () => {
  fetchPrintHandouts.mockResolvedValue(DATA);
  show("/sessions/s1/print?reveal=r1&reveal=r2");
  expect(await screen.findByRole("heading", { name: "Surveyor’s Warrant" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "The Gull" })).toBeInTheDocument();
  expect(screen.getByText("Stat block")).toBeInTheDocument();
  expect(screen.getAllByText("The Amberwake Accord · Session 14")).toHaveLength(2);
  expect(fetchPrintHandouts).toHaveBeenCalledWith("s1", { reveal: ["r1", "r2"], card: null });
  await waitFor(() => expect(window.print).toHaveBeenCalledTimes(1));
});

it("passes a card through", async () => {
  fetchPrintHandouts.mockResolvedValue({ ...DATA, handouts: [DATA.handouts[0]] });
  show("/sessions/s1/print?card=c9");
  await screen.findByRole("heading", { name: "Surveyor’s Warrant" });
  expect(fetchPrintHandouts).toHaveBeenCalledWith("s1", { reveal: [], card: "c9" });
});

it("says why when the server won't", async () => {
  fetchPrintHandouts.mockRejectedValue(new Error("There’s nothing for the players to see on this card yet."));
  show("/sessions/s1/print?card=c9");
  expect(await screen.findByText("There’s nothing for the players to see on this card yet.")).toBeInTheDocument();
  expect(window.print).not.toHaveBeenCalled();
});
