/**
 * Editor — the wiki's editor and a new page (WIKI-7, WIKI-8, lane 8 PR P3).
 *
 * The first block is the one that matters: **a save is the writer's own
 * copy, edited, and nothing else.** The mock server hands Priya the copy
 * `render_for` would (no GM block) and Dana hers (with it); each save must
 * send back exactly what that reader was given, with her edit, and the two
 * payloads must differ — so the test cannot pass on a fixture that was never
 * filtered. Putting the GM's block back is the server's job
 * (`merge_edit`, pinned in `tests/wiki/test_wiki_links_api.py`).
 */

import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import Editor from "./Editor.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreSection: vi.fn(),
  fetchLoreOwners: vi.fn(),
  fetchWikiSettings: vi.fn(),
  fetchWikiTemplates: vi.fn(),
  updateLoreEntry: vi.fn(),
  createLoreEntry: vi.fn(),
  replaceLoreOwners: vi.fn(),
  createRelationship: vi.fn(),
  uploadLoreAttachment: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

let mockUser = { id: "u-dana" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));

const MEMBERS = [
  { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock", characters: [] },
  {
    user_id: "u-priya",
    role: "player",
    display_name: "Priya Raghunathan",
    characters: [{ id: "c-ossian", name: "Ossian Vale", is_active: true }],
  },
];

/** What the server stores, and what `render_for` gives each reader. */
const GM_COPY = "Odile surveys the coast.\n\n:::gm\nShe reports to Mercy Adlam.\n:::\n\nShe keeps a ledger.";
const PRIYA_COPY = "Odile surveys the coast.\n\nShe keeps a ledger.";

const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Odile Marsh",
  pronouns: "she/her",
  sidebar_fields: [
    { id: "f1", label: "Works for", value: "The Tidewatch Company", visibility: "public" },
    // A named party's fact: its `party_id` is nothing the picker can say.
    { id: "f2", label: "Owes", value: "Forty crowns", audience: { kind: "party", party_id: "p-2", people: [] } },
  ],
  timeline_events: [],
  aliases: [],
  audience: { kind: "table" },
  can_edit: true,
  can_edit_relationships: true,
  edit_as: "edit",
  version_id: "v1",
  sections: [
    { index: 0, level: 0, title: "" },
    { index: 1, level: 2, title: "Wants" },
  ],
  unidentified: false,
  updated_at: "2026-09-28T10:00:00Z",
};

function article(entry) {
  return { entry, relationships: [], sessions: [], links: [], references: [], mentioned_in: [] };
}

function setup({ who = "gm", entry = {}, path = "/campaigns/campaign-1/wiki/entry-1/edit", settings = {}, dataRouter = false } = {}) {
  mockUser = { id: who === "gm" ? "u-dana" : "u-priya" };
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: who === "gm" ? "gm" : "player" }]);
  api.fetchCampaign.mockResolvedValue({ id: "campaign-1", game_system_ref: null });
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchLoreEntries.mockResolvedValue([
    { id: "entry-1", title: "Odile Marsh", entry_type: "npc", aliases: [] },
    { id: "entry-2", title: "Kettlebridge", entry_type: "settlement", aliases: [] },
  ]);
  api.fetchLoreOwners.mockResolvedValue([]);
  api.fetchWikiSettings.mockResolvedValue({ edit_mode: "own_pages", viewer_may_create: "edit", ...settings });
  api.fetchWikiTemplates.mockResolvedValue([
    { entry_type: "npc", text: "## Appearance\n\n## Wants", is_default: true },
    { entry_type: "settlement", text: "## Who lives there", is_default: true },
  ]);
  const text = who === "gm" ? GM_COPY : PRIYA_COPY;
  api.fetchLoreEntry.mockResolvedValue(article({ ...ENTRY, text, ...entry }));
  if (dataRouter) {
    // A data router is the only place the leave guard is live.
    const router = createMemoryRouter(
      [
        { path: "/campaigns/:id/wiki/new", element: <Editor /> },
        { path: "/campaigns/:id/wiki/:entryId", element: <p>The article</p> },
      ],
      { initialEntries: [path] },
    );
    render(<RouterProvider router={router} />);
    return router;
  }
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/new" element={<Editor />} />
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
        <Route path="/campaigns/:id/wiki/:entryId" element={<p>The article</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

const source = () => screen.findByRole("textbox", { name: "Page source (Markdown)" });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
});

