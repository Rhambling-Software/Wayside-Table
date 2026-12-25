/**
 * A vote, as the session page draws it (SESS-1, #730): answering, the GM's
 * slate, the empty vote, and who is in. The grid's and the list's own states
 * are `VoteGrid.test.jsx` and `VoteList.test.jsx`; this is the view with its
 * server.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage from "./SessionPage.jsx";
import { voteLead } from "./VoteView.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as availabilityApi from "../../api/availability.js";
import { ApiError } from "../../api/client.js";
import { slotName } from "./sessionText.js";
import { MEMBERS, MON, NOTES, SAT, SLOTS, SUN, VOTES, voteSession } from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  // Read by a played session only; here it only has to exist (#730).
  fetchAttendance: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  submitVote: vi.fn(),
  deleteVote: vi.fn(),
  addTimeslot: vi.fn(),
  removeTimeslot: vi.fn(),
  confirmSession: vi.fn(),
  cancelSession: vi.fn(),
  reopenForVoting: vi.fn(),
  updateSession: vi.fn(),
  fetchRsvps: vi.fn(),
  setMyRsvp: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  fetchReschedulePreview: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/availability.js", () => ({ fetchCampaignAvailability: vi.fn() }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s-14"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = (o = {}) => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm", ...o }));
};

/** The desktop grid, as against the phone's list drawn beside it. */
const grid = () => document.querySelector(".qb-vote__grid");
const list = () => document.querySelector(".qb-vote__list");
/** Wait for one of them to be drawn — `waitFor` only retries on a throw. */
const found = (which) =>
  waitFor(() => {
    const el = which();
    if (!el) throw new Error("not drawn yet");
    return el;
  });

beforeEach(() => {
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(voteSession());
  sessionsApi.fetchVotes.mockResolvedValue(VOTES);
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  availabilityApi.fetchCampaignAvailability.mockResolvedValue({ members: [] });
});

describe("the lead", () => {
  it("counts the people asked and those who have answered", () => {
    expect(voteLead({ slots: 4, asked: 5, answered: 4 })).toBe(
      "No time yet. 5 people need to answer, and 4 have.",
    );
    expect(voteLead({ slots: 4, asked: 5, answered: 0 })).toBe(
      "No time yet. 5 people need to answer, and nobody has yet.",
    );
    expect(voteLead({ slots: 4, asked: 5, answered: 5 })).toBe(
      "No time yet. 5 people need to answer, and all 5 have.",
    );
    expect(voteLead({ slots: 0, asked: 5, answered: 0 })).toBe(
      "No time yet, and nothing to vote on.",
    );
  });
});

