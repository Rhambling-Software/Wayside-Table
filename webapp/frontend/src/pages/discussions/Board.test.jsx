/**
 * The board (CAMP-19), with the server stubbed: its rows, its filters as the
 * address, and T12(a)'s "the opening sentence only while it is empty".
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import Board, { BOARD_LEAD } from "./Board.jsx";
import { CAMPAIGN, GMS, MEMBERS, MINE, PRIYA, row } from "./testData.js";

const api = vi.hoisted(() => ({
  fetchThreads: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchMembers: vi.fn(),
  user: { id: "u-priya" },
}));
vi.mock("../../api/discussions.js", () => ({ fetchThreads: api.fetchThreads }));
vi.mock("../../api/campaigns.js", () => ({
  fetchCampaigns: api.fetchCampaigns,
  fetchMembers: api.fetchMembers,
}));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: api.user }) }));

function Where() {
  const { search } = useLocation();
  return <output data-testid="where">{search}</output>;
}

function renderBoard(path = `/campaigns/${CAMPAIGN}/discussions`) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route
          path="/campaigns/:id/discussions"
          element={
            <>
              <Board />
              <Where />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

const asPlayer = () => {
  api.user = { id: "u-priya" };
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
};
const asGm = () => {
  api.user = { id: "u-dana" };
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
};

beforeEach(() => {
  asPlayer();
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchThreads.mockResolvedValue({
    threads: [
      row({ unread: 2 }),
      row({
        id: "t2",
        kind: "discussion",
        state: "open",
        title: "Ossian’s debt: how much, and to whom?",
        started_by: { user_id: PRIYA.user_id, name: "Priya", is_gm: false },
        started_by_you: true,
        reply_count: 1,
        audience: MINE,
      }),
      row({
        id: "t3",
        kind: "rumour",
        state: "open",
        title: "Someone saw Quill at the assay office",
        reply_count: 1,
        about: { kind: "quest", id: "q1", label: "Where Sister Quill has been" },
      }),
    ],
    next_cursor: null,
  });
});

afterEach(() => vi.clearAllMocks());

describe("the rows", () => {
  it("says each thread's kind, who started it, its replies and what it is about", async () => {
    renderBoard();
    const title = await screen.findByRole("link", { name: "Did anyone actually keep the brass split-key?" });
    expect(title).toHaveAttribute("href", `/campaigns/${CAMPAIGN}/discussions/t1`);
    const first = title.closest("li");
    expect(within(first).getByText("Question")).toBeInTheDocument();
    expect(first).toHaveTextContent(/Marcus · .* · 2 replies/);
    // Unread is bold and says how many, in words.
    expect(first).toHaveClass("trow--new");
    expect(within(first).getByText("2 new")).toBeInTheDocument();

    const rumour = screen.getByRole("link", { name: "Someone saw Quill at the assay office" }).closest("li");
    expect(within(rumour).getByText("Rumour")).toBeInTheDocument();
    expect(rumour).toHaveTextContent("Where Sister Quill has been");
  });

  it("says who can see a narrow thread, and “You” for the reader's own", async () => {
    renderBoard();
    const mine = (await screen.findByRole("link", { name: "Ossian’s debt: how much, and to whom?" })).closest("li");
    expect(mine).toHaveTextContent(/^.*You · /);
    expect(within(mine).getByText("Just you and Dana")).toBeInTheDocument();
    // A table-wide thread wears no pill.
    const open = screen.getByRole("link", { name: "Did anyone actually keep the brass split-key?" }).closest("li");
    expect(open.querySelector(".audpill")).toBeNull();
  });

  it("does not open with the page's sentence once there are threads (T12(a))", async () => {
    renderBoard();
    await screen.findByRole("link", { name: "Did anyone actually keep the brass split-key?" });
    expect(screen.queryByText(BOARD_LEAD)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start a thread/ })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/discussions/new`,
    );
  });
});

describe("the filters", () => {
  it("are the address, and ask the server for that kind", async () => {
    const user = userEvent.setup();
    renderBoard();
    await screen.findByRole("link", { name: "Did anyone actually keep the brass split-key?" });
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Open questions" }));
    await waitFor(() =>
      expect(api.fetchThreads).toHaveBeenLastCalledWith(CAMPAIGN, { kind: "question", state: "open" }, expect.anything()),
    );
    expect(screen.getByTestId("where")).toHaveTextContent("?kind=question&state=open");
    expect(screen.getByRole("button", { name: "Open questions" })).toHaveAttribute("aria-pressed", "true");
  });

  it("takes a Needs you row's rumours still to decide as the Rumours filter", async () => {
    asGm();
    renderBoard(`/campaigns/${CAMPAIGN}/discussions?kind=rumour&state=open`);
    await waitFor(() =>
      expect(api.fetchThreads).toHaveBeenCalledWith(CAMPAIGN, { kind: "rumour", state: "open" }, expect.anything()),
    );
    expect(screen.getByRole("button", { name: "Rumours" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("nothing yet", () => {
  beforeEach(() => api.fetchThreads.mockResolvedValue({ threads: [], next_cursor: null }));

  it("tells a player who will see a first thread, naming the GM (T10(a))", async () => {
    renderBoard();
    expect(
      await screen.findByText(
        "Nothing yet. Ask Dana something — only the two of you will see it unless you say otherwise.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(BOARD_LEAD)).toBeInTheDocument();
  });

  it("names both GMs when there are two", async () => {
    api.fetchMembers.mockResolvedValue([...MEMBERS, { user_id: "u-odile", display_name: "Odile", role: "gm", characters: [] }]);
    renderBoard();
    expect(await screen.findByText(/Ask Dana and Odile something/)).toBeInTheDocument();
    expect(GMS).toHaveLength(1);
  });

  it("gives the GM the GM's line", async () => {
    asGm();
    renderBoard();
    expect(
      await screen.findByText("Nothing yet. Ask the table something, or start a rumour on a quest."),
    ).toBeInTheDocument();
  });

  it("says a filter found nothing without the page's sentence", async () => {
    renderBoard(`/campaigns/${CAMPAIGN}/discussions?kind=rumour`);
    expect(await screen.findByText("Nothing here yet.")).toBeInTheDocument();
    expect(screen.queryByText(BOARD_LEAD)).not.toBeInTheDocument();
  });
});

it("says the board did not load, with Try again", async () => {
  const user = userEvent.setup();
  api.fetchThreads.mockRejectedValueOnce(new Error("boom"));
  renderBoard();
  expect(await screen.findByRole("alert")).toHaveTextContent("The discussions could not be loaded");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "Did anyone actually keep the brass split-key?" })).toBeInTheDocument();
});