describe("Editor — a save is the writer's own copy, edited (the one rule)", () => {
  it("reads the page fresh and as herself, never as someone else", async () => {
    setup({ who: "gm" });
    await source();
    expect(api.fetchLoreEntry).toHaveBeenCalledWith("campaign-1", "entry-1", { fresh: true });
    for (const call of api.fetchLoreEntry.mock.calls) {
      expect(call[2]).not.toHaveProperty("asUser");
      expect(call[2]).not.toHaveProperty("asCharacter");
    }
  });

  it("sends Priya's copy back with her edit — and nothing she was never given", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, text: PRIYA_COPY.replace("ledger.", "ledger, bound in sealskin."), version_id: "v2" });
    setup({ who: "player" });
    const box = await source();
    expect(box).toHaveValue(PRIYA_COPY);

    const edited = PRIYA_COPY.replace("ledger.", "ledger, bound in sealskin.");
    fireEvent.change(box, { target: { value: edited } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(1));
    const [, , body] = api.updateLoreEntry.mock.calls[0];
    expect(body).toEqual({ base_version_id: "v1", text: edited });
    expect(body.text).not.toContain("Mercy");
    expect(body.text).not.toContain(":::gm");
  });

  it("sends Dana's copy back with her edit, her GM block in it as she was given it", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, text: GM_COPY, version_id: "v2" });
    setup({ who: "gm" });
    const box = await source();
    const edited = GM_COPY.replace("ledger.", "ledger, bound in sealskin.");
    fireEvent.change(box, { target: { value: edited } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(1));
    const [, , body] = api.updateLoreEntry.mock.calls[0];
    expect(body).toEqual({ base_version_id: "v1", text: edited });
    // The two readers' saves differ exactly by what each was given.
    expect(body.text).toContain(":::gm\nShe reports to Mercy Adlam.\n:::");
    expect(body.text).not.toBe(PRIYA_COPY.replace("ledger.", "ledger, bound in sealskin."));
  });

  it("sends an untouched fact back exactly as it came, named party and all", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, text: GM_COPY, version_id: "v2" });
    setup({ who: "gm" });
    await source();
    const value = screen.getByDisplayValue("The Tidewatch Company");
    fireEvent.change(value, { target: { value: "The Tidewatch Company, Lowmoor office" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(1));
    const [, , body] = api.updateLoreEntry.mock.calls[0];
    expect(body.text).toBeUndefined();
    expect(body.sidebar_fields).toEqual([
      { id: "f1", label: "Works for", value: "The Tidewatch Company, Lowmoor office", visibility: "public" },
      { id: "f2", label: "Owes", value: "Forty crowns", audience: { kind: "party", party_id: "p-2", people: [] } },
    ]);
  });

  it("offers nothing to save until something changed", async () => {
    setup({ who: "player" });
    await source();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });
});