describe("answering", () => {
  it("saves the next answer for the time pressed, and the cell says it", async () => {
    let land;
    sessionsApi.submitVote.mockReturnValue(new Promise((r) => (land = r)));
    renderPage();
    const cell = await within(await found(grid)).findByRole("button", {
      name: `Yes for ${slotName(MON)}`,
    });
    await userEvent.click(cell);

    expect(sessionsApi.submitVote).toHaveBeenCalledWith("s-14", "t-mon", "maybe");
    expect(
      within(grid()).getByRole("button", { name: `Saving your answer for ${slotName(MON)}` }),
    ).toHaveTextContent("Saving");

    land({ time_slot_id: "t-mon", user_id: "u-priya", availability: "maybe" });
    expect(
      await within(grid()).findByRole("button", { name: `Maybe for ${slotName(MON)}` }),
    ).toBeInTheDocument();
  });

  it("clears an answer after a no, rather than cycling it back to yes", async () => {
    sessionsApi.deleteVote.mockResolvedValue(null);
    renderPage();
    const cell = await within(await found(grid)).findByRole("button", {
      name: `No for ${slotName(SAT)}`,
    });
    await userEvent.click(cell);
    expect(sessionsApi.deleteVote).toHaveBeenCalledWith("s-14", "t-sat");
    expect(
      await within(grid()).findByRole("button", { name: `Not answered for ${slotName(SAT)}` }),
    ).toBeInTheDocument();
  });

  it("names the time an answer did not save for, and sends that answer again", async () => {
    sessionsApi.submitVote.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderPage();
    await userEvent.click(
      await within(await found(grid)).findByRole("button", { name: `Yes for ${slotName(MON)}` }),
    );

    const alert = await within(grid()).findByRole("alert");
    expect(alert).toHaveTextContent(
      `Wayside Table couldn’t save your answer for ${new Date(MON).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}`,
    );
    expect(alert).toHaveTextContent("It still shows what it was before. Your other answers are fine.");
    // It still shows what it was.
    expect(within(grid()).getByRole("button", { name: `Yes for ${slotName(MON)}` })).toBeInTheDocument();

    sessionsApi.submitVote.mockResolvedValue({ time_slot_id: "t-mon", user_id: "u-priya", availability: "maybe" });
    await userEvent.click(within(alert).getByRole("button", { name: "Send “Maybe” again" }));
    expect(sessionsApi.submitVote).toHaveBeenLastCalledWith("s-14", "t-mon", "maybe");
    await waitFor(() => expect(within(grid()).queryByRole("alert")).not.toBeInTheDocument());
  });

  it("answers from the phone's list with the same calls", async () => {
    sessionsApi.submitVote.mockResolvedValue({ time_slot_id: "t-mon", user_id: "u-priya", availability: "no" });
    renderPage();
    const phone = await found(list);
    // Both are on the page; the container query shows one by the width the
    // vote has. The list is the phone's: one row a time.
    expect(phone).toHaveClass("qb-vote__list");
    expect(grid()).toHaveClass("qb-vote__grid");
    await userEvent.click(
      await within(phone).findByRole("button", { name: `No for ${slotName(MON)}` }),
    );
    expect(sessionsApi.submitVote).toHaveBeenCalledWith("s-14", "t-mon", "no");
  });

  it("writes out who usually can't, from the members' own availability", async () => {
    availabilityApi.fetchCampaignAvailability.mockResolvedValue({
      members: [
        { user_id: "u-marcus", display_name: "Marcus", verdicts: ["available", "unavailable", "available", "absent"] },
        { user_id: "u-ade", display_name: "Ade", verdicts: ["available", "absent", "available", "available"] },
      ],
    });
    renderPage();
    const g = await found(grid);
    await waitFor(() =>
      expect(within(g).getAllByRole("columnheader")[2]).toHaveTextContent("Marcus, Ade usually can’t"),
    );
    expect(within(g).getAllByRole("columnheader")[4]).toHaveTextContent("Marcus usually can’t");
    expect(availabilityApi.fetchCampaignAvailability).toHaveBeenCalledWith(
      "c-1",
      SLOTS.map((s) => s.proposed_time),
      expect.anything(),
    );
  });
});

