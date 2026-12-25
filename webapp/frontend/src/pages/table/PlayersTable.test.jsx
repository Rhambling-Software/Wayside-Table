/** What arrives on a player's table is said, not only drawn (#1735). */

import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { PlayersTable } from "./PlayersTable.jsx";
import * as shelf from "../../api/shelf.js";

vi.mock("../../api/shelf.js", () => ({ fetchSessionReveals: vi.fn(), fetchShelfColdOpen: vi.fn(async () => null) }));
vi.mock("../../api/turns.js", async (actual) => ({ ...(await actual()), fetchTurns: vi.fn(async () => ({ active: false })) }));
vi.mock("../../api/safety.js", () => ({ sendToTheGms: vi.fn() }));

const WARRANT = { id: "r-1", kind: "handout", title: "Surveyor’s warrant", player_text: "Signed.", revealed_at: "2026-09-22T01:00:00Z" };
const LETTER = { id: "r-2", kind: "handout", title: "The ferryman’s letter", player_text: "Sealed.", revealed_at: "2026-09-22T01:05:00Z" };

afterEach(() => vi.useRealTimers());

it("says what has just been shown, and nothing about what was already there", async () => {
  vi.useFakeTimers();
  shelf.fetchSessionReveals.mockResolvedValue([WARRANT]);
  render(
    <MemoryRouter>
      <PlayersTable
        session={{ id: "s-14", campaign_id: "camp-1", number: 14, status: "in_progress" }}
        name="Session 14"
        live
        routed={(href) => ({ href })}
      />
    </MemoryRouter>,
  );
  await act(async () => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("Surveyor’s warrant")).toBeInTheDocument();
  const said = () => screen.getAllByRole("status").map((e) => e.textContent).join("|");
  expect(said()).not.toContain("Shown to the table");
  shelf.fetchSessionReveals.mockResolvedValue([LETTER, WARRANT]);
  await act(async () => vi.advanceTimersByTimeAsync(60000));
  expect(said()).toContain("Shown to the table: The ferryman’s letter");
  expect(said()).not.toContain("warrant");
});

it("doesn't poll a hidden tab", async () => {
  vi.useFakeTimers();
  shelf.fetchSessionReveals.mockResolvedValue([WARRANT]);
  render(
    <MemoryRouter>
      <PlayersTable
        session={{ id: "s-14", campaign_id: "camp-1", number: 14, status: "in_progress" }}
        name="Session 14"
        live
        routed={(href) => ({ href })}
      />
    </MemoryRouter>,
  );
  await act(async () => vi.advanceTimersByTimeAsync(0));
  const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  const asked = shelf.fetchSessionReveals.mock.calls.length;
  await act(async () => vi.advanceTimersByTimeAsync(60000));
  expect(shelf.fetchSessionReveals).toHaveBeenCalledTimes(asked);
  hidden.mockRestore();
});