describe("Editor — a save refused for a blank box (#1723)", () => {
  it("goes to the box and marks it until it is filled", async () => {
    setup({ who: "gm" });
    await source();
    fireEvent.change(screen.getByDisplayValue("Forty crowns"), { target: { value: "" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const why = await screen.findByText("This fact needs a value.");
    const box = why.closest("li").querySelector("[aria-invalid=true]");
    expect(box).toHaveAccessibleDescription("This fact needs a value.");
    await waitFor(() => expect(box).toHaveFocus());
    expect(api.updateLoreEntry).not.toHaveBeenCalled();

    await userEvent.type(box, "Fifty crowns");
    expect(screen.queryByText("This fact needs a value.")).toBeNull();
    expect(box).not.toHaveAttribute("aria-invalid", "true");
  });
});

describe("Editor — someone else saved (IS-049)", () => {
  const conflict = (current) =>
    Object.assign(new Error("Dana saved this page while you were editing. Wayside Table didn't save over it."), {
      status: 409,
      body: { detail: "Dana saved this page while you were editing. Wayside Table didn't save over it.", current },
    });

  it("shows both, and Keep mine saves her copy again over the version she has now seen", async () => {
    const theirs = { ...ENTRY, text: `${PRIYA_COPY}\n\nShe was seen at Lowmoor.`, version_id: "v2" };
    api.updateLoreEntry.mockRejectedValueOnce(conflict(theirs)).mockResolvedValueOnce({ ...theirs, version_id: "v3" });
    setup({ who: "player" });
    const box = await source();
    const mine = PRIYA_COPY.replace("coast.", "coast, and the marsh.");
    fireEvent.change(box, { target: { value: mine } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(/Dana saved this page while you were editing/)).toBeInTheDocument();
    expect(within(alert).getByText(/She was seen at Lowmoor/)).toBeInTheDocument();

    await userEvent.click(within(alert).getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    const [, , body] = api.updateLoreEntry.mock.calls[1];
    expect(body).toEqual({ base_version_id: "v2", text: mine });
  });

  it("Use theirs puts the page as it now is in the editor", async () => {
    const theirs = { ...ENTRY, text: `${PRIYA_COPY}\n\nShe was seen at Lowmoor.`, version_id: "v2" };
    api.updateLoreEntry.mockRejectedValueOnce(conflict(theirs));
    setup({ who: "player" });
    const box = await source();
    fireEvent.change(box, { target: { value: "Mine." } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: "Use theirs" }));
    expect(await source()).toHaveValue(theirs.text);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it.each(["Keep mine", "Use theirs", "Merge by hand"])("%s puts the keyboard back in the text (#1723)", async (press) => {
    const theirs = { ...ENTRY, text: `${PRIYA_COPY}\n\nShe was seen at Lowmoor.`, version_id: "v2" };
    api.updateLoreEntry.mockRejectedValueOnce(conflict(theirs)).mockResolvedValue({ ...theirs, version_id: "v3" });
    setup({ who: "player" });
    fireEvent.change(await source(), { target: { value: "Mine." } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: press }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Page source (Markdown)" })).toHaveFocus());
  });

  // Dana changed the facts and the pronouns; Priya only the text (#1715).
  const danas = {
    ...ENTRY,
    text: PRIYA_COPY,
    pronouns: "they/them",
    sidebar_fields: [{ ...ENTRY.sidebar_fields[0], value: "Nobody" }],
    version_id: "v2",
  };
  it.each(["Keep mine", "Merge by hand"])("%s leaves what she never changed as it now is", async (press) => {
    api.updateLoreEntry.mockRejectedValueOnce(conflict(danas)).mockResolvedValueOnce({ ...danas, version_id: "v3" });
    setup({ who: "player" });
    fireEvent.change(await source(), { target: { value: "Mine." } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: press }));
    if (press === "Merge by hand") await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    expect(api.updateLoreEntry.mock.calls[1][2]).toEqual({ base_version_id: "v2", text: "Mine." });
  });

  it("says what both changed, and keeps hers", async () => {
    api.updateLoreEntry.mockRejectedValueOnce(conflict(danas)).mockResolvedValueOnce({ ...danas, version_id: "v3" });
    setup({ who: "player" });
    await source();
    fireEvent.change(screen.getByDisplayValue("she/her"), { target: { value: "xe/xem" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/You both changed the pronouns\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    expect(api.updateLoreEntry.mock.calls[1][2]).toEqual({ base_version_id: "v2", pronouns: "xe/xem" });
  });

  it("changes put back from this device keep only what was typed", async () => {
    setup({ who: "player" });
    fireEvent.change(await source(), { target: { value: "Mine." } });
    const kept = "qb:wiki-draft:campaign-1:u-priya:entry-1";
    await waitFor(() => expect(localStorage.getItem(kept)).toContain("Mine."));
    cleanup();
    setup({ who: "player", entry: danas });
    api.updateLoreEntry.mockRejectedValueOnce(conflict(danas)).mockResolvedValueOnce({ ...danas, version_id: "v3" });
    await userEvent.click(await screen.findByRole("button", { name: "Put them back" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    expect(api.updateLoreEntry.mock.calls[0][2]).toEqual({ base_version_id: "v1", text: "Mine." });
    expect(api.updateLoreEntry.mock.calls[1][2]).toEqual({ base_version_id: "v2", text: "Mine." });
  });

  it("Ctrl+S twice saves once (#1715)", async () => {
    let answer;
    api.updateLoreEntry.mockReturnValue(new Promise((ok) => (answer = ok)));
    setup({ who: "player" });
    const box = await source();
    fireEvent.change(box, { target: { value: "Mine." } });
    fireEvent.keyDown(box, { key: "s", ctrlKey: true });
    fireEvent.keyDown(box, { key: "s", ctrlKey: true });
    await act(async () => answer({ ...ENTRY, text: "Mine.", version_id: "v2" }));
    expect(api.updateLoreEntry).toHaveBeenCalledTimes(1);
  });

  it("Ctrl+S twice makes a new page once (#1715)", async () => {
    api.createLoreEntry.mockResolvedValue({ id: "made" });
    setup({ path: "/campaigns/campaign-1/wiki/new?title=Lowmoor" });
    const box = await source();
    fireEvent.keyDown(box, { key: "s", ctrlKey: true });
    fireEvent.keyDown(box, { key: "s", ctrlKey: true });
    expect(await screen.findByText("The article")).toBeInTheDocument();
    expect(api.createLoreEntry).toHaveBeenCalledTimes(1);
  });
});

describe("Editor — one section (IS-048)", () => {
  const WANTS = "## Wants\n\nThe ledger, and a map.\n";
  const editWants = async (sections) => {
    api.fetchLoreSection.mockResolvedValue({ index: 1, level: 2, title: "Wants", text: "## Wants\n\nThe ledger.\n", version_id: "v1" });
    const now = { ...ENTRY, text: "The page as Dana left it.", version_id: "v2", sections };
    api.updateLoreEntry
      .mockRejectedValueOnce(Object.assign(new Error("Dana saved."), { status: 409, body: { detail: "Dana saved.", current: now } }))
      .mockResolvedValueOnce({ ...now, version_id: "v3" });
    setup({ who: "player", path: "/campaigns/campaign-1/wiki/entry-1/edit?section=1" });
    const box = await source();
    await waitFor(() => expect(box).toHaveValue("## Wants\n\nThe ledger.\n"));
    fireEvent.change(box, { target: { value: WANTS } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(await screen.findByRole("button", { name: "Keep mine" }));
  };

  it("Keep mine saves over her own section, wherever it now is (#1715)", async () => {
    await editWants([...ENTRY.sections.slice(0, 1), { index: 1, level: 2, title: "Appearance" }, { index: 2, level: 2, title: "Wants" }]);
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    expect(api.updateLoreEntry.mock.calls[1][2]).toEqual({ base_version_id: "v2", section: 2, text: WANTS });
  });

  it("opens the whole page with her text beside it when her section is gone", async () => {
    await editWants([...ENTRY.sections.slice(0, 1), { index: 1, level: 2, title: "Appearance" }]);
    expect(await screen.findByText("What you wrote in “Wants”, to copy in")).toBeInTheDocument();
    expect(screen.getByText(/The ledger, and a map/)).toBeInTheDocument();
    expect(await source()).toHaveValue(PRIYA_COPY);
    expect(api.updateLoreEntry).toHaveBeenCalledTimes(1);
  });

  it("edits one heading's section and saves only it", async () => {
    api.fetchLoreSection.mockResolvedValue({ index: 1, level: 2, title: "Wants", text: "## Wants\n\nThe ledger.\n", version_id: "v1" });
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, text: PRIYA_COPY, version_id: "v2" });
    setup({ who: "player", path: "/campaigns/campaign-1/wiki/entry-1/edit?section=1" });
    const box = await source();
    await waitFor(() => expect(box).toHaveValue("## Wants\n\nThe ledger.\n"));
    expect(screen.getByText(/Editing 1 section/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /Name/ })).not.toBeInTheDocument();

    fireEvent.change(box, { target: { value: "## Wants\n\nThe ledger, and a map.\n" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(1));
    expect(api.updateLoreEntry.mock.calls[0][2]).toEqual({
      base_version_id: "v1",
      section: 1,
      text: "## Wants\n\nThe ledger, and a map.\n",
    });
  });
});

describe("Editor — kept on this device (IS-047)", () => {
  it("keeps a copy per person, so another person on this computer is never offered it", async () => {
    // Dana's unsaved copy, GM block and all, left on a shared computer.
    localStorage.setItem(
      "qb:wiki-draft:campaign-1:u-dana:entry-1",
      JSON.stringify({ draft: { text: `${GM_COPY}\n\nDana's note.` }, baseVersionId: "v1" }),
    );
    setup({ who: "player" });
    await source();
    expect(screen.queryByText(/You have changes to this page on this device/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Mercy/)).not.toBeInTheDocument();
  });

  it("offers the writer's own copy back", async () => {
    setup({ who: "player" });
    const box = await source();
    fireEvent.change(box, { target: { value: `${PRIYA_COPY}\n\nNot saved yet.` } });
    await waitFor(() => expect(localStorage.getItem("qb:wiki-draft:campaign-1:u-priya:entry-1")).toContain("Not saved yet."));
  });

  describe("a new page (#1716)", () => {
    const KEY = "qb:wiki-draft:campaign-1:u-dana:new";
    const NEW = "/campaigns/campaign-1/wiki/new";
    const kept = { draft: { title: "Lowmoor", text: "Reeds and fog.", entryType: "settlement", sidebarFields: [], timelineEvents: [], aliases: [], audience: { kind: "table" } } };
    const TITLE = "You have an unfinished new page on this device";
    const wait = () => act(() => new Promise((resolve) => setTimeout(resolve, 1500)));

    it("offers the unfinished page back, and puts it back", async () => {
      localStorage.setItem(KEY, JSON.stringify(kept));
      setup({ path: NEW });
      expect(await screen.findByText(TITLE)).toBeInTheDocument();
      expect(screen.getByText("“Lowmoor” was never created.")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Put it back" }));
      expect(await source()).toHaveValue("Reeds and fog.");
      expect(screen.getByDisplayValue("Lowmoor")).toBeInTheDocument();
      expect(screen.queryByText(TITLE)).not.toBeInTheDocument();
    });

    it("leaves the kept page alone while it is still on offer", async () => {
      localStorage.setItem(KEY, JSON.stringify(kept));
      setup({ path: NEW });
      fireEvent.change(await source(), { target: { value: "Another page." } });
      await wait();
      expect(JSON.parse(localStorage.getItem(KEY))).toEqual(kept);
      // Thrown away, the page being written takes its place.
      await userEvent.click(screen.getByRole("button", { name: "Throw it away" }));
      await waitFor(() => expect(localStorage.getItem(KEY)).toContain("Another page."), { timeout: 3000 });
    });

    it("keeps it when a different page is created", async () => {
      localStorage.setItem(KEY, JSON.stringify(kept));
      api.createLoreEntry.mockResolvedValue({ id: "entry-9", title: "Halvard Crane" });
      setup({ path: `${NEW}?title=Halvard%20Crane` });
      await source();
      await userEvent.click(screen.getByRole("button", { name: "Create the page" }));
      await waitFor(() => expect(api.createLoreEntry).toHaveBeenCalled());
      await screen.findByText("The article");
      expect(JSON.parse(localStorage.getItem(KEY))).toEqual(kept);
    });
  });

  it("drops the copy once the page is saved", async () => {
    const key = "qb:wiki-draft:campaign-1:u-priya:entry-1";
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, text: "Saved.", version_id: "v2" });
    setup({ who: "player" });
    fireEvent.change(await source(), { target: { value: "Saved." } });
    await waitFor(() => expect(localStorage.getItem(key)).toContain("Saved."), { timeout: 3000 });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(localStorage.getItem(key)).toBeNull());
  });
});

describe("Editor — names (D72), suggestions (IS-054) and who may edit (WK-092)", () => {
  it("says what the two pages will be called, and one press does it", async () => {
    api.updateLoreEntry
      .mockRejectedValueOnce(
        Object.assign(new Error("Another page is already called Kettlebridge."), {
          status: 409,
          body: {
            detail: "Another page is already called Kettlebridge.",
            clash: {
              id: "entry-2",
              title: "Kettlebridge",
              entry_type: "settlement",
              suggested_title: "Kettlebridge (npc)",
              suggested_other_title: "Kettlebridge (settlement)",
            },
          },
        }),
      )
      .mockResolvedValueOnce({ ...ENTRY, title: "Kettlebridge (npc)", text: GM_COPY, version_id: "v2" });
    setup({ who: "gm" });
    await source();
    fireEvent.change(screen.getByRole("textbox", { name: /Name/ }), { target: { value: "Kettlebridge" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("There is already a page called Kettlebridge")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Call them that" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalledTimes(2));
    expect(api.updateLoreEntry.mock.calls[1][2]).toMatchObject({
      title: "Kettlebridge",
      rewrite_links: true,
      name_clash: { title: "Kettlebridge (npc)", other_title: "Kettlebridge (settlement)" },
    });
  });

  it("asks what happens to the old name only once the name has changed, and sends the choice", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, title: "Odile Vance", text: GM_COPY, version_id: "v2" });
    setup({ who: "gm" });
    await source();
    expect(screen.queryByRole("group", { name: /What happens to/ })).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: /Name/ }), { target: { value: "Odile Vance" } });
    const group = screen.getByRole("group", { name: /What happens to “Odile Marsh”/ });
    expect(within(group).getByRole("radio", { name: /Another name for the same thing/ })).toBeChecked();
    await userEvent.click(within(group).getByRole("radio", { name: /A name change/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(api.updateLoreEntry.mock.calls[0][2]).toMatchObject({
      title: "Odile Vance",
      rename_kind: "former",
      keep_old_title: true,
    });
  });

  it("sends the plain alias by default, and none when the old name is dropped", async () => {
    api.updateLoreEntry.mockResolvedValue({ ...ENTRY, title: "Odile Vance", text: GM_COPY, version_id: "v2" });
    setup({ who: "gm" });
    await source();
    fireEvent.change(screen.getByRole("textbox", { name: /Name/ }), { target: { value: "Odile Vance" } });
    await userEvent.click(screen.getByRole("radio", { name: /Drop the old name/ }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateLoreEntry).toHaveBeenCalled());
    expect(api.updateLoreEntry.mock.calls[0][2]).toMatchObject({ rename_kind: "none", keep_old_title: false });
  });

  it("where players suggest, her save goes to the GM and the page is as it was", async () => {
    api.updateLoreEntry.mockResolvedValue({ detail: "Sent", suggested: true });
    setup({ who: "player", entry: { can_edit: false, edit_as: "suggest" } });
    const box = await source();
    expect(screen.getByText("A GM decides whether it goes in")).toBeInTheDocument();
    fireEvent.change(box, { target: { value: `${PRIYA_COPY}\n\nShe hums.` } });
    await userEvent.click(screen.getByRole("button", { name: "Suggest it" }));
    expect(await screen.findByRole("heading", { name: "Sent to the GM" })).toBeInTheDocument();
    expect(api.updateLoreEntry.mock.calls[0][2]).toEqual({ base_version_id: "v1", text: `${PRIYA_COPY}\n\nShe hums.` });
  });

  it("says why there is no editor, without a copy of the page", async () => {
    setup({ who: "player", entry: { can_edit: false, edit_as: null } });
    expect(await screen.findByRole("heading", { name: "You can read this page, not change it" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Page source (Markdown)" })).not.toBeInTheDocument();
  });

  it("keeps a player off the name of an item the party hasn't identified (IS-122)", async () => {
    setup({ who: "player", entry: { unidentified: true, title: "A green-glass ring" } });
    await source();
    expect(screen.getByRole("textbox", { name: /Name/ })).toBeDisabled();
  });
});

describe("Editor — the rest of the page", () => {
  it("looks for links, and says so when there are none", async () => {
    setup({ who: "gm" });
    await source();
    await userEvent.click(screen.getByRole("button", { name: "Look for links" }));
    expect(screen.getByText(/None to add/)).toBeInTheDocument();
  });

  it("offers a link to a page named in the text, and links it", async () => {
    setup({ who: "gm", entry: { text: "She was born in Kettlebridge." } });
    await source();
    await userEvent.click(screen.getByRole("button", { name: "Look for links" }));
    await userEvent.click(await screen.findByRole("button", { name: "Link it" }));
    expect(await source()).toHaveValue("She was born in [[Kettlebridge]].");
  });

  it("gives a GM relationships and, on a player's character, who plays them", async () => {
    setup({ who: "gm", entry: { entry_type: "player_character", title: "Ossian Vale" } });
    await source();
    expect(screen.getByRole("heading", { name: "Relationships" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Who plays them" })).toBeInTheDocument();
  });

  it("points a GM at the sheet on an NPC that has one, with no stat form (lane 11 PR 13)", async () => {
    setup({ who: "gm", entry: { sheet: { id: "sheet-1" } } });
    await source();
    expect(screen.getByRole("heading", { name: "Stat block" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the sheet" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1/sheet",
    );
    expect(screen.queryByRole("button", { name: "Make a sheet" })).not.toBeInTheDocument();
  });

  it("offers a GM a sheet on an NPC that has none, and gives a player nothing", async () => {
    setup({ who: "gm" });
    await source();
    expect(screen.getByRole("button", { name: "Make a sheet" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open the sheet" })).not.toBeInTheDocument();
  });

  it("keeps the Save row after every section, so its sticky container spans them all (#1023)", async () => {
    setup({ who: "gm", entry: { entry_type: "player_character", title: "Ossian Vale" } });
    await source();
    const row = screen.getByRole("button", { name: "Save" }).closest(".ed-actions");
    const doc = row.parentElement;
    expect(doc.lastElementChild).toBe(row);
    const rel = screen.getByRole("heading", { name: "Relationships" });
    expect(row.compareDocumentPosition(rel) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  });

  it("gives a player no stat block section", async () => {
    setup({ who: "player", entry: { sheet: { id: "sheet-1" } } });
    await source();
    expect(screen.queryByRole("heading", { name: "Stat block" })).not.toBeInTheDocument();
  });

  it("gives a player neither the GM block button nor who sees the page", async () => {
    setup({ who: "player" });
    await source();
    expect(screen.queryByRole("button", { name: "GM-only block" })).not.toBeInTheDocument();
    expect(screen.queryByText("Who sees this page")).not.toBeInTheDocument();
    expect(screen.getByText(/You are editing what players can see/)).toBeInTheDocument();
  });

  it("◐ opens lane 7's picker, characters first, and writes the block for whoever was chosen", async () => {
    setup({ who: "gm", entry: { text: "Plain." } });
    const box = await source();
    box.setSelectionRange(6, 6);
    await userEvent.click(screen.getByRole("button", { name: "A block for some people" }));
    const dialog = await screen.findByRole("dialog", { name: "Who is this block for?" });
    await userEvent.click(within(dialog).getByRole("radio", { name: /Chosen people/ }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Ossian Vale/ }));
    await userEvent.click(screen.getByRole("button", { name: "Add the block" }));
    expect(await source()).toHaveValue("Plain.\n\n:::for Ossian Vale\n\n:::\n");
  });

  it("GMs only is one press", async () => {
    setup({ who: "gm", entry: { text: "" } });
    await source();
    await userEvent.click(screen.getByRole("button", { name: "GM-only block" }));
    expect(await source()).toHaveValue(":::gm\n\n:::\n");
  });

  it("autocompletes a [[ link from the pages this reader can see", async () => {
    setup({ who: "gm" });
    const box = await source();
    fireEvent.change(box, { target: { value: "Making for [[Kettle", selectionEnd: 19 } });
    fireEvent.select(box);
    const list = await screen.findByRole("listbox", { name: "Link to a page" });
    expect(within(list).getByRole("option", { name: /Kettlebridge/ })).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await source()).toHaveValue("Making for [[Kettlebridge]]");
  });
});

describe("Editor — a new page (WIKI-8)", () => {
  it("starts from the kind's template, with the name a dashed link brought", async () => {
    setup({ who: "gm", path: "/campaigns/campaign-1/wiki/new?title=Halvard%20Crane" });
    expect(await source()).toHaveValue("## Appearance\n\n## Wants");
    expect(screen.getByRole("textbox", { name: /Name/ })).toHaveValue("Halvard Crane");
  });

  it("takes the new kind's template if nothing was written, and keeps what was", async () => {
    setup({ who: "gm", path: "/campaigns/campaign-1/wiki/new" });
    await source();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "settlement");
    expect(await source()).toHaveValue("## Who lives there");
    fireEvent.change(await source(), { target: { value: "## Who lives there\n\nBargemen." } });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Kind" }), "npc");
    expect(await source()).toHaveValue("## Who lives there\n\nBargemen.");
  });

  it("creates the page and opens it", async () => {
    api.createLoreEntry.mockResolvedValue({ id: "entry-9" });
    setup({ who: "gm", path: "/campaigns/campaign-1/wiki/new?title=Halvard%20Crane" });
    await source();
    await userEvent.click(screen.getByRole("button", { name: "Create the page" }));
    await waitFor(() => expect(api.createLoreEntry).toHaveBeenCalledTimes(1));
    expect(api.createLoreEntry.mock.calls[0][1]).toEqual({
      entry_type: "npc",
      title: "Halvard Crane",
      pronouns: null,
      body: "## Appearance\n\n## Wants",
      sidebar_fields: [],
      timeline_events: [],
    });
    expect(await screen.findByText("The article")).toBeInTheDocument();
  });

  it("opens the page it made without asking to leave", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    api.createLoreEntry.mockResolvedValue({ id: "entry-9" });
    const router = setup({ who: "gm", path: "/campaigns/campaign-1/wiki/new", dataRouter: true });
    await source();
    await userEvent.type(screen.getByRole("textbox", { name: /Name/ }), "Thistle");
    await userEvent.click(screen.getByRole("button", { name: "Create the page" }));
    expect(await screen.findByText("The article")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/campaigns/campaign-1/wiki/entry-9");
    expect(confirm).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it("tells a player where only the GMs write, and where to go instead", async () => {
    setup({ who: "player", path: "/campaigns/campaign-1/wiki/new", settings: { viewer_may_create: null } });
    expect(await screen.findByRole("heading", { name: "New pages are the GM’s to write" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the wiki" })).toHaveAttribute("href", "/campaigns/campaign-1/wiki");
  });

  it("where players suggest, sends her new page to the queue", async () => {
    api.createLoreEntry.mockResolvedValue({ detail: "Sent", suggested: true });
    setup({ who: "player", path: "/campaigns/campaign-1/wiki/new?title=The%20ferryman%27s%20dog", settings: { viewer_may_create: "suggest" } });
    await source();
    await userEvent.click(screen.getByRole("button", { name: "Suggest this page" }));
    expect(await screen.findByRole("heading", { name: "Sent to the GM" })).toBeInTheDocument();
    expect(api.createLoreEntry.mock.calls[0][1]).not.toHaveProperty("audience");
  });
});

describe("Editor — who can add pictures and files, and Bring it in (#1181)", () => {
  const PICTURE_BUTTON = { name: "Add a picture · or paste one" };

  it("offers a player the picture button and Bring it in where everyone who can edit may add pictures", async () => {
    setup({ who: "player", entry: { text: "A wren.\n\n![wren](https://example.com/wren.png)" } });
    await source();
    expect(screen.getByRole("button", PICTURE_BUTTON)).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Pictures on other sites" })).toBeInTheDocument();
    expect(screen.getByText("Bringing a picture in copies it to this server.")).toBeInTheDocument();
  });

  it("takes every picture control away from a player where only the GMs add pictures", async () => {
    setup({
      who: "player",
      settings: { media_add_mode: "gm_only" },
      entry: { text: "A wren.\n\n![wren](https://example.com/wren.png)", image_url: "/api/campaigns/campaign-1/files/f1" },
    });
    await source();
    await waitFor(() => expect(screen.queryByRole("button", PICTURE_BUTTON)).not.toBeInTheDocument());
    expect(screen.queryByRole("group", { name: "Pictures on other sites" })).not.toBeInTheDocument();
    expect(screen.queryByText("Choose a picture")).not.toBeInTheDocument();
    expect(screen.queryByText("Change it")).not.toBeInTheDocument();
  });

  it("keeps them for a GM whatever the setting says", async () => {
    setup({ who: "gm", settings: { media_add_mode: "gm_only" }, entry: { text: "![wren](https://example.com/wren.png)" } });
    await source();
    expect(screen.getByRole("button", PICTURE_BUTTON)).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Pictures on other sites" })).toBeInTheDocument();
  });

  it("offers no fetch to a player whose edit would only be a suggestion", async () => {
    setup({
      who: "player",
      entry: { edit_as: "suggest", can_edit: false, text: "![wren](https://example.com/wren.png)" },
    });
    await source();
    expect(screen.queryByRole("group", { name: "Pictures on other sites" })).not.toBeInTheDocument();
  });

  it("offers no fetch on a page that is not made yet", async () => {
    setup({ who: "gm", path: "/campaigns/campaign-1/wiki/new?title=Wren" });
    await source();
    expect(screen.queryByRole("group", { name: "Pictures on other sites" })).not.toBeInTheDocument();
  });
});

it("says so when the reader's role could not be read, and tries again (#1722)", async () => {
  setup({ who: "gm" });
  cleanup();
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  render(
    <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/edit"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/edit" element={<Editor />} />
      </Routes>
    </MemoryRouter>,
  );
  expect(await screen.findByText("The editor didn’t open")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await source()).toBeInTheDocument();
});
