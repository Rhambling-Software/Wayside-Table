/**
 * Table rules & safety (CAMP-18, #121; lane 7): the lists everyone reads, the
 * anonymous suggest card, and the GM's editing, Undo and waiting queue.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import TableRules, { placeEntry, waitingChip } from "./TableRules.jsx";
import * as safetyApi from "../../api/safety.js";
import * as campaignsApi from "../../api/campaigns.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/safety.js", () => ({
  fetchSafety: vi.fn(),
  addSafetyEntry: vi.fn(),
  updateSafetyEntry: vi.fn(),
  removeSafetyEntry: vi.fn(),
  restoreSafetyEntry: vi.fn(),
  sendToTheGms: vi.fn(),
  acceptSubmission: vi.fn(),
  dismissSubmission: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));

const me = vi.hoisted(() => ({ user: { id: "u-priya" } }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: me.user }) }));

const entry = (id, kind, text, sort) => ({
  id,
  kind,
  text,
  sort,
  created_at: "2026-09-01T00:00:00Z",
  updated_at: "2026-09-01T00:00:00Z",
  removed_at: null,
});
const LINES = [
  entry("l1", "line", "Harm to children", 0),
  entry("l2", "line", "Sexual violence", 1),
  entry("l3", "line", "Real-world slurs", 2),
];
const VEILS = [
  entry("v1", "veil", "Torture — it happens off-screen", 0),
  entry("v2", "veil", "Drowning, described closely", 1),
];
const SPIDERS = {
  id: "w1",
  kind: "veil",
  text: "Could big spiders be a veil? Described up close, they are a lot for me.",
  session: null,
  submitted_on: "2026-09-22",
};
const DROWNING = {
  id: "w2",
  kind: "concern",
  text: "The drowning scene in the halls went on longer than I was comfortable with.",
  session: { id: "s-13", number: 13, title: "The Drowned Halls" },
  submitted_on: "2026-09-08",
};
const MEMBERS = [
  { user_id: "u-dana", display_name: "Dana Whitlock", role: "gm" },
  { user_id: "u-priya", display_name: "Priya Raghunathan", role: "player" },
];

function renderPage() {
  render(
    <MemoryRouter initialEntries={["/campaigns/c1/safety"]}>
      <Routes>
        <Route path="/campaigns/:id/safety" element={<TableRules />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asPlayer = (o = {}) => {
  me.user = { id: "u-priya" };
  safetyApi.fetchSafety.mockResolvedValue({ lines: LINES, veils: VEILS, can_edit: false, waiting: null, ...o });
};
const asGm = (o = {}) => {
  me.user = { id: "u-dana" };
  safetyApi.fetchSafety.mockResolvedValue({
    lines: LINES,
    veils: VEILS,
    can_edit: true,
    waiting: [SPIDERS, DROWNING],
    ...o,
  });
};
const section = (name) => screen.getByRole("heading", { name: new RegExp(`^${name}`) }).closest("section");

beforeEach(() => {
  vi.clearAllMocks();
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
});

describe("a player's page", () => {
  it("reads the lines and veils, with no way to change them", async () => {
    asPlayer();
    renderPage();
    expect(await screen.findByText("Harm to children")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Table rules & safety" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/Everyone can read it; only the GM changes it\./)).toBeInTheDocument());
    expect(within(section("Lines")).getAllByRole("listitem")).toHaveLength(3);
    expect(within(section("Veils")).getAllByRole("listitem")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /Edit|Remove|Add a line/ })).not.toBeInTheDocument();
    // A player sees neither the queue nor its size.
    expect(screen.queryByRole("heading", { name: /Waiting for you/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Anyone can stop or skip a scene at the table by saying so/)).toBeInTheDocument();
  });

  it("says nothing is agreed yet when the lists are empty", async () => {
    asPlayer({ lines: [], veils: [] });
    renderPage();
    expect(await screen.findAllByText("Nothing agreed yet.")).toHaveLength(2);
  });

  it("sends a suggestion anonymously, a veil unless they choose otherwise, and says it is sent", async () => {
    asPlayer();
    safetyApi.sendToTheGms.mockResolvedValue({ sent: true });
    renderPage();
    await screen.findByText("Harm to children");
    // The drawn promise, with the GM never named (T3(a), T10(b)).
    await waitFor(() =>
      expect(screen.getByText("No name is stored with it, ever. Not even the GM can see who sent it.")).toBeInTheDocument(),
    );
    const kinds = screen.getByRole("radiogroup", { name: "What it is" });
    expect(within(kinds).getByRole("radio", { name: "A veil" })).toHaveAttribute("aria-checked", "true");
    await userEvent.click(within(kinds).getByRole("radio", { name: "A line" }));
    await userEvent.type(screen.getByRole("textbox", { name: /Suggest something, anonymously/ }), "No spiders at all");
    await userEvent.click(screen.getByRole("button", { name: "Send it" }));
    await waitFor(() =>
      expect(safetyApi.sendToTheGms).toHaveBeenCalledWith("c1", { kind: "line", text: "No spiders at all" }),
    );
    expect(await screen.findByText("Sent")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/A spoken word counts as much as this does/);
    await waitFor(() => expect(screen.getByText("Sent")).toHaveFocus());
    await userEvent.click(screen.getByRole("button", { name: "Suggest something else" }));
    expect(screen.getByRole("textbox", { name: /Suggest something, anonymously/ })).toHaveValue("");
  });

  it("asks for words before sending, and sends nothing blank", async () => {
    asPlayer();
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Send it" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write what you want to suggest first.");
    const box = screen.getByRole("textbox", { name: /Suggest something, anonymously/ });
    expect(box).toHaveAttribute("aria-invalid", "true");
    expect(box).toHaveAccessibleDescription(/Write what you want to suggest first\.$/);
    expect(safetyApi.sendToTheGms).not.toHaveBeenCalled();
  });

  it("says plainly when too many have been sent, and keeps what was written", async () => {
    asPlayer();
    safetyApi.sendToTheGms.mockRejectedValue(new ApiError("Rate limit exceeded: 30 per 1 hour", 429));
    renderPage();
    const box = await screen.findByRole("textbox", { name: /Suggest something, anonymously/ });
    await userEvent.type(box, "Spiders");
    await userEvent.click(screen.getByRole("button", { name: "Send it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Too many have been sent from here in the last hour/);
    expect(box).toHaveValue("Spiders");
  });

  it("says it could not load, and tries again", async () => {
    me.user = { id: "u-priya" };
    safetyApi.fetchSafety.mockRejectedValueOnce(new ApiError("Boom", 500));
    safetyApi.fetchSafety.mockResolvedValueOnce({ lines: LINES, veils: VEILS, can_edit: false, waiting: null });
    renderPage();
    expect(await screen.findByText("Wayside Table couldn’t load Table rules & safety")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Harm to children")).toBeInTheDocument();
  });
});

describe("the GM's page", () => {
  it("leads with what waits, with no name on it and only the day it came", async () => {
    asGm();
    renderPage();
    const head = await screen.findByRole("heading", { name: /Waiting for you/ });
    expect(head).toHaveTextContent("Waiting for you · 2");
    expect(screen.getByText("Nobody’s name is on these. There is no way to find out who sent them.")).toBeInTheDocument();
    const rows = within(section("Waiting for you")).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("A veil, suggested");
    expect(rows[1]).toHaveTextContent("A concern, from Session 13");
    expect(within(rows[0]).getByRole("button", { name: "Add as a veil" })).toHaveClass("btn--primary");
    expect(within(rows[0]).getByRole("button", { name: "Add as a line" })).toBeInTheDocument();
    expect(within(rows[1]).getByRole("button", { name: "Add a veil for it" })).toBeInTheDocument();
    expect(screen.getByText(/Everyone can read it; you change it\./)).toBeInTheDocument();
    // The GM's page has no suggest card, as drawn.
    expect(screen.queryByText(/Suggest something, anonymously/)).not.toBeInTheDocument();
  });

  it("adds a suggestion in the GM's own wording, and it leaves the queue", async () => {
    asGm();
    safetyApi.acceptSubmission.mockResolvedValue(
      entry("v9", "veil", "Large spiders — described briefly, not up close", 2),
    );
    renderPage();
    await screen.findByRole("heading", { name: /Waiting for you/ });
    await userEvent.click(screen.getByRole("button", { name: "Add as a veil" }));
    const dialog = screen.getByRole("dialog", { name: "Add it as a veil" });
    const field = within(dialog).getByRole("textbox", { name: "As it will read" });
    expect(field).toHaveValue(SPIDERS.text);
    await userEvent.clear(field);
    await userEvent.type(field, "Large spiders — described briefly, not up close");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await waitFor(() =>
      expect(safetyApi.acceptSubmission).toHaveBeenCalledWith("c1", "w1", {
        kind: "veil",
        text: "Large spiders — described briefly, not up close",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(within(section("Veils")).getByText("Large spiders — described briefly, not up close")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Waiting for you/ })).toHaveTextContent("Waiting for you · 1");
  });

  it("asks the GM to write the veil for a concern, quoting it", async () => {
    asGm();
    renderPage();
    await screen.findByRole("heading", { name: /Waiting for you/ });
    await userEvent.click(screen.getByRole("button", { name: "Add a veil for it" }));
    const dialog = screen.getByRole("dialog", { name: "Add a veil for it" });
    expect(within(dialog).getByText(DROWNING.text)).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: "As it will read" })).toHaveValue("");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    expect(within(dialog).getByText("Write how it will read first.")).toBeInTheDocument();
    expect(safetyApi.acceptSubmission).not.toHaveBeenCalled();
  });

  it("dismisses one after saying it is deleted, and the queue goes with the last", async () => {
    asGm({ waiting: [SPIDERS] });
    safetyApi.dismissSubmission.mockResolvedValue(null);
    renderPage();
    await screen.findByRole("heading", { name: /Waiting for you/ });
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    const dialog = screen.getByRole("dialog", { name: "Dismiss this suggestion?" });
    expect(dialog).toHaveTextContent("It is deleted. Nothing about it is kept, and there was never a name on it.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Dismiss it" }));
    await waitFor(() => expect(safetyApi.dismissSubmission).toHaveBeenCalledWith("c1", "w1"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: /Waiting for you/ })).not.toBeInTheDocument());
  });

  it("says so when another GM got there first", async () => {
    asGm({ waiting: [SPIDERS] });
    safetyApi.dismissSubmission.mockRejectedValue(new ApiError("Not waiting", 404));
    renderPage();
    await screen.findByRole("heading", { name: /Waiting for you/ });
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await userEvent.click(screen.getByRole("button", { name: "Dismiss it" }));
    expect(await screen.findByText("That one is no longer waiting")).toBeInTheDocument();
    expect(screen.queryByText(SPIDERS.text)).not.toBeInTheDocument();
  });

  it("removes a line at once, with Undo that puts it back", async () => {
    asGm({ waiting: [] });
    safetyApi.removeSafetyEntry.mockResolvedValue({ ...LINES[1], removed_at: "2026-09-26T12:00:00Z" });
    safetyApi.restoreSafetyEntry.mockResolvedValue(LINES[1]);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Remove “Sexual violence”" }));
    await waitFor(() => expect(safetyApi.removeSafetyEntry).toHaveBeenCalledWith("c1", "l2"));
    expect(await screen.findByText("Removed “Sexual violence”")).toBeInTheDocument();
    expect(within(section("Lines")).queryByText("Sexual violence")).not.toBeInTheDocument();
    const undo = screen.getByRole("button", { name: "Undo" });
    await waitFor(() => expect(undo).toHaveFocus());
    await userEvent.click(undo);
    await waitFor(() => expect(safetyApi.restoreSafetyEntry).toHaveBeenCalledWith("c1", "l2"));
    const items = await waitFor(() => {
      const li = within(section("Lines")).getAllByRole("listitem");
      expect(li).toHaveLength(3);
      return li;
    });
    // Back where it was.
    expect(items[1]).toHaveTextContent("Sexual violence");
  });

  it("rewords a line in place", async () => {
    asGm({ waiting: [] });
    safetyApi.updateSafetyEntry.mockResolvedValue({ ...LINES[2], text: "Real-world slurs, of any kind" });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Edit “Real-world slurs”" }));
    const field = screen.getByRole("textbox", { name: "Edit this line" });
    expect(field).toHaveFocus();
    await userEvent.clear(field);
    await userEvent.type(field, "Real-world slurs, of any kind{Enter}");
    await waitFor(() =>
      expect(safetyApi.updateSafetyEntry).toHaveBeenCalledWith("c1", "l3", { text: "Real-world slurs, of any kind" }),
    );
    expect(await screen.findByText("Real-world slurs, of any kind")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Edit “Real-world slurs, of any kind”" })).toHaveFocus();
  });

  it("adds a veil, and keeps the field open for the next", async () => {
    asGm({ waiting: [], lines: [], veils: [] });
    safetyApi.addSafetyEntry.mockResolvedValue(entry("v7", "veil", "Spiders, up close", 0));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "+ Add a veil" }));
    const field = screen.getByRole("textbox", { name: "A new veil" });
    await userEvent.type(field, "Spiders, up close{Enter}");
    await waitFor(() =>
      expect(safetyApi.addSafetyEntry).toHaveBeenCalledWith("c1", { kind: "veil", text: "Spiders, up close" }),
    );
    expect(await within(section("Veils")).findByText("Spiders, up close")).toBeInTheDocument();
    expect(field).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "Stop adding" }));
    expect(screen.getByRole("button", { name: "+ Add a veil" })).toHaveFocus();
  });

  it("never names a co-GM in the lead (T10(b))", async () => {
    asGm({ waiting: [] });
    campaignsApi.fetchMembers.mockResolvedValue([
      ...MEMBERS,
      { user_id: "u-tomas", display_name: "Tomás Ferreira", role: "gm" },
    ]);
    renderPage();
    expect(await screen.findByText(/Everyone can read it; you and the GM change it\./)).toBeInTheDocument();
  });
});

describe("the helpers", () => {
  it("puts an entry where its sort says, and takes a removed one out", () => {
    const data = { lines: LINES, veils: VEILS };
    const moved = placeEntry(data, { ...LINES[0], kind: "veil", sort: 5 });
    expect(moved.lines.map((e) => e.id)).toEqual(["l2", "l3"]);
    expect(moved.veils.map((e) => e.id)).toEqual(["v1", "v2", "l1"]);
    expect(placeEntry(data, { ...VEILS[0], removed_at: "x" }).veils.map((e) => e.id)).toEqual(["v2"]);
  });

  it("says what each waiting kind is", () => {
    expect(waitingChip({ kind: "line" })).toBe("A line, suggested");
    expect(waitingChip({ kind: "unsure" })).toBe("Line or veil, not sure which");
    expect(waitingChip({ kind: "concern", session: null })).toBe("A concern");
    expect(waitingChip({ kind: "concern", session: { number: 13 } })).toBe("A concern, from Session 13");
  });
});
