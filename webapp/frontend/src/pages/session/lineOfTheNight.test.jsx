/**
 * The line of the night (#1191), as the GM's Review tab and everybody's Read
 * tab draw it: the GM's pick and move, voting open with my vote, closed with a
 * winner, a tie the GM must settle, and what a player never sees (the counts).
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ReadHighlights from "./ReadHighlights.jsx";
import ReviewHighlights from "./ReviewHighlights.jsx";
import { HIGHLIGHTS, MEMBERS } from "./testData.js";

const api = vi.hoisted(() => ({
  fetchLineOfTheNight: vi.fn(),
  pickLineOfTheNight: vi.fn(),
  voteLineOfTheNight: vi.fn(),
  withdrawLineOfTheNightVote: vi.fn(),
  closeLineOfTheNightVote: vi.fn(),
}));

vi.mock("../../api/highlights.js", () => ({
  ...api,
  createHighlight: vi.fn(),
  updateHighlight: vi.fn(),
  deleteHighlight: vi.fn(),
}));

const state = (over = {}) => ({
  mode: "gm",
  state: "gm",
  closes_at: null,
  closed_at: null,
  best_highlight_id: null,
  my_vote_highlight_id: null,
  can_vote: false,
  can_pick: false,
  needs_gm_pick: false,
  vote_counts: null,
  total_votes: null,
  ...over,
});

const done = (result) => ({ status: "done", result });
const review = (value, load = vi.fn()) => ({ status: "done", value, load });
const SESSION = { id: "s-13" };

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
});

describe("the GM, when the GM chooses", () => {
  it("marks one highlight, and marking another moves it", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ can_pick: true }));
    api.pickLineOfTheNight
      .mockResolvedValueOnce(state({ can_pick: true, best_highlight_id: "h-1" }))
      .mockResolvedValueOnce(state({ can_pick: true, best_highlight_id: "h-2" }));
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS)} />);

    const first = await screen.findByRole("button", { name: /^Make this the line of the night: “I'm not saying/ });
    expect(first).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(first);
    expect(api.pickLineOfTheNight).toHaveBeenLastCalledWith("s-13", "h-1");
    expect(await screen.findByRole("button", { name: /^This is the line of the night: “I'm not saying/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await userEvent.click(screen.getByRole("button", { name: /^Make this the line of the night: “The rope/ }));
    expect(api.pickLineOfTheNight).toHaveBeenLastCalledWith("s-13", "h-2");
    expect(await screen.findByRole("button", { name: /^This is the line of the night: “The rope/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Make this the line of the night: “I'm not saying/ })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("clears the mark by pressing it again", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ can_pick: true, best_highlight_id: "h-1" }));
    api.pickLineOfTheNight.mockResolvedValue(state({ can_pick: true }));
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS)} />);
    await userEvent.click(await screen.findByRole("button", { name: /^This is the line of the night/ }));
    expect(api.pickLineOfTheNight).toHaveBeenCalledWith("s-13", null);
  });

  it("lets the GM mark a draft before approving (#1530)", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ can_pick: true }));
    api.pickLineOfTheNight.mockResolvedValue(state({ can_pick: true, best_highlight_id: "h-1" }));
    const drafts = HIGHLIGHTS.map((h) => ({ ...h, approved: false }));
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(drafts)} />);
    await screen.findAllByText("Draft — publishes when the summary is approved");
    await userEvent.click(
      await screen.findByRole("button", { name: /^Make this the line of the night: “I'm not saying/ }),
    );
    expect(api.pickLineOfTheNight).toHaveBeenCalledWith("s-13", "h-1");
  });
});

describe("the GM, when the table votes", () => {
  it("says when voting closes, and closes it early", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(
      state({ mode: "vote", state: "open", closes_at: "2026-10-20T01:00:00Z", can_vote: true }),
    );
    api.closeLineOfTheNightVote.mockResolvedValue(
      state({
        mode: "vote",
        state: "closed",
        can_pick: true,
        best_highlight_id: "h-2",
        vote_counts: { "h-2": 2 },
        total_votes: 2,
      }),
    );
    const load = vi.fn();
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS, load)} />);
    expect(await screen.findByText(/Voting closes/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Make this the line of the night/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Close voting now" }));
    expect(api.closeLineOfTheNightVote).toHaveBeenCalledWith("s-13");
    expect(await screen.findByText("2 votes")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^This is the line of the night: “The rope/ })).toBeInTheDocument();
    expect(load).toHaveBeenCalled();
  });

  it("asks the GM to pick after a tie, and after no votes", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(
      state({
        mode: "vote",
        state: "closed",
        can_pick: true,
        needs_gm_pick: true,
        vote_counts: { "h-1": 1, "h-2": 1 },
        total_votes: 2,
      }),
    );
    const { unmount } = render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS)} />);
    expect(await screen.findByText(/It was a tie\. Pick the line of the night\./)).toBeInTheDocument();
    expect(screen.getAllByText("1 vote")).toHaveLength(2);
    expect(screen.getAllByRole("button", { name: /^Make this the line of the night/ })).toHaveLength(3);
    unmount();

    api.fetchLineOfTheNight.mockResolvedValue(
      state({ mode: "vote", state: "closed", can_pick: true, needs_gm_pick: true, vote_counts: {}, total_votes: 0 }),
    );
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS)} />);
    expect(await screen.findByText(/No one voted\. Pick the line of the night\./)).toBeInTheDocument();
  });

  it("waits for the approval", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ mode: "vote", state: "waiting" }));
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(HIGHLIGHTS)} />);
    expect(await screen.findByText(/opens when you approve the summary/)).toBeInTheDocument();
  });
});

describe("a player", () => {
  const open = (over = {}) =>
    state({ mode: "vote", state: "open", closes_at: "2026-10-20T01:00:00Z", can_vote: true, ...over });

  it("votes, sees which is theirs, changes it and withdraws it", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(open());
    api.voteLineOfTheNight
      .mockResolvedValueOnce(open({ my_vote_highlight_id: "h-1" }))
      .mockResolvedValueOnce(open({ my_vote_highlight_id: "h-2" }));
    api.withdrawLineOfTheNightVote.mockResolvedValue(open());
    render(<ReadHighlights read={done(HIGHLIGHTS)} sessionId="s-13" />);

    expect(await screen.findByText(/Vote for the line of the night · closes/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Vote for this line: “I'm not saying/ }));
    expect(api.voteLineOfTheNight).toHaveBeenLastCalledWith("s-13", "h-1");
    const mine = await screen.findByRole("button", { name: /^Your vote: “I'm not saying/ });
    expect(mine).toHaveAttribute("aria-pressed", "true");
    expect(screen.getAllByRole("button", { name: /^Vote for this line/ })).toHaveLength(2);

    await userEvent.click(screen.getByRole("button", { name: /^Vote for this line: “The rope/ }));
    expect(api.voteLineOfTheNight).toHaveBeenLastCalledWith("s-13", "h-2");
    await userEvent.click(await screen.findByRole("button", { name: /^Your vote: “The rope/ }));
    expect(api.withdrawLineOfTheNightVote).toHaveBeenCalledWith("s-13");
    expect(await screen.findAllByRole("button", { name: /^Vote for this line/ })).toHaveLength(3);
  });

  it("sees no counts and no winner while voting is open", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(open());
    render(<ReadHighlights read={done(HIGHLIGHTS)} sessionId="s-13" />);
    await screen.findByText(/Vote for the line of the night/);
    expect(screen.queryByText(/votes?$/)).not.toBeInTheDocument();
    expect(screen.queryByText("Line of the night")).not.toBeInTheDocument();
  });

  it("sees the winner first, marked, with its count, once it is closed", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(
      state({
        mode: "vote",
        state: "closed",
        best_highlight_id: "h-2",
        vote_counts: { "h-2": 3, "h-1": 1 },
        total_votes: 4,
      }),
    );
    const { container } = render(<ReadHighlights read={done(HIGHLIGHTS)} sessionId="s-13" />);
    expect(await screen.findByText("Line of the night")).toBeInTheDocument();
    const first = container.querySelector(".hl");
    expect(within(first).getByText(/The rope was my idea/)).toBeInTheDocument();
    expect(within(first).getByText("· 3 votes")).toBeInTheDocument();
    expect(screen.queryByText(/1 vote/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Vote for this line/ })).not.toBeInTheDocument();
  });

  it("says a single vote in the singular", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(
      state({ mode: "vote", state: "closed", best_highlight_id: "h-1", vote_counts: { "h-1": 1 }, total_votes: 1 }),
    );
    render(<ReadHighlights read={done(HIGHLIGHTS)} sessionId="s-13" />);
    expect(await screen.findByText("· 1 vote")).toBeInTheDocument();
  });

  it("sees the GM's choice marked, first, with no count", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ best_highlight_id: "h-3" }));
    const { container } = render(<ReadHighlights read={done(HIGHLIGHTS)} sessionId="s-13" />);
    expect(await screen.findByText("Line of the night")).toBeInTheDocument();
    expect(within(container.querySelector(".hl")).getByText(/The whole table went quiet/)).toBeInTheDocument();
  });
});

describe("drafts, when the table votes", () => {
  it("offers no mark on a draft: the table only votes on what it can see", async () => {
    api.fetchLineOfTheNight.mockResolvedValue(state({ mode: "vote", state: "closed", can_pick: true }));
    const drafts = HIGHLIGHTS.map((h) => ({ ...h, approved: false }));
    render(<ReviewHighlights session={SESSION} members={MEMBERS} read={review(drafts)} />);
    await screen.findAllByText("Draft — publishes when the summary is approved");
    expect(screen.queryByRole("button", { name: /line of the night/ })).not.toBeInTheDocument();
  });
});