describe("the GM's slate", () => {
  it("adds a time in the campaign's zone, and says which zone that is", async () => {
    asGm();
    sessionsApi.addTimeslot.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add another time" }));

    const form = screen.getByRole("form", { name: "Another time" });
    const when = within(form).getByRole("group", { name: /Time · CDT/ });
    fireEvent.change(within(when).getByLabelText("Day"), { target: { value: "2026-09-27" } });
    await userEvent.selectOptions(within(when).getByLabelText("Hour"), "2");
    await userEvent.selectOptions(within(when).getByLabelText("AM or PM"), "PM");
    await userEvent.click(within(form).getByRole("button", { name: "Add the time" }));

    await waitFor(() => expect(sessionsApi.addTimeslot).toHaveBeenCalledWith("s-14", new Date(SUN).toISOString()));
  });

  it("says a vote can offer at most five, and that is why Add it cannot be used", async () => {
    asGm({
      time_slots: [...SLOTS, { id: "t-sun", proposed_time: SUN }],
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add another time" }));
    const form = screen.getByRole("form", { name: "Another time" });
    const add = within(form).getByRole("button", { name: "Add the time" });
    expect(add).toHaveAttribute("aria-disabled", "true");
    expect(add).toHaveAccessibleDescription("A vote can offer at most 5 times. Remove one first.");
    await userEvent.click(add);
    expect(sessionsApi.addTimeslot).not.toHaveBeenCalled();
  });

  it("removes a time after saying how many answers go with it", async () => {
    asGm();
    sessionsApi.removeTimeslot.mockResolvedValue(null);
    renderPage();
    await userEvent.click(
      await within(await found(grid)).findByRole("button", { name: `Remove ${slotName(SAT)}` }),
    );
    const dialog = screen.getByRole("dialog", { name: /from the vote\?$/ });
    expect(dialog).toHaveTextContent(
      "Wayside Table deletes the 4 answers already given for it. The other times keep theirs.",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove the time" }));
    await waitFor(() => expect(sessionsApi.removeTimeslot).toHaveBeenCalledWith("s-14", "t-sat"));
  });

  it("says when a time was not removed, and that nothing changed", async () => {
    asGm();
    sessionsApi.removeTimeslot.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderPage();
    await userEvent.click(
      await within(await found(grid)).findByRole("button", { name: `Remove ${slotName(SAT)}` }),
    );
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove the time" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/couldn’t remove/);
    expect(alert).toHaveTextContent("Nothing in the vote changed.");
    sessionsApi.removeTimeslot.mockResolvedValue(null);
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sessionsApi.removeTimeslot).toHaveBeenCalledTimes(2));
  });

  it("confirms any other time from Confirm another time, each with its points (#1567)", async () => {
    asGm();
    sessionsApi.confirmSession.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Confirm another time" }));
    const items = await screen.findAllByRole("menuitem");
    expect(items).toHaveLength(SLOTS.length - 1);
    items.forEach((item) => expect(item).toHaveTextContent(/\d+ points?/));
    await userEvent.click(items[items.length - 1]);
    await waitFor(() => expect(sessionsApi.confirmSession).toHaveBeenCalledTimes(1));
    const [, slotId] = sessionsApi.confirmSession.mock.calls[0];
    expect(SLOTS.map((s) => s.id)).toContain(slotId);
  });

  it("keeps Confirm to itself while nothing is ahead, and says why", async () => {
    asGm();
    sessionsApi.fetchVotes.mockResolvedValue([]);
    renderPage();
    const confirm = await screen.findByRole("button", { name: "Confirm a time" });
    expect(confirm).toHaveAttribute("aria-disabled", "true");
    expect(confirm).toHaveAccessibleDescription("No time is ahead yet.");
  });
});

describe("no times yet", () => {
  it("draws no grid for the GM, and offers to add one", async () => {
    asGm({ time_slots: [] });
    renderPage();
    expect(await screen.findByText("No times to vote on yet.")).toBeInTheDocument();
    expect(screen.getByText("No time yet, and nothing to vote on.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a time" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Confirm/ })).not.toBeInTheDocument();
  });

  it("tells a player the GM has not put any up", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ time_slots: [] }));
    renderPage();
    expect(
      await screen.findByText("No times to vote on yet. Dana hasn’t added any."),
    ).toBeInTheDocument();
  });
});

describe("who is in", () => {
  it("says who has answered and who has not, and asks nothing of the GM", async () => {
    renderPage();
    const who = (await screen.findByRole("heading", { level: 2, name: "Who is in" })).closest("section");
    await waitFor(() => expect(within(who).getAllByText("Answered")).toHaveLength(4));
    const rows = within(who).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Dana Whitlock");
    expect(rows[0]).not.toHaveTextContent("No answer");
    expect(rows.find((r) => r.textContent.includes("Sister Quill"))).toHaveTextContent("No answer");
  });
});
