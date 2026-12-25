/**
 * Handouts (WIKI-14, lane 8 page P6, #734).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Handouts from "./Handouts.jsx";
import Article from "./Article.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
  createLoreEntry: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreDraft: vi.fn(),
  uploadLoreAttachment: vi.fn(),
}));
const handoutsApi = vi.hoisted(() => ({
  fetchAttachments: vi.fn(),
  fetchHandoutReveals: vi.fn(),
  fetchMyHandouts: vi.fn(),
  createHandoutReveal: vi.fn(),
  revokeHandoutReveal: vi.fn(),
  fetchWikiSettings: vi.fn(),
}));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/handouts.js", () => handoutsApi);
vi.mock("../../api/sessions.js", () => sessionsApi);
vi.mock("../../api/discussions.js", () => discussionsApi);
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: api.me } }) }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c1", entryId: "map" }) };
});

const GMS = [{ user_id: "u-dana", name: "Dana Whitlock" }];
const TABLE = { kind: "table", people: [], by: "players", gms: GMS };
const BASTIAN = {
  kind: "chosen",
  by: "characters",
  people: [{ character_id: "ch-b", name: "Bastian Crowe", played_by: { user_id: "u-tomas", name: "Tomás" } }],
  gms: GMS,
};

const MAP = { id: "map", title: "The ledger’s map", entry_type: "document", audience: { kind: "gm", people: [], gms: GMS }, text: "" };
const ACCORD = { id: "accord", title: "The Amberwake Accord", entry_type: "document", audience: TABLE, text: "" };
const POSTER = { id: "poster", title: "Wanted: five strangers", entry_type: "document", audience: { kind: "gm", people: [], gms: GMS }, text: "" };
const PLAIN = { id: "plain", title: "Tidewatch minutes", entry_type: "document", audience: TABLE, text: "" };

const SESSIONS = [
  { id: "s13", number: 13, title: "The Drowned Halls", status: "completed" },
  { id: "s6", number: 6, title: "The Amberwake Accord", status: "completed" },
  { id: "s14", number: 14, title: null, status: "in_progress" },
];

const ATT = {
  map: [{ id: "f-map", kind: "image", bytes: 10, pages: null }],
  accord: [{ id: "f-acc", kind: "pdf", bytes: 10, pages: 4 }],
  poster: [{ id: "f-post", kind: "image", bytes: 10, pages: null }],
  note: [{ id: "f-note", kind: "text", bytes: 10, pages: null }],
  plain: [],
};

const page = (items) => ({ items, total: items.length });

beforeEach(() => {
  vi.clearAllMocks();
  api.me = "u-dana";
  api.fetchCampaign.mockResolvedValue({ id: "c1", guild_id: "g1", notification_channel_id: "ch1" });
  api.fetchMembers.mockResolvedValue([
    { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock", characters: [] },
    { user_id: "u-tomas", role: "player", display_name: "Tomás", characters: [{ id: "ch-b", name: "Bastian Crowe", is_active: true }] },
  ]);
  sessionsApi.fetchSessions.mockResolvedValue(SESSIONS);
  handoutsApi.fetchAttachments.mockImplementation((cid, id) => Promise.resolve(ATT[id] ?? []));
  handoutsApi.fetchWikiSettings.mockResolvedValue({ viewer_may_create: "edit" });
});

function gm() {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchLoreEntriesPage.mockResolvedValue(page([MAP, ACCORD, POSTER, PLAIN]));
  handoutsApi.fetchHandoutReveals.mockImplementation((cid, id) =>
    Promise.resolve(
      {
        map: [{ id: "r-map", lore_entry_id: "map", piece_label: null, audience: BASTIAN, session_id: "s13", revealed_at: "2026-09-20T20:00:00Z" }],
        accord: [{ id: "r-acc", lore_entry_id: "accord", piece_label: null, audience: TABLE, session_id: null, revealed_at: "2026-09-25T20:00:00Z" }],
        poster: [],
      }[id] ?? [],
    ),
  );
}

const renderPage = () =>
  render(
    <MemoryRouter>
      <Handouts />
    </MemoryRouter>,
  );

it("lists the GM's handouts by session, the unshown ones first as GM prep, and W8's between sessions", async () => {
  gm();
  renderPage();

  const prep = await screen.findByRole("region", { name: "Not revealed yet" });
  expect(within(prep).getByRole("link", { name: "Wanted: five strangers" })).toBeInTheDocument();
  expect(within(prep).getByText("GM prep")).toBeInTheDocument();

  const between = screen.getByRole("region", { name: "Between sessions" });
  expect(within(between).getByRole("link", { name: "The Amberwake Accord" })).toBeInTheDocument();
  expect(within(between).getByText("PDF · 4 pages")).toBeInTheDocument();

  const s13 = screen.getByRole("region", { name: "Session 13 · The Drowned Halls" });
  expect(within(s13).getByRole("link", { name: "The ledger’s map" })).toBeInTheDocument();
  expect(within(s13).getByText("Bastian Crowe and you")).toBeInTheDocument();

  // A document with no file is not a handout.
  expect(screen.queryByText("Tidewatch minutes")).not.toBeInTheDocument();
  // Newest reveal first: between sessions (25th) above Session 13 (20th).
  const labels = screen.getAllByRole("region").map((r) => r.getAttribute("aria-labelledby"));
  expect(labels.indexOf("houts-between")).toBeLessThan(labels.indexOf("houts-s13"));
});

it("shows one: To the picker, posted to Discord by default, in the session being played", async () => {
  gm();
  handoutsApi.createHandoutReveal.mockResolvedValue({ id: "r-new" });
  const user = userEvent.setup();
  renderPage();

  const prep = await screen.findByRole("region", { name: "Not revealed yet" });
  await user.click(within(prep).getByRole("button", { name: "Show it" }));
  const dialog = await screen.findByRole("dialog", { name: "Show “Wanted: five strangers”" });
  expect(within(dialog).getByRole("checkbox", { name: "Post it in the campaign’s Discord channel" })).toBeChecked();
  expect(within(dialog).getByLabelText("When")).toHaveValue("s14");

  await user.click(within(dialog).getByRole("button", { name: "Show it" }));
  await waitFor(() => expect(handoutsApi.createHandoutReveal).toHaveBeenCalled());
  expect(handoutsApi.createHandoutReveal).toHaveBeenCalledWith("c1", "poster", {
    audience: { kind: "table" },
    discord: true,
    session_id: "s14",
    piece_label: null,
    attachment_id: "f-post",
  });
});

it("offers a post only where the campaign has a channel, and a message to chosen people without one", async () => {
  gm();
  api.fetchCampaign.mockResolvedValue({ id: "c1", guild_id: "g1", notification_channel_id: null });
  handoutsApi.createHandoutReveal.mockResolvedValue({ id: "r-new" });
  const user = userEvent.setup();
  renderPage();

  const prep = await screen.findByRole("region", { name: "Not revealed yet" });
  await user.click(within(prep).getByRole("button", { name: "Show it" }));
  const dialog = await screen.findByRole("dialog", { name: "Show “Wanted: five strangers”" });
  await waitFor(() => expect(within(dialog).queryByRole("checkbox", { name: /Discord/ })).not.toBeInTheDocument());

  await user.click(within(dialog).getByRole("button", { name: "Show it" }));
  await waitFor(() =>
    expect(handoutsApi.createHandoutReveal).toHaveBeenCalledWith(
      "c1",
      "poster",
      expect.objectContaining({ audience: { kind: "table" }, discord: false }),
    ),
  );
});

it("a switched-off Discord post and a reveal between sessions go as the GM chose", async () => {
  gm();
  handoutsApi.createHandoutReveal.mockResolvedValue({ id: "r-new" });
  const user = userEvent.setup();
  renderPage();

  const prep = await screen.findByRole("region", { name: "Not revealed yet" });
  await user.click(within(prep).getByRole("button", { name: "Show it" }));
  const dialog = await screen.findByRole("dialog", { name: "Show “Wanted: five strangers”" });
  await user.click(within(dialog).getByRole("checkbox", { name: "Post it in the campaign’s Discord channel" }));
  await user.selectOptions(within(dialog).getByLabelText("When"), "");
  await user.type(within(dialog).getByLabelText("Which piece"), "The first third");
  await user.click(within(dialog).getByRole("button", { name: "Show it" }));
  await waitFor(() =>
    expect(handoutsApi.createHandoutReveal).toHaveBeenCalledWith(
      "c1",
      "poster",
      expect.objectContaining({ discord: false, session_id: null, piece_label: "The first third" }),
    ),
  );
});

it("takes one back through the revoke route, saying what stays theirs", async () => {
  gm();
  handoutsApi.revokeHandoutReveal.mockResolvedValue({});
  const user = userEvent.setup();
  renderPage();

  const s13 = await screen.findByRole("region", { name: "Session 13 · The Drowned Halls" });
  await user.click(within(s13).getByRole("button", { name: "Take it back" }));
  const dialog = await screen.findByRole("dialog", { name: "Take back “The ledger’s map”?" });
  expect(within(dialog).getByText(/^Bastian Crowe stops seeing it\./)).toBeInTheDocument();
  expect(within(dialog).getByText(/Anything they wrote about it stays theirs/)).toBeInTheDocument();
  await user.click(within(dialog).getByRole("button", { name: "Take it back" }));
  await waitFor(() => expect(handoutsApi.revokeHandoutReveal).toHaveBeenCalledWith("c1", "r-map"));
});

it("Priya reads what was shown to her, by session, from the server's own list, and may add one", async () => {
  api.me = "u-priya";
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  const OWN = { id: "own", title: "Ossian's sketch", entry_type: "document", created_by: "u-priya", audience: { kind: "mine", user: { user_id: "u-priya", name: "Priya Raghunathan" }, people: [], gms: GMS } };
  api.fetchLoreEntriesPage.mockResolvedValue(page([ACCORD, OWN]));
  handoutsApi.fetchAttachments.mockImplementation((cid, id) => Promise.resolve(id === "own" ? [{ id: "f-own", kind: "image" }] : ATT[id] ?? []));
  handoutsApi.fetchMyHandouts.mockResolvedValue([
    {
      session_id: null,
      handouts: [
        { reveal_id: "r-map", lore_entry_id: "map", title: "The ledger’s map", piece_label: null, audience: { kind: "chosen", people: [{ user_id: "u-priya", name: "Priya Raghunathan" }], gms: GMS }, files: [{ id: "f-map", kind: "image" }] },
      ],
    },
    {
      session_id: "s13",
      session_number: 13,
      session_title: "The Drowned Halls",
      handouts: [
        { reveal_id: "r-l1", lore_entry_id: "letter", title: "Letter from Sister Quill", piece_label: "The first third", audience: TABLE, files: [{ id: "f-l", kind: "text" }] },
        { reveal_id: "r-acc", lore_entry_id: "accord", title: "The Amberwake Accord", piece_label: null, audience: TABLE, files: [{ id: "f-acc", kind: "pdf", pages: 4 }] },
      ],
    },
  ]);
  renderPage();

  const between = await screen.findByRole("region", { name: "Between sessions" });
  expect(within(between).getByRole("link", { name: "The ledger’s map" })).toHaveAttribute("href", "/campaigns/c1/wiki/map");
  expect(within(between).getByText("Only you")).toBeInTheDocument();
  const s13 = screen.getByRole("region", { name: "Session 13 · The Drowned Halls" });
  expect(within(s13).getByText("The first third")).toBeInTheDocument();
  expect(within(s13).getByText("PDF · 4 pages")).toBeInTheDocument();
  // Hers, not shown back to her: after the shown ones.
  const own = screen.getByRole("region", { name: "Added by you" });
  expect(within(own).getByRole("link", { name: "Ossian's sketch" })).toBeInTheDocument();
  // The Accord was shown to her, so it is not listed twice.
  expect(screen.getAllByRole("link", { name: "The Amberwake Accord" })).toHaveLength(1);
  // The GM's reveal list is never asked for on her behalf.
  expect(handoutsApi.fetchHandoutReveals).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "Show it" })).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: /Add one/ })).toBeInTheDocument();
});

it("a handout shown to Priya with no file of its own is listed as a page, not a crash", async () => {
  // J6 found it: a tile read attachments[0].kind, so a page shown with its
  // text and no file threw, and none of her handouts showed.
  api.me = "u-priya";
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  api.fetchLoreEntriesPage.mockResolvedValue(page([]));
  handoutsApi.fetchMyHandouts.mockResolvedValue([
    {
      session_id: null,
      handouts: [
        { reveal_id: "r-note", lore_entry_id: "note", title: "A note left for Ossian", piece_label: null, audience: { kind: "chosen", people: [{ user_id: "u-priya", name: "Priya Raghunathan" }], gms: GMS }, files: [] },
      ],
    },
  ]);
  renderPage();

  const between = await screen.findByRole("region", { name: "Between sessions" });
  expect(within(between).getByRole("link", { name: "A note left for Ossian" })).toBeInTheDocument();
  expect(within(between).getByText("Page")).toBeInTheDocument();
  expect(within(between).getByText("Only you")).toBeInTheDocument();
});

it("Priya's own handout is just her and the GMs'", async () => {
  api.me = "u-priya";
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  api.fetchLoreEntriesPage.mockResolvedValue(page([]));
  handoutsApi.fetchMyHandouts.mockResolvedValue([]);
  api.createLoreEntry.mockResolvedValue({ id: "new" });
  api.uploadLoreAttachment.mockResolvedValue({ id: "f-new" });
  const user = userEvent.setup();
  renderPage();

  await user.click(await screen.findByRole("button", { name: /Add one/ }));
  const dialog = await screen.findByRole("dialog", { name: "Add a handout" });
  expect(within(dialog).getByText("Only you and the GMs can read it.")).toBeInTheDocument();
  await user.type(within(dialog).getByLabelText("Its name"), "A marker, returned");
  const file = new File(["Returned, with thanks."], "marker.txt", { type: "text/plain" });
  await user.upload(within(dialog).getByLabelText("The file"), file);
  await user.click(within(dialog).getByRole("button", { name: "Add it" }));
  await waitFor(() => expect(api.uploadLoreAttachment).toHaveBeenCalledWith("c1", "new", file));
  expect(api.createLoreEntry).toHaveBeenCalledWith("c1", expect.objectContaining({ audience: { kind: "mine" } }));
});

it("offers Priya no Add one where her pages would only be suggestions", async () => {
  api.me = "u-priya";
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  api.fetchLoreEntriesPage.mockResolvedValue(page([]));
  handoutsApi.fetchMyHandouts.mockResolvedValue([]);
  handoutsApi.fetchWikiSettings.mockResolvedValue({ viewer_may_create: "suggest" });
  renderPage();
  expect(await screen.findByText("Nothing has been shown to you yet.")).toBeInTheDocument();
  await waitFor(() => expect(handoutsApi.fetchWikiSettings).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: /Add one/ })).not.toBeInTheDocument();
});

it("a new handout starts as GM prep and gets its file", async () => {
  gm();
  api.createLoreEntry.mockResolvedValue({ id: "new" });
  api.uploadLoreAttachment.mockResolvedValue({ id: "f-new" });
  const user = userEvent.setup();
  renderPage();

  await user.click(await screen.findByRole("button", { name: /A new handout/ }));
  const dialog = await screen.findByRole("dialog", { name: "A new handout" });
  await user.type(within(dialog).getByLabelText("Its name"), "Surveyor’s warrant");
  const file = new File(["%PDF-1.4"], "warrant.pdf", { type: "application/pdf" });
  await user.upload(within(dialog).getByLabelText("The file"), file);
  await user.click(within(dialog).getByRole("button", { name: "Add it" }));
  await waitFor(() => expect(api.uploadLoreAttachment).toHaveBeenCalledWith("c1", "new", file));
  expect(api.createLoreEntry).toHaveBeenCalledWith("c1", {
    entry_type: "document",
    title: "Surveyor’s warrant",
    body: "",
    audience: { kind: "gm" },
  });
});

describe("where the keyboard goes (#1723)", () => {
  const S13 = "Session 13 · The Drowned Halls";
  const takeBack = async (user) => {
    const s13 = await screen.findByRole("region", { name: S13 });
    await user.click(within(s13).getByRole("button", { name: "Take it back" }));
    const dialog = await screen.findByRole("dialog", { name: "Take back “The ledger’s map”?" });
    await user.click(within(dialog).getByRole("button", { name: "Take it back" }));
    await waitFor(() => expect(handoutsApi.revokeHandoutReveal).toHaveBeenCalled());
  };

  it("to the handout itself once its last reveal is taken back", async () => {
    gm();
    const user = userEvent.setup();
    handoutsApi.revokeHandoutReveal.mockImplementation(async () => {
      handoutsApi.fetchHandoutReveals.mockResolvedValue([]);
    });
    renderPage();
    await takeBack(user);
    await waitFor(() => expect(screen.queryByRole("region", { name: S13 })).toBeNull());
    await waitFor(() => expect(screen.getByRole("link", { name: "The ledger’s map" })).toHaveFocus());
  });

  it("and to the handout just shown, in the session it moved to", async () => {
    gm();
    const user = userEvent.setup();
    const before = handoutsApi.fetchHandoutReveals.getMockImplementation();
    handoutsApi.createHandoutReveal.mockImplementation(async () => {
      handoutsApi.fetchHandoutReveals.mockImplementation((cid, id) =>
        id === "poster"
          ? Promise.resolve([{ id: "r-new", lore_entry_id: "poster", piece_label: null, audience: TABLE, session_id: "s14", revealed_at: "2026-09-27T20:00:00Z" }])
          : before(cid, id),
      );
      return { id: "r-new" };
    });
    renderPage();
    const prep = await screen.findByRole("region", { name: "Not revealed yet" });
    await user.click(within(prep).getByRole("button", { name: "Show it" }));
    const dialog = await screen.findByRole("dialog", { name: "Show “Wanted: five strangers”" });
    await user.click(within(dialog).getByRole("button", { name: "Show it" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Not revealed yet" })).toBeNull());
    await waitFor(() => expect(screen.getByRole("link", { name: "Wanted: five strangers" })).toHaveFocus());
  });

  it("with the page kept while it is read again, and under the line that says it wasn’t", async () => {
    gm();
    const user = userEvent.setup();
    let refuse;
    handoutsApi.revokeHandoutReveal.mockImplementation(async () => {
      api.fetchLoreEntriesPage.mockReturnValue(new Promise((_, no) => (refuse = no)));
    });
    renderPage();
    await takeBack(user);
    await waitFor(() => expect(refuse).toBeTypeOf("function"));
    expect(screen.getByRole("link", { name: "The Amberwake Accord" })).toBeInTheDocument();
    refuse(new Error("no"));
    expect(await screen.findByText("The handouts didn’t load")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "The Amberwake Accord" })).toBeInTheDocument();
  });
});

it("says so when the list does not load", async () => {
  gm();
  api.fetchLoreEntriesPage.mockRejectedValue(new Error("boom"));
  renderPage();
  expect(await screen.findByText("The handouts didn’t load")).toBeInTheDocument();
});

it("says so when the reader's role could not be read, and tries again (#1722)", async () => {
  gm();
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  renderPage();
  expect(await screen.findByText("The handouts didn’t load")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByText("The handouts didn’t load")).toBeNull());
  expect(api.fetchLoreEntriesPage).toHaveBeenCalled();
  await waitFor(() => expect(screen.queryByText("Loading the handouts…")).toBeNull());
});

describe("a handout's own page", () => {
  it("previews its PDF through the authorised files route, with a download beside it", async () => {
    api.me = "u-priya";
    api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
    api.fetchMembers.mockResolvedValue([]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ open: 0 });
    api.fetchLoreEntry.mockResolvedValue({
      entry: { ...ACCORD, id: "map", sidebar_fields: [], timeline_events: [], aliases: [] },
      relationships: [],
      sessions: [],
      links: [],
      references: [],
      mentioned_in: [],
    });
    handoutsApi.fetchAttachments.mockResolvedValue(ATT.accord);
    render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );
    const frame = await screen.findByTitle("The Amberwake Accord, the PDF");
    expect(frame).toHaveAttribute("src", "/api/campaigns/c1/files/f-acc");
    expect(screen.getByRole("link", { name: "Download the PDF" })).toHaveAttribute("href", "/api/campaigns/c1/files/f-acc");
    // Never a public media address.
    expect(document.body.innerHTML).not.toMatch(/\/media\//);
    expect(handoutsApi.fetchHandoutReveals).not.toHaveBeenCalled();
  });

  it("lists a torn letter's pieces for the GM, each one taken back on its own", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ open: 0 });
    api.fetchLoreDraft.mockResolvedValue(null);
    api.fetchLoreEntry.mockResolvedValue({
      entry: { ...MAP, sidebar_fields: [], timeline_events: [], aliases: [], can_edit: true },
      relationships: [],
      sessions: [],
      links: [],
      references: [],
      mentioned_in: [],
    });
    handoutsApi.fetchHandoutReveals.mockResolvedValue([
      { id: "r2", piece_label: "The middle", audience: BASTIAN, session_id: "s13", revealed_at: "2026-09-21T00:00:00Z" },
      { id: "r1", piece_label: "The first third", audience: TABLE, session_id: null, revealed_at: "2026-09-20T00:00:00Z" },
    ]);
    render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );
    const pieces = await screen.findByRole("list", { name: "Who it was shown to" });
    expect(within(pieces).getByText("The first third")).toBeInTheDocument();
    expect(within(pieces).getByText("Between sessions")).toBeInTheDocument();
    expect(within(pieces).getByText("Session 13")).toBeInTheDocument();
    expect(within(pieces).getAllByRole("button", { name: "Take it back" })).toHaveLength(2);
    expect(screen.getByRole("img", { name: "The ledger’s map" })).toHaveAttribute("src", "/api/campaigns/c1/files/f-map");
  });
});
