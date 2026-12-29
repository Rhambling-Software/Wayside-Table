/**
 * Draft — a draft next to the page it would change, and a player's
 * suggestion (WIKI-9, IS-054, lane 8 PR P4).
 *
 * The first block is the rule that matters: drafts are a GM's, so a player is
 * turned away before anything is read, and a suggestion is compared against
 * the page **as its player reads it** — never the GM's text, whose GM block
 * would otherwise show up in the diff as something she deleted.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import Draft, { GM_TEXT_KEPT, POLL_TIMEOUT_MS, hasGmText } from "./Draft.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreDraft: vi.fn(),
  fetchLoreSuggestions: vi.fn(),
  patchLoreDraft: vi.fn(),
  iterateLoreDraft: vi.fn(),
  approveLoreDraft: vi.fn(),
  discardLoreDraft: vi.fn(),
  resetLoreDraft: vi.fn(),
  startLoreDraft: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
const schemaApi = vi.hoisted(() => ({ fetchGameSystemSchema: vi.fn() }));
vi.mock("../../api/gameSystems.js", () => schemaApi);
vi.mock("../../api/sessions.js", () => ({
  fetchSessions: vi.fn().mockResolvedValue([{ id: "s-13", number: 13 }]),
}));

const GM_TEXT = "Odile surveys the coast.\n\n:::gm\nShe reports to Mercy Adlam.\n:::\n\nShe keeps a ledger.";
const TABLE_TEXT = "Odile surveys the coast.\n\nShe keeps a ledger.";

const ENTRY = { id: "entry-1", entry_type: "npc", title: "Odile Marsh", text: GM_TEXT, version_id: "v1" };
const article = (entry = ENTRY) => ({ entry, relationships: [], sessions: [], links: [], references: [], mentioned_in: [] });

function draftOf(extra = {}) {
  return {
    id: "d-1",
    lore_entry_id: "entry-1",
    source_proposal_id: null,
    status: "ready",
    mode: "rephrase",
    current_title: "Odile Marsh",
    current_pronouns: "she/her",
    current_body: "Odile maps the coast.\n\nShe keeps a ledger.",
    current_sidebar_fields: null,
    current_stats: null,
    current_stats_notes: null,
    iteration_count: 0,
    last_directive: null,
    last_error: null,
    requested_at: "2026-09-28T10:00:00Z",
    updated_at: new Date().toISOString(),
    ...extra,
  };
}

function renderAt(path = "/campaigns/c1/wiki/entry-1/draft") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/draft" element={<Draft />} />
        <Route path="/campaigns/:id/wiki/:entryId" element={<p>The article</p>} />
        <Route path="/campaigns/:id/wiki/proposals" element={<p>The queue</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);

beforeEach(() => {
  vi.clearAllMocks();
  asGm();
  api.fetchCampaign.mockResolvedValue({ id: "c1", game_system_ref: { id: "pf2e", short_name: "Pathfinder 2e" } });
  api.fetchMembers.mockResolvedValue([]);
  api.fetchLoreEntries.mockResolvedValue([{ id: "entry-1", title: "Odile Marsh" }]);
  api.fetchLoreEntry.mockResolvedValue(article());
  api.fetchLoreDraft.mockResolvedValue(draftOf());
  api.patchLoreDraft.mockImplementation(async (_c, _e, _d, body) => ({ ...draftOf(), ...body }));
  api.approveLoreDraft.mockResolvedValue({ id: "entry-1" });
  schemaApi.fetchGameSystemSchema.mockResolvedValue(null);
});

describe("a stat block the sheet no longer takes (#1710)", () => {
  it("carries what was left out to the page, which says so", async () => {
    let state;
    const Page = () => {
      state = useLocation().state;
      return <p>The article</p>;
    };
    api.approveLoreDraft.mockResolvedValue({ id: "entry-1", stats_left_out: ["Speed", "AC"] });
    render(
      <MemoryRouter initialEntries={["/campaigns/c1/wiki/entry-1/draft"]}>
        <Routes>
          <Route path="/campaigns/:id/wiki/:entryId/draft" element={<Draft />} />
          <Route path="/campaigns/:id/wiki/:entryId" element={<Page />} />
        </Routes>
      </MemoryRouter>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Replace the page with this" }));
    expect(await screen.findByText("The article")).toBeInTheDocument();
    expect(state).toEqual({ statsLeftOut: ["Speed", "AC"] });
  });

  it("keeps the draft open and says why when it is only a stat block", async () => {
    const why = "This stat block no longer fits the page's sheet: AC. The draft is still here.";
    api.approveLoreDraft.mockRejectedValue(Object.assign(new Error(why), { status: 422 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Replace the page with this" }));
    expect(await screen.findByText(why)).toBeInTheDocument();
    expect(screen.queryByText("The article")).toBeNull();
  });
});

describe("who may open a draft", () => {
  it("turns a player away before reading the draft or the page", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
    renderAt();
    expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the page" })).toHaveAttribute("href", "/campaigns/c1/wiki/entry-1");
    expect(api.fetchLoreDraft).not.toHaveBeenCalled();
    expect(api.fetchLoreEntry).not.toHaveBeenCalled();
    expect(api.fetchLoreSuggestions).not.toHaveBeenCalled();
  });

  it("turns a player away from a suggestion's address too", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
    expect(api.fetchLoreSuggestions).not.toHaveBeenCalled();
    expect(api.fetchLoreEntry).not.toHaveBeenCalled();
  });
});

describe("a rewrite that failed (#1695)", () => {
  it("says the draft shown is the one from before it, and still offers it", async () => {
    api.fetchLoreDraft.mockResolvedValue(draftOf({ iteration_count: 1, last_error: "The model gave no text." }));
    renderAt();
    expect(await screen.findByText("The last rewrite didn’t finish")).toBeInTheDocument();
    expect(screen.queryByText(/^Ready/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace the page with this" })).toBeEnabled();
  });
});

describe("a player's suggestion (IS-054)", () => {
  const SUGGESTION = {
    ...draftOf({
      id: "sg-1",
      mode: "suggestion",
      current_body: "Odile surveys the coast.\n\nShe keeps a ledger, and a second one.",
    }),
    entry_title: "Odile Marsh",
    entry_type: "npc",
    suggested_by: { user_id: "u-priya", name: "Priya" },
    page_changed_since: false,
  };

  beforeEach(() => {
    api.fetchLoreSuggestions.mockResolvedValue([SUGGESTION]);
    api.fetchLoreEntry.mockImplementation(async (_c, _e, opts = {}) =>
      opts.asUser === "u-priya" ? article({ ...ENTRY, text: TABLE_TEXT }) : article(),
    );
  });

  it("compares it with the page as she reads it, so no GM block reaches the diff", async () => {
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByRole("heading", { level: 1, name: "Priya’s change to Odile Marsh" })).toBeInTheDocument();
    expect(api.fetchLoreEntry).toHaveBeenCalledWith("c1", "entry-1", expect.objectContaining({ asUser: "u-priya" }));

    const diff = screen.getByRole("list", { name: "What changed, line by line" });
    expect(within(diff).getByText("She keeps a ledger, and a second one.")).toBeInTheDocument();
    expect(within(diff).getByText("She keeps a ledger.")).toBeInTheDocument();
    // The GM's block is nowhere in what is compared.
    expect(diff).not.toHaveTextContent("Mercy Adlam");
    expect(screen.getByText("The page as Priya reads it").parentElement).not.toHaveTextContent("Mercy Adlam");
    // A suggestion is never sent to the LLM.
    expect(screen.queryByRole("button", { name: "Send it back" })).not.toBeInTheDocument();
  });

  it.each([
    [
      "a timeline event alone",
      { current_timeline_events: [{ id: "t1", title: "Drowned", details: null, visibility: "public" }] },
      /^The text is as Priya reads it now\. The timeline changes; read it below\.$/,
    ],
    [
      "facts alone",
      { current_sidebar_fields: [{ id: "f1", label: "Home", value: "Tallow Lane", visibility: "public" }] },
      /^The text is as Priya reads it now\. The facts change; read them below\.$/,
    ],
    ["a name and pronouns", { current_title: "Odile Marshe", current_pronouns: "they/them" }, /The name and pronouns change; read them below\.$/],
    ["nothing at all", {}, /^The text is as Priya reads it now\. Nothing else changes\.$/],
  ])("says what changes when the text doesn’t: %s (#1717)", async (_what, staged, words) => {
    api.fetchLoreSuggestions.mockResolvedValue([{ ...SUGGESTION, current_body: TABLE_TEXT, ...staged }]);
    api.fetchLoreEntry.mockImplementation(async () => article({ ...ENTRY, text: TABLE_TEXT, pronouns: "she/her" }));
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByText(words)).toBeInTheDocument();
  });

  it("names the facts and the timeline under a change to the text as well (#1717)", async () => {
    api.fetchLoreSuggestions.mockResolvedValue([
      {
        ...SUGGESTION,
        current_sidebar_fields: [{ id: "f1", label: "Home", value: "Tallow Lane", visibility: "public" }],
        current_timeline_events: [{ id: "t1", title: "Drowned", details: null, visibility: "public" }],
      },
    ]);
    api.fetchLoreEntry.mockImplementation(async () => article({ ...ENTRY, text: TABLE_TEXT, pronouns: "she/her" }));
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByRole("list", { name: "What changed, line by line" })).toBeInTheDocument();
    expect(screen.getByText("The facts and timeline change too; read them below.")).toBeInTheDocument();
  });

  it("puts it in the page through the suggestion's own draft", async () => {
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    await userEvent.click(await screen.findByRole("button", { name: "Put it in the page" }));
    await waitFor(() => expect(api.approveLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "sg-1", { ifVersionId: "v1" }));
    expect(await screen.findByText("The article")).toBeInTheDocument();
  });

  it("sends who the GM chose for each fact and timeline row (#1713)", async () => {
    const some = { kind: "chosen", people: [{ user_id: "u-marcus" }] };
    api.fetchLoreSuggestions.mockResolvedValue([
      {
        ...SUGGESTION,
        current_sidebar_fields: [
          { id: "f1", label: "Home", value: "Tallow Lane", audience: { kind: "table" } },
          { id: "f2", label: "Debt", value: "40 gold", audience: some },
          { id: "f3", label: "Age", value: "50", visibility: "public" },
        ],
        current_timeline_events: [{ id: "t1", title: "Drowned", details: null, visibility: "public" }],
      },
    ]);
    api.patchLoreDraft.mockImplementation(async (_c, _e, _d, body) => ({ ...SUGGESTION, ...body }));
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    const facts = await screen.findByRole("list", { name: "The facts" });
    // The words of the suggestion are still there to change.
    expect(screen.getByLabelText("The text")).toBeInTheDocument();
    const [home, debt] = within(facts).getAllByLabelText("Who sees it");
    expect(home).toHaveValue("public");
    expect(within(debt).getByRole("option", { name: "Who Priya chose" }).selected).toBe(true);
    await userEvent.selectOptions(home, "gm");
    await userEvent.click(within(facts).getByRole("button", { name: "Leave out Age" }));
    const events = screen.getByRole("list", { name: "The timeline" });
    await userEvent.selectOptions(within(events).getByLabelText("Who sees it"), "gm");
    await userEvent.click(screen.getByRole("button", { name: "Put it in the page" }));
    await waitFor(() => expect(api.approveLoreDraft).toHaveBeenCalled());
    expect(api.patchLoreDraft).toHaveBeenLastCalledWith(
      "c1",
      "entry-1",
      "sg-1",
      expect.objectContaining({
        current_sidebar_fields: [
          { id: "f1", label: "Home", value: "Tallow Lane", visibility: "gm" },
          { id: "f2", label: "Debt", value: "40 gold", audience: some },
        ],
        current_timeline_events: [{ id: "t1", visibility: "gm" }],
      }),
    );
  });

  it("doesn't call a failed read of their page a page not shared with them (#1725)", async () => {
    const read = api.fetchLoreEntry.getMockImplementation();
    const answer = (e) => api.fetchLoreEntry.mockImplementation((c, id, o) => (o?.asUser ? Promise.reject(e) : read(c, id, o)));
    answer(Object.assign(new Error("boom"), { status: 500 }));
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByText("The draft didn’t open")).toBeInTheDocument();
    expect(screen.queryByText(/isn’t shared with/)).toBeNull();
    answer(Object.assign(new Error("no"), { status: 403 }));
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/isn’t shared with/)).toBeInTheDocument();
  });

  it("says so when the suggestion has gone", async () => {
    api.fetchLoreSuggestions.mockResolvedValue([]);
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    expect(await screen.findByText(/There is no suggestion for Odile Marsh now/)).toBeInTheDocument();
  });

  it("throws it away and goes back to the queue", async () => {
    api.discardLoreDraft.mockResolvedValue(null);
    renderAt("/campaigns/c1/wiki/entry-1/draft?suggestion=sg-1");
    await userEvent.click(await screen.findByRole("button", { name: "Throw the suggestion away" }));
    await userEvent.click(screen.getByRole("button", { name: "Throw it away" }));
    await waitFor(() => expect(api.discardLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "sg-1"));
    expect(await screen.findByText("The queue")).toBeInTheDocument();
  });
});

describe("a page that changed after its draft was written (#1648)", () => {
  const NOTE = /The page has changed since this draft was written/;

  it("says so, except for a draft that leaves the text alone", async () => {
    api.fetchLoreDraft.mockResolvedValue(draftOf({ page_changed_since: true }));
    const { unmount } = renderAt();
    expect(await screen.findByText(NOTE)).toBeInTheDocument();
    unmount();
    api.fetchLoreDraft.mockResolvedValue(draftOf({ mode: "convert_stats", page_changed_since: true }));
    renderAt();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
  });

  it("shows the page as it is now when accepting is refused, and accepts against that", async () => {
    renderAt();
    const accept = await screen.findByRole("button", { name: "Replace the page with this" });
    expect(screen.queryByText(NOTE)).not.toBeInTheDocument();
    api.approveLoreDraft.mockRejectedValueOnce(
      Object.assign(new Error("Someone changed this page after the draft was written."), { status: 409 }),
    );
    api.fetchLoreEntry.mockResolvedValue(article({ ...ENTRY, text: "Odile has drowned.", version_id: "v2" }));
    await userEvent.click(accept);
    expect(await screen.findByText("Someone changed this page after the draft was written.")).toBeInTheDocument();
    expect(screen.getByText("Odile has drowned.")).toBeInTheDocument();
    expect(screen.getByText(NOTE)).toBeInTheDocument();
    expect(screen.queryByText("The article")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Replace the page with this" }));
    await waitFor(() => expect(api.approveLoreDraft).toHaveBeenLastCalledWith("c1", "entry-1", "d-1", { ifVersionId: "v2" }));
    expect(await screen.findByText("The article")).toBeInTheDocument();
  });

  it("says why, and offers another try, when the refusal was about something else", async () => {
    api.approveLoreDraft.mockRejectedValue(Object.assign(new Error("Another page is already called Odile Marsh."), { status: 409 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Replace the page with this" }));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByText("Another page is already called Odile Marsh.")).toBeInTheDocument();
  });
});

describe("a draft, ready", () => {
  // #1195: the draft leaves GM-only text out, and says so, so the GM does not
  // take it for dropped.
  it("says the GM-only text is kept when the page has some", async () => {
    renderAt();
    expect(await screen.findByText(GM_TEXT_KEPT)).toBeInTheDocument();
  });

  it("says nothing about GM-only text when the page has none", async () => {
    api.fetchLoreEntry.mockResolvedValue(article({ ...ENTRY, text: TABLE_TEXT }));
    renderAt();
    expect(await screen.findByLabelText("The text")).toBeInTheDocument();
    expect(screen.queryByText(GM_TEXT_KEPT)).not.toBeInTheDocument();
  });

  it.each([
    [":::gm\nA secret.\n:::", true],
    ["Open text.\n\n:::gm\nA secret.\n:::", true],
    ["Open text that mentions :::gm in passing.", false],
    ["", false],
    [null, false],
  ])("hasGmText(%j) is %s", (text, expected) => {
    expect(hasGmText(text)).toBe(expected);
  });

  it("shows the page as the GM reads it beside the draft, and approving replaces it", async () => {
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Odile Marsh, rephrased" })).toBeInTheDocument();
    expect(screen.getByText("A draft · Rephrase")).toBeInTheDocument();
    // The GM's own view, GM block labelled, on the left…
    expect(screen.getByText("She reports to Mercy Adlam.")).toBeInTheDocument();
    // …and the table's view in the draft, which never held it.
    expect(screen.getByLabelText("The text")).toHaveValue("Odile maps the coast.\n\nShe keeps a ledger.");
    await userEvent.click(screen.getByRole("button", { name: "Replace the page with this" }));
    await waitFor(() => expect(api.approveLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "d-1", { ifVersionId: "v1" }));
    expect(await screen.findByText("The article")).toBeInTheDocument();
  });

  it.each([
    [{ mode: "expand_backstory" }, "A backstory for Odile Marsh", "Add it to the page"],
    [{ mode: "promote" }, "Odile Marsh, from the shelf", "Make it a page"],
    [
      { mode: "merge", source_proposal_id: "p-9", current_linked_session_id: "s-13" },
      "Odile Marsh, with Session 13’s update",
      "Replace the page with the merged one",
    ],
    // A merge draft made before #130 still says it is a merge.
    [{ mode: "rephrase", source_proposal_id: "p-9" }, "Odile Marsh, with a session’s update", "Replace the page with the merged one"],
  ])("says what %o is and what approving does", async (extra, heading, approve) => {
    api.fetchLoreDraft.mockResolvedValue(draftOf(extra));
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: approve })).toBeInTheDocument();
  });

  it("names a merge of two pages from Wiki health (IS-060)", async () => {
    api.fetchLoreEntries.mockResolvedValue([
      { id: "entry-1", title: "Odile Marsh" },
      { id: "entry-2", title: "Surveyor Marsh" },
    ]);
    api.fetchLoreDraft.mockResolvedValue(draftOf({ mode: "merge", source_proposal_id: "entry-2" }));
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Surveyor Marsh, merged into Odile Marsh" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Merge the pages" })).toBeInTheDocument();
  });

  it("saves an edit to the draft by itself, and says so", async () => {
    renderAt();
    const text = await screen.findByLabelText("The text");
    fireEvent.change(text, { target: { value: "Odile maps the coast for the Company." } });
    expect(screen.getByText("Saving…")).toBeInTheDocument();
    await waitFor(() =>
      expect(api.patchLoreDraft).toHaveBeenCalledWith(
        "c1",
        "entry-1",
        "d-1",
        expect.objectContaining({ current_body: "Odile maps the coast for the Company." }),
      ),
    );
    expect(await screen.findByText(/Saved at/)).toBeInTheDocument();
  });

  it("tries a save that got no answer again by itself, but not one that was refused", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.patchLoreDraft.mockRejectedValueOnce(new TypeError("Failed to fetch"));
      renderAt();
      const text = await screen.findByLabelText("The text");
      fireEvent.change(text, { target: { value: "Typed as the connection dropped." } });
      await act(() => vi.advanceTimersByTimeAsync(1100));
      expect(api.patchLoreDraft).toHaveBeenCalledTimes(1);
      await act(() => vi.advanceTimersByTimeAsync(5100));
      expect(api.patchLoreDraft).toHaveBeenCalledTimes(2);
      expect(screen.getByText(/Saved at/)).toBeInTheDocument();

      api.patchLoreDraft.mockRejectedValue(Object.assign(new Error("Too long"), { status: 422 }));
      fireEvent.change(text, { target: { value: "Refused." } });
      await act(() => vi.advanceTimersByTimeAsync(1100));
      expect(api.patchLoreDraft).toHaveBeenCalledTimes(3);
      await act(() => vi.advanceTimersByTimeAsync(20000));
      expect(api.patchLoreDraft).toHaveBeenCalledTimes(3);
    } finally {
      vi.useRealTimers();
    }
  });

  it("asks before leaving with an edit that isn't saved, and not once it is", async () => {
    renderAt();
    const text = await screen.findByLabelText("The text");
    const leaving = () => {
      const e = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(leaving()).toBe(false);
    fireEvent.change(text, { target: { value: "Not saved yet." } });
    expect(leaving()).toBe(true);
    await screen.findByText(/Saved at/);
    await waitFor(() => expect(leaving()).toBe(false));
  });

  it("sends the latest edit before approving", async () => {
    renderAt();
    const text = await screen.findByLabelText("The text");
    fireEvent.change(text, { target: { value: "Changed at the last second." } });
    fireEvent.click(screen.getByRole("button", { name: "Replace the page with this" }));
    await waitFor(() => expect(api.approveLoreDraft).toHaveBeenCalled());
    const patchOrder = api.patchLoreDraft.mock.invocationCallOrder[0];
    expect(patchOrder).toBeLessThan(api.approveLoreDraft.mock.invocationCallOrder[0]);
    expect(api.patchLoreDraft.mock.calls[0][3]).toEqual(expect.objectContaining({ current_body: "Changed at the last second." }));
  });

  it("says in plain words when approving did not go through", async () => {
    api.approveLoreDraft.mockRejectedValue(Object.assign(new Error("boom"), { status: 500 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Replace the page with this" }));
    expect(await screen.findByText("Wayside Table didn’t change the page")).toBeInTheDocument();
    expect(screen.queryByText("boom")).not.toBeInTheDocument();
  });

  it("sends it back with the GM's comments", async () => {
    api.iterateLoreDraft.mockResolvedValue(draftOf({ status: "generating", iteration_count: 1 }));
    renderAt();
    const send = await screen.findByRole("button", { name: "Send it back" });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText("What should change?"), "Shorter.");
    await userEvent.click(send);
    await waitFor(() => expect(api.iterateLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "d-1", "Shorter."));
    expect(await screen.findByText(/Writing the draft · round 2/)).toBeInTheDocument();
  });

  it("asks before throwing it away (D12)", async () => {
    api.discardLoreDraft.mockResolvedValue(null);
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Throw the draft away" }));
    expect(screen.getByText("The draft and your changes to it go. The page stays as it is.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Throw it away" }));
    await waitFor(() => expect(api.discardLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "d-1"));
    expect(await screen.findByText("The article")).toBeInTheDocument();
  });

  it("says there is no draft, reached from an old link (WK-156)", async () => {
    api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft for this entry"), { status: 404 }));
    renderAt();
    expect(await screen.findByText("There is no draft for Odile Marsh now. It was approved or thrown away.")).toBeInTheDocument();
  });

  it("says the draft did not open, and tries again (WK-154)", async () => {
    api.fetchLoreDraft.mockRejectedValueOnce(Object.assign(new Error("down"), { status: 500 }));
    renderAt();
    expect(await screen.findByText("The draft didn’t open")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Odile Marsh, rephrased" })).toBeInTheDocument();
  });
});

it("says so when the reader's role could not be read, and tries again (#1722)", async () => {
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  renderAt();
  expect(await screen.findByText("The draft didn’t open")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { level: 1, name: "Odile Marsh, rephrased" })).toBeInTheDocument();
});

describe("while it is written, and when it goes wrong (IS-002)", () => {
  afterEach(() => vi.useRealTimers());

  it("watches a draft being written and shows it when it is ready", async () => {
    api.fetchLoreDraft
      .mockResolvedValueOnce(draftOf({ status: "generating" }))
      .mockResolvedValue(draftOf({ current_body: "The new text." }));
    renderAt();
    expect(await screen.findByText(/Writing the draft · round 1/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("The text")).toHaveValue("The new text."), { timeout: 5000 });
    expect(screen.getByRole("button", { name: "Replace the page with this" })).toBeEnabled();
  });

  it("says a check did not get through, and keeps trying (WK-161)", async () => {
    api.fetchLoreDraft
      .mockResolvedValueOnce(draftOf({ status: "generating" }))
      .mockRejectedValue(Object.assign(new Error("down"), { status: 500 }));
    renderAt();
    expect(await screen.findByText("The last check didn’t get through. Still trying.", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText(/Writing the draft/)).toBeInTheDocument();
  });

  // Only Date is faked: the interval stays real so the poll runs, while the
  // clock jumps past the give-up deadline once the first poll proves the
  // deadline was set (the old page's #395 flake, and its fix).
  it("stops waiting after three minutes, and says it may still arrive (WK-160)", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    api.fetchLoreDraft.mockResolvedValue(draftOf({ status: "generating" }));
    renderAt();
    await screen.findByText(/Writing the draft/);
    const before = api.fetchLoreDraft.mock.calls.length;
    await waitFor(() => expect(api.fetchLoreDraft.mock.calls.length).toBeGreaterThan(before), { timeout: 5000 });
    vi.setSystemTime(Date.now() + POLL_TIMEOUT_MS + 60000);
    expect(await screen.findByText("This page has stopped waiting", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "It looks stuck: start over" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
  }, 20000);

  it("offers to start over straight away on a draft already past fifteen minutes (#416)", async () => {
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({ status: "generating", updated_at: new Date(Date.now() - 20 * 60000).toISOString() }),
    );
    api.resetLoreDraft.mockResolvedValue(draftOf({ status: "failed", last_error: "reset" }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "It looks stuck: start over" }));
    await waitFor(() => expect(api.resetLoreDraft).toHaveBeenCalledWith("c1", "entry-1", "d-1"));
    expect(await screen.findByText("The draft didn’t finish")).toBeInTheDocument();
  });

  it("shows the draft that finished, when that is why starting over was refused", async () => {
    api.fetchLoreDraft
      .mockResolvedValueOnce(draftOf({ status: "generating", updated_at: new Date(Date.now() - 16 * 60000).toISOString() }))
      .mockResolvedValue(draftOf());
    api.resetLoreDraft.mockRejectedValue(Object.assign(new Error("done"), { status: 409 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "It looks stuck: start over" }));
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.queryByText(/Not stuck yet/)).not.toBeInTheDocument();
  });

  it("says why it is too soon to start over beside the button (WK-163)", async () => {
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({ status: "generating", updated_at: new Date(Date.now() - 16 * 60000).toISOString() }),
    );
    api.resetLoreDraft.mockRejectedValue(Object.assign(new Error("wait"), { status: 409 }));
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "It looks stuck: start over" }));
    expect(await screen.findByText(/Not stuck yet: it started 16 minutes ago/)).toBeInTheDocument();
  });

  it("says a failed draft did not finish, in plain words, and locks it (IS-370)", async () => {
    api.fetchLoreDraft.mockResolvedValue(draftOf({ status: "failed", last_error: "httpx.ReadTimeout: upstream" }));
    api.iterateLoreDraft.mockResolvedValue(draftOf({ status: "generating", iteration_count: 1 }));
    renderAt();
    expect(await screen.findByText("The draft didn’t finish")).toBeInTheDocument();
    expect(screen.queryByText(/ReadTimeout/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("The text")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Replace the page with this" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.iterateLoreDraft).toHaveBeenCalled());
  });

  it("tells nothing-to-convert apart from a failure (WK-165)", async () => {
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({ mode: "convert_stats", status: "failed", last_error: "The entry text did not contain any stats to convert." }),
    );
    api.discardLoreDraft.mockResolvedValue(null);
    api.startLoreDraft.mockResolvedValue(draftOf({ mode: "generate_statblock", status: "generating" }));
    renderAt();
    expect(await screen.findByText("There were no stats in the text to convert")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Write a stat block" }));
    await waitFor(() =>
      expect(api.startLoreDraft).toHaveBeenCalledWith("c1", "entry-1", { mode: "generate_statblock" }),
    );
  });
});

describe("stat drafts", () => {
  const SCHEMA = {
    definition: {
      npc: {
        groups: [
          {
            key: "defense",
            label: "Defense",
            fields: [
              { key: "ac", label: "AC", type: "int" },
              { key: "hp", label: "HP", type: "int" },
            ],
          },
        ],
      },
    },
  };

  it("shows each converted field with how sure it is and where it came from (WK-172)", async () => {
    schemaApi.fetchGameSystemSchema.mockResolvedValue(SCHEMA);
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({
        mode: "convert_stats",
        current_stats: { values: { ac: 19, hp: 45 }, visibility: "gm" },
        current_stats_notes: [{ key: "ac", confidence: "high", source: "from “AC 19” in the text" }],
      }),
    );
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Odile Marsh, in Pathfinder 2e" })).toBeInTheDocument();
    expect(await screen.findByLabelText("AC")).toHaveValue(19);
    expect(screen.getByText("sure · from “AC 19” in the text")).toBeInTheDocument();
    expect(screen.getByText("The page’s text, unchanged")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("HP"), { target: { value: "50" } });
    await waitFor(() =>
      expect(api.patchLoreDraft).toHaveBeenCalledWith(
        "c1",
        "entry-1",
        "d-1",
        expect.objectContaining({ current_stats: { values: { ac: 19, hp: 50 }, visibility: "gm" } }),
      ),
    );
  });

  it("shows the stored names when the game system's fields did not load (WK-174)", async () => {
    schemaApi.fetchGameSystemSchema.mockRejectedValue(new Error("down"));
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({ mode: "generate_statblock", current_stats: { values: { ac: 20 }, visibility: "gm" } }),
    );
    renderAt();
    expect(await screen.findByText(/field names didn’t load, so these are shown as they’re stored/)).toBeInTheDocument();
    expect(screen.getByText("ac")).toBeInTheDocument();
  });

  it("names a block staged for the page's sheet by the sheet's own labels (lane 11 PR 7)", async () => {
    schemaApi.fetchGameSystemSchema.mockResolvedValue(SCHEMA);
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({
        mode: "generate_statblock",
        current_stats: {
          kind: "sheet_draft",
          system: "pf2e",
          values: { ac: 21, strikes: [{ name: "Cutlass", attack: 13, damage: "1d8+6" }] },
          labels: { ac: "AC", strikes: "Strikes" },
          visibility: "gm",
        },
      }),
    );
    renderAt();
    expect(await screen.findByText("Strikes")).toBeInTheDocument();
    expect(screen.getByText("Cutlass 13 1d8+6")).toBeInTheDocument();
    expect(screen.getByText("21")).toBeInTheDocument();
    // The old schema's form isn't offered for it, so nothing is patched back.
    expect(screen.queryByRole("spinbutton")).not.toBeInTheDocument();
  });

  it("edits a loose stat block row by row, with who sees each (WK-175)", async () => {
    api.fetchLoreDraft.mockResolvedValue(
      draftOf({ mode: "generate_statblock", current_sidebar_fields: [{ label: "AC", value: "20", visibility: "gm" }] }),
    );
    renderAt();
    const sees = await screen.findByLabelText("Who sees it");
    await userEvent.selectOptions(sees, "public");
    await waitFor(() =>
      expect(api.patchLoreDraft).toHaveBeenCalledWith(
        "c1",
        "entry-1",
        "d-1",
        expect.objectContaining({ current_sidebar_fields: [{ label: "AC", value: "20", visibility: "public" }] }),
      ),
    );
  });

  it("says when no rows were written (WK-175)", async () => {
    api.fetchLoreDraft.mockResolvedValue(draftOf({ mode: "generate_statblock", current_sidebar_fields: [] }));
    renderAt();
    expect(await screen.findByText("No stat rows were written. Add them yourself, or send it back.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a row" })).toBeInTheDocument();
  });
});
