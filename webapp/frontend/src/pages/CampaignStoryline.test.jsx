/**
 * Storyline (CAMP-6, D47), with the server stubbed.
 *
 * Two halves, and each has a state that only a test will ever see: a story
 * that is missing (which is not an error) against one that would not load
 * (which is), and a timeline that is empty against one a filter has emptied.
 * Those come first, because they are the rows an audit finds missing.
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import CampaignStoryline, {
  chapterHeads,
  chapters,
  dateInstant,
  rowSub,
} from "./CampaignStoryline.jsx";
import { campaignContents } from "../shell/useContents.js";
import { HOSTILE, expectInert } from "../wiki/inert.js";
import { routes } from "../App.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchStoryline: vi.fn(),
  fetchTimeline: vi.fn(),
  updateStoryline: vi.fn(),
  updateCampaign: vi.fn(),
  regenerateStoryline: vi.fn(),
  appendStorylineChapter: vi.fn(),
  createMilestone: vi.fn(),
  updateMilestone: vi.fn(),
  deleteMilestone: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

const CAMPAIGN = "c1";

const STORY = [
  "Chapter 1 — A ledger nobody asked for",
  "Five strangers met over a crate that should have been empty.",
  "Chapter 2 — The Accord",
  "The Amberwake Accord was read aloud in full.",
  "Chapter 3 — Kettlebridge weighs in",
  "Kettlebridge weighed what they had found.",
  "Chapter 4 — Low tide",
  "A ferryman would not take their coin.",
].join("\n\n");

const storyline = (over = {}) => ({
  id: "sl1",
  campaign_id: CAMPAIGN,
  body: STORY,
  last_updated_session_id: "s13",
  generated_at: "2026-09-09T02:00:00Z",
  manually_edited_at: null,
  updated_at: "2026-09-09T02:00:00Z",
  ...over,
});

const S13 = {
  kind: "session",
  id: "s13",
  title: "The Drowned Halls",
  line: "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
  session_id: "s13",
  at: "2026-09-08T01:00:00Z",
  editable: false,
};
const S12 = {
  kind: "session",
  id: "s12",
  title: "Low Tide at Sallow Reach",
  line: "A ferryman who would not take coin.",
  session_id: "s12",
  at: "2026-08-25T01:00:00Z",
  editable: false,
};
const MILESTONE = {
  kind: "milestone",
  id: "m1",
  title: "The split key turns up",
  line: "Half a brass key, and a mark Nix recognised.",
  session_id: "s13",
  at: "2026-09-08T01:00:00Z",
  mark: "good",
  editable: true,
};
const WIKI = {
  kind: "wiki",
  id: "e1:ev1",
  title: "Odile Marsh first appears",
  line: null,
  session_id: "s12",
  at: "2026-08-25T01:00:00Z",
  editable: false,
  source: { entry_id: "e1", entry_title: "Odile Marsh", chapter: "People" },
};
const GENERATED = {
  kind: "milestone",
  id: "npc:n1:s12",
  title: "Odile Marsh reappeared",
  line: null,
  session_id: "s12",
  at: "2026-08-25T01:00:00Z",
  mark: null,
  editable: false,
};

/* Two answers, because `editable` is the *reader's*: the server hands a
   player the same lines with every one of them read-only, and a fixture that
   forgot would let a test pass on a page that draws a player an Edit. */
const TIMELINE = [S13, MILESTONE, WIKI, S12, GENERATED];
const AS_PLAYER = TIMELINE.map((e) => ({ ...e, editable: false }));

const missing = () => Object.assign(new Error("No storyline yet."), { status: 404 });
const broke = () => Object.assign(new Error("Server error"), { status: 500 });

/** The same words the page builds its dates from, so the test is not British. */
const day = (iso) =>
  new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/storyline`]}>
      <Routes>
        <Route path="/campaigns/:id/storyline" element={<CampaignStoryline />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchTimeline.mockResolvedValue(TIMELINE);
};

/** The story's own controls, as against the timeline's Edit on a milestone. */
const inTheStory = () =>
  within(screen.getByRole("heading", { name: "The story" }).closest("section"));

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
  api.fetchCampaign.mockResolvedValue({ id: CAMPAIGN, narrative_style: "Epic fantasy prose" });
  api.fetchStoryline.mockResolvedValue(storyline());
  api.fetchTimeline.mockResolvedValue(AS_PLAYER);
  api.updateStoryline.mockResolvedValue(storyline());
  api.updateCampaign.mockResolvedValue({});
  api.regenerateStoryline.mockResolvedValue({ detail: "queued" });
  api.appendStorylineChapter.mockResolvedValue({ detail: "queued" });
  api.createMilestone.mockResolvedValue({});
  api.updateMilestone.mockResolvedValue({});
  api.deleteMilestone.mockResolvedValue(undefined);
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The story ────────────────────────────────────────────────────────────── */

describe("Storyline · the story (WK-021, WK-025)", () => {
  it("draws each Chapter line as a heading over its paragraph", async () => {
    renderPage();
    expect(
      await screen.findByRole("heading", { name: "Chapter 1 — A ledger nobody asked for" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Five strangers met over a crate/)).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 3 })).toHaveLength(4);
  });

  it("links a name the server resolved in the story and leaves the rest as words (D296)", async () => {
    api.fetchStoryline.mockResolvedValue(
      storyline({
        body: "Chapter 1 — [[The Ledger|The Ledger]]\n\nUnder [[The sea wall|the sea wall]] by [[Elsewhere|a place]].",
        body_links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
      }),
    );
    renderPage();
    const wall = await screen.findByRole("link", { name: "the sea wall" });
    expect(wall).toHaveAttribute("href", "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11");
    expect(screen.queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Chapter 1 — The Ledger" })).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("[[");
  });

  it("draws nothing a member typed in the story as an image or a link (D296)", async () => {
    api.fetchStoryline.mockResolvedValue(
      storyline({ body: `Chapter 1 — A\n\n${HOSTILE}`, body_links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }] }),
    );
    renderPage();
    await screen.findByRole("link", { name: "the wall" });
    expectInert(document.querySelector(".qb-story__prose"));
  });

  it("names the session it was last written from, not a number it has not got (#760)", async () => {
    renderPage();
    expect(
      await screen.findByText("Written from the recaps · last updated after The Drowned Halls"),
    ).toBeInTheDocument();
  });

  it("splits a body into headings and paragraphs (chapters)", () => {
    expect(chapters("Chapter 2 — The Accord\n\nIt was read aloud.")).toEqual([
      { heading: true, text: "Chapter 2 — The Accord" },
      { heading: false, text: "It was read aloud." },
    ]);
  });

  it("reads a chapter heading as words and keeps a paragraph's links for Prose (D296)", () => {
    expect(chapters("Chapter 2 — [[The Accord|The Accord]]\n\nUnder [[The sea wall|the sea wall]].")).toEqual([
      { heading: true, text: "Chapter 2 — The Accord" },
      { heading: false, text: "Under [[The sea wall|the sea wall]]." },
    ]);
  });

  it("drops a paragraph that is only rule characters, not prose (#773)", () => {
    expect(
      chapters(
        "Chapter 2 — The Accord\n\n---\n\nIt was read aloud.\n\n***\n\nAnd sealed.",
      ),
    ).toEqual([
      { heading: true, text: "Chapter 2 — The Accord" },
      { heading: false, text: "It was read aloud." },
      { heading: false, text: "And sealed." },
    ]);
  });

  it("renders the chapters as headings and prose with no literal rule line (#773)", async () => {
    api.fetchStoryline.mockResolvedValue(
      storyline({
        body: [
          "Chapter 1 — A ledger nobody asked for",
          "Five strangers met over a crate that should have been empty.",
          "---",
          "Chapter 2 — The Accord",
          "The Amberwake Accord was read aloud in full.",
        ].join("\n\n"),
      }),
    );
    renderPage();

    expect(
      await screen.findByRole("heading", { name: "Chapter 1 — A ledger nobody asked for" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Chapter 2 — The Accord" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Five strangers met over a crate/)).toBeInTheDocument();
    expect(screen.getByText(/The Amberwake Accord was read aloud/)).toBeInTheDocument();
    expect(document.querySelector(".qb-story__prose").textContent).not.toMatch(/---/);
  });

  it("gives a player the story and none of the controls", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /Chapter 1/ });
    expect(screen.queryByRole("button", { name: "Add a chapter" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Rewrite it all…" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Add a milestone/ })).toBeNull();
  });

  it("gives the GM all three (WK-013)", async () => {
    asGm();
    renderPage();
    expect(await screen.findByRole("button", { name: "Rewrite it all…" })).toBeInTheDocument();
    expect(inTheStory().getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a chapter" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Rewrite it all…" })).toBeInTheDocument();
  });
});

describe("Storyline · the way round it (D110)", () => {
  const chaptersNav = () => screen.getByRole("navigation", { name: "Chapters" });

  it("lists the chapters, each linked to its own heading", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /Chapter 1/ });

    const links = within(chaptersNav()).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "#chapter-1",
      "#chapter-2",
      "#chapter-3",
      "#chapter-4",
      "#timeline",
    ]);
    // Read with its number, drawn with it in a disc.
    expect(links[1]).toHaveAccessibleName("Chapter 2: The Accord");
    expect(screen.getByRole("heading", { name: "Chapter 2 — The Accord" })).toHaveAttribute(
      "id",
      "chapter-2",
    );
  });

  it("jumps to the timeline", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /Chapter 1/ });

    const jump = within(chaptersNav()).getByRole("link", { name: "Jump to the timeline" });
    expect(jump).toHaveAttribute("href", "#timeline");
    expect(screen.getByRole("heading", { level: 2, name: "The timeline" }).closest("section")).toHaveAttribute(
      "id",
      "timeline",
    );
  });

  it("comes before the story, so it is met first", async () => {
    renderPage();
    await screen.findByRole("heading", { name: /Chapter 1/ });

    const story = screen.getByRole("heading", { level: 2, name: "The story" });
    expect(
      chaptersNav().compareDocumentPosition(story) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("is not drawn when there is no story yet", async () => {
    api.fetchStoryline.mockRejectedValue(missing());
    renderPage();
    await screen.findByText(/No story yet/);
    expect(screen.queryByRole("navigation", { name: "Chapters" })).toBeNull();
  });

  it("anchors a chapter by its own number, which survives the chapters around it", () => {
    expect(
      chapterHeads(
        ["Chapter 3 — The Ledger Room", "Words.", "Chapter 7 — Low tide"].join("\n\n"),
      ).map((h) => [h.id, h.n, h.title]),
    ).toEqual([
      ["chapter-3", "3", "The Ledger Room"],
      ["chapter-7", "7", "Low tide"],
    ]);
  });

  it("never gives two chapters one anchor, even when a number is written twice", () => {
    expect(
      chapterHeads(
        ["Chapter 2 — One", "Chapter 2 — Two", "Chapter 2 — Three"].join("\n\n"),
      ).map((h) => h.id),
    ).toEqual(["chapter-2", "chapter-2-2", "chapter-2-3"]);
  });
});

describe("Storyline · no story yet, three ways (WK-022, WK-023, WK-024)", () => {
  it("offers the GM the write when there are recaps to write from", async () => {
    asGm();
    api.fetchStoryline.mockRejectedValue(missing());
    api.fetchTimeline.mockResolvedValue(
      Array.from({ length: 11 }, (_, i) => ({ ...S13, id: `s${i}`, session_id: `s${i}` })),
    );
    renderPage();

    expect(
      await screen.findByText(
        "No story yet. 11 sessions have been summarized, so it can be written from them now.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Write it from the recaps" })).toBeInTheDocument();
  });

  it("tells the GM there is nothing to write from yet", async () => {
    asGm();
    api.fetchStoryline.mockRejectedValue(missing());
    api.fetchTimeline.mockResolvedValue([{ ...S13, line: null }]);
    renderPage();

    expect(
      await screen.findByText(
        "No story yet. It’s written from summarized sessions, and there are none yet.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Write it from the recaps" })).toBeNull();
  });

  it("tells a player when to come back", async () => {
    api.fetchStoryline.mockRejectedValue(missing());
    renderPage();

    expect(
      await screen.findByText(
        "No story yet. It starts after the first session has been played and summarized.",
      ),
    ).toBeInTheDocument();
  });

});

/* ── Waiting for the worker ───────────────────────────────────────────────── */

describe("Storyline · waiting for what is being written (#1718)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    asGm();
  });
  afterEach(() => vi.useRealTimers());

  const pass = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
  /** Takes 50 ms, as a real answer does, so the page draws while it waits. */
  const answer = (value) =>
    api.fetchStoryline.mockImplementation(
      () =>
        new Promise((resolve, reject) => {
          setTimeout(() => (value instanceof Error ? reject(value) : resolve(value)), 50);
        }),
    );
  const open = async (value) => {
    answer(value);
    renderPage();
    await pass(100);
  };
  const press = async (name) => {
    fireEvent.click(screen.getByRole("button", { name }));
    await pass(10);
  };
  const reads = () => api.fetchStoryline.mock.calls.length;

  it("asks until a first story arrives, then stops", async () => {
    await open(missing());
    await press("Write it from the recaps");
    expect(api.regenerateStoryline).toHaveBeenCalledWith(CAMPAIGN);

    const before = reads();
    await pass(10_100);
    expect(reads()).toBe(before + 2);
    expect(screen.getByText(/It is being written from the recaps/)).toBeInTheDocument();

    answer(storyline());
    await pass(5_100);
    expect(screen.getByRole("heading", { name: /Chapter 1/ })).toBeInTheDocument();
    expect(screen.queryByText(/It is being written/)).toBeNull();
    const after = reads();
    await pass(30_000);
    expect(reads()).toBe(after);
  });

  it("keeps waiting over the story that was already there", async () => {
    const old = storyline({ last_updated_session_id: "s12" });
    await open(old);
    await press("Add a chapter");

    await pass(10_100);
    expect(screen.getByText(/Writing Chapter 5/)).toBeInTheDocument();
    // The story stays on the page through every check.
    expect(screen.getByRole("heading", { name: /Chapter 4/ })).toBeInTheDocument();

    // One check that fails is not the end of the wait, or of the story.
    answer(broke());
    await pass(5_100);
    expect(screen.getByRole("heading", { name: /Chapter 4/ })).toBeInTheDocument();

    answer({ ...old, body: `${STORY}\n\nChapter 5 — New\n\nIt arrived.`, generated_at: "2026-09-10T02:00:00Z" });
    await pass(5_100);
    expect(screen.getByText("It arrived.")).toBeInTheDocument();
    expect(screen.queryByText(/Writing Chapter/)).toBeNull();
  });

  it("doesn’t start an edit that would be saved over the chapter on its way", async () => {
    await open(storyline({ last_updated_session_id: "s12" }));
    await press("Add a chapter");

    const edit = inTheStory().getByRole("button", { name: "Edit" });
    expect(edit).toBeDisabled();
    expect(edit).toHaveAccessibleDescription(/Writing Chapter 5/);
  });

  it("says so when it gives up waiting", async () => {
    await open(storyline({ last_updated_session_id: "s12" }));
    await press("Add a chapter");
    await pass(3 * 60_000 + 10_000);

    expect(screen.getByRole("status")).toHaveTextContent("This is taking longer than usual.");
    expect(screen.queryByText(/Writing Chapter/)).toBeNull();
    const after = reads();
    await pass(30_000);
    expect(reads()).toBe(after);
  });
});

describe("Storyline · it would not load (WK-028)", () => {
  it("is an error when it is not a 404, and the timeline is untouched", async () => {
    api.fetchStoryline.mockRejectedValue(broke());
    renderPage();

    const banner = await screen.findByText("Wayside Table couldn’t load the storyline");
    expect(banner.closest(".banner")).toHaveTextContent("Nothing is lost.");
    expect(screen.queryByText(/No story yet/)).toBeNull();
    // An error in one half never takes the other with it.
    expect(await screen.findByText("The split key turns up")).toBeInTheDocument();
  });

  it("asks again", async () => {
    const user = userEvent.setup();
    api.fetchStoryline.mockRejectedValueOnce(broke()).mockResolvedValue(storyline());
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load the storyline")).closest(".banner");
    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: /Chapter 1/ })).toBeInTheDocument();
  });

  it("says what it is waiting for", async () => {
    api.fetchStoryline.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the story…")).toBeInTheDocument();
  });
});

describe("Storyline · editing it (WK-019, WK-020, CA-072)", () => {
  const openEditor = async (user) => {
    asGm();
    renderPage();
    await screen.findByRole("button", { name: "Rewrite it all…" });
    await user.click(inTheStory().getByRole("button", { name: "Edit" }));
  };

  it("holds the whole story in one box, and the voice above it", async () => {
    const user = userEvent.setup();
    await openEditor(user);

    expect(screen.getByLabelText("The story")).toHaveValue(STORY);
    expect(screen.getByLabelText("Voice")).toHaveValue("Epic fantasy prose");
    expect(
      screen.getByText("Or: a neutral chronicle, an in-world historian, a bard, a news report."),
    ).toBeInTheDocument();
    expect(document.querySelectorAll("datalist option")).toHaveLength(5);
  });

  it("saves the words and the voice together", async () => {
    const user = userEvent.setup();
    await openEditor(user);

    await user.clear(screen.getByLabelText("Voice"));
    await user.type(screen.getByLabelText("Voice"), "A bard");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.updateStoryline).toHaveBeenCalledWith(CAMPAIGN, { body: STORY }));
    expect(api.updateCampaign).toHaveBeenCalledWith(CAMPAIGN, { narrative_style: "A bard" });
  });

  it("leaves the voice alone when it was not touched", async () => {
    const user = userEvent.setup();
    await openEditor(user);

    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateStoryline).toHaveBeenCalled());
    expect(api.updateCampaign).not.toHaveBeenCalled();
  });

  it("says it is saving", async () => {
    const user = userEvent.setup();
    api.updateStoryline.mockReturnValue(new Promise(() => {}));
    await openEditor(user);

    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("button", { name: /Saving…/ })).toBeInTheDocument();
  });

  it("keeps what was written when the save fails, and offers it again", async () => {
    const user = userEvent.setup();
    api.updateStoryline.mockRejectedValue(broke());
    await openEditor(user);

    await user.type(screen.getByLabelText("The story"), " And then.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Wayside Table couldn’t save the story")).toBeInTheDocument();
    expect(screen.getByLabelText("The story")).toHaveValue(`${STORY} And then.`);
    expect(screen.getByRole("button", { name: "Save again" })).toBeInTheDocument();
  });
});

describe("Storyline · adding to it (WK-014, WK-015, WK-018)", () => {
  it("says which chapter is being written, and from what", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchStoryline.mockResolvedValue(storyline({ last_updated_session_id: "s12" }));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Add a chapter" }));
    expect(api.appendStorylineChapter).toHaveBeenCalledWith(CAMPAIGN);
    expect(
      await screen.findByText(
        "Writing Chapter 5 from The Drowned Halls… it appears here when it is done.",
      ),
    ).toBeInTheDocument();
  });

  it("numbers it after the last chapter there is, not by how many there are", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchStoryline.mockResolvedValue(
      storyline({ body: "Chapter 7 — Late\n\nOnly this one was kept.", last_updated_session_id: "s12" }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Add a chapter" }));
    expect(await screen.findByText(/^Writing Chapter 8 from/)).toBeInTheDocument();
  });

  it("says so when it could not be written", async () => {
    const user = userEvent.setup();
    asGm();
    api.fetchStoryline.mockResolvedValue(storyline({ last_updated_session_id: "s12" }));
    api.appendStorylineChapter.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Add a chapter" }));
    const banner = (await screen.findByText("Wayside Table couldn’t write chapter 5")).closest(".banner");
    expect(banner).toHaveTextContent("The story is as it was.");
  });

  it("puts the reason on the page when there is nothing new to add", async () => {
    asGm();
    renderPage();

    const add = await screen.findByRole("button", { name: "Add a chapter" });
    expect(add).toBeDisabled();
    // On the page, under the head, not in a tooltip (WK-014) — and named by
    // the button, so the two are joined.
    const reason = screen.getByText(
      "Nothing new to add: every played session is in the story.",
    );
    expect(add).toHaveAttribute("aria-describedby", reason.id);
  });

  it("asks before a rewrite replaces the GM's own words", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Rewrite it all…" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Rewrite the whole story?")).toBeInTheDocument();
    expect(dialog).toHaveTextContent(
      "It is written again from every recap, and your edits to it are replaced.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Rewrite it" }));
    await waitFor(() => expect(api.regenerateStoryline).toHaveBeenCalledWith(CAMPAIGN));
  });
});

/* ── The timeline ─────────────────────────────────────────────────────────── */

describe("Storyline · the timeline (IS-094, IS-359, CA-191)", () => {
  it("says what each line is, when it was, and where it came from", async () => {
    renderPage();

    const milestone = (await screen.findByText("The split key turns up")).closest("li");
    expect(milestone).toHaveTextContent(
      `Milestone · ${day(MILESTONE.at)} · Half a brass key, and a mark Nix recognised.`,
    );

    const wiki = screen.getByText("Odile Marsh first appears").closest("li");
    expect(wiki).toHaveTextContent(
      `From the wiki · ${day(WIKI.at)} · From Odile Marsh’s page, People`,
    );

    const session = screen.getByText("The Drowned Halls").closest("li");
    expect(session).toHaveTextContent(`Session · ${day(S13.at)} ·`);
  });

  it("builds a line's words from what the entry has (rowSub)", () => {
    expect(rowSub({ kind: "session", at: null, line: null })).toBe("Session");
  });

  it("draws Edit and Remove only where the server says they would work (D36)", async () => {
    asGm();
    renderPage();

    const milestone = (await screen.findByText("The split key turns up")).closest("li");
    expect(within(milestone).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(within(milestone).getByRole("button", { name: "Remove" })).toBeInTheDocument();

    for (const title of ["Odile Marsh first appears", "Odile Marsh reappeared", "The Drowned Halls"]) {
      const row = screen.getByText(title).closest("li");
      expect(within(row).queryByRole("button", { name: "Remove" })).toBeNull();
    }
  });

  it("narrows to one kind and back, without asking the server again", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText("The split key turns up");
    expect(api.fetchTimeline).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Milestones" }));
    expect(screen.queryByText("The Drowned Halls")).toBeNull();
    expect(screen.getByText("The split key turns up")).toBeInTheDocument();
    expect(api.fetchTimeline).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Everything" }));
    expect(screen.getByText("The Drowned Halls")).toBeInTheDocument();
  });

  it("says so when a filter leaves nothing", async () => {
    const user = userEvent.setup();
    api.fetchTimeline.mockResolvedValue([S13, S12]);
    renderPage();
    await screen.findByText("The Drowned Halls");

    await user.click(screen.getByRole("button", { name: "From the wiki" }));
    expect(screen.getByText("Nothing on the timeline of that kind yet.")).toBeInTheDocument();
  });
});

describe("Storyline · the timeline, empty and unwell (CA-189)", () => {
  it("tells the GM that milestones are theirs to add", async () => {
    asGm();
    api.fetchTimeline.mockResolvedValue([]);
    renderPage();

    expect(
      await screen.findByText(
        "Nothing on the timeline yet. Sessions arrive here as they are played; milestones are yours to add.",
      ),
    ).toBeInTheDocument();
  });

  it("tells a player it fills as sessions are played", async () => {
    api.fetchTimeline.mockResolvedValue([]);
    renderPage();

    expect(
      await screen.findByText("Nothing on the timeline yet. It fills as sessions are played."),
    ).toBeInTheDocument();
  });

  it("says what it is waiting for", async () => {
    api.fetchTimeline.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByText("Loading the timeline…")).toBeInTheDocument();
  });

  it("offers Try again when it will not load, and keeps the story", async () => {
    const user = userEvent.setup();
    api.fetchTimeline.mockRejectedValueOnce(broke()).mockResolvedValue(TIMELINE);
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load the timeline")).closest(".banner");
    expect(banner).toHaveTextContent("Nothing is lost.");
    expect(screen.getByRole("heading", { name: /Chapter 1/ })).toBeInTheDocument();

    await user.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The split key turns up")).toBeInTheDocument();
  });
});

describe("Storyline · a milestone (CA-187, CA-188, CA-192, CA-193)", () => {
  it("asks for a name, a session, a date, a mark and a line", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    await user.type(screen.getByLabelText("Milestone"), "They reach Kettlebridge");
    await user.selectOptions(screen.getByLabelText("Session"), "s13");
    await user.type(screen.getByLabelText("Date"), "2026-09-22");
    await user.click(screen.getByRole("button", { name: "Map" }));
    await user.type(screen.getByLabelText(/A line about it/), "The assay office, at last.");
    await user.click(screen.getByRole("button", { name: "Add it" }));

    await waitFor(() =>
      expect(api.createMilestone).toHaveBeenCalledWith(CAMPAIGN, {
        title: "They reach Kettlebridge",
        description: "The assay office, at last.",
        session_id: "s13",
        milestone_date: dateInstant("2026-09-22"),
        icon: "map",
      }),
    );
  });

  it("offers the eight marks the server will take", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    const marks = screen.getByRole("group", { name: "Mark" });
    expect(within(marks).getAllByRole("button")).toHaveLength(8);
    expect(within(marks).getByRole("button", { name: "Lore" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("will not add one with no name, and says why", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    expect(screen.getByRole("button", { name: "Add it" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Give the milestone a name first.")).toBeInTheDocument();
  });

  it("keeps what was typed when adding it fails", async () => {
    const user = userEvent.setup();
    asGm();
    api.createMilestone.mockRejectedValue(broke());
    renderPage();

    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    await user.type(screen.getByLabelText("Milestone"), "They reach Kettlebridge");
    await user.click(screen.getByRole("button", { name: "Add it" }));

    expect(await screen.findByText("Wayside Table couldn’t add the milestone")).toBeInTheDocument();
    expect(screen.getByLabelText("Milestone")).toHaveValue("They reach Kettlebridge");
  });

  it("says the server's own reason when it refuses (#1725)", async () => {
    asGm();
    api.updateMilestone.mockRejectedValue(Object.assign(new Error("That session is in another campaign."), { status: 422 }));
    renderPage();
    const row = (await screen.findByText("The split key turns up")).closest("li");
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/That session is in another campaign\. What you typed is still here/)).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong on our side/)).toBeNull();
  });

  it("sends the day only when it was changed, so a rename leaves its place alone (#1725)", async () => {
    asGm();
    renderPage();
    const edit = async () => {
      const row = (await screen.findByText("The split key turns up")).closest("li");
      await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    };
    await edit();
    await userEvent.type(screen.getByLabelText("Milestone"), "!");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateMilestone).toHaveBeenCalledTimes(1));
    expect(api.updateMilestone.mock.calls[0][2]).not.toHaveProperty("milestone_date");

    await edit();
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2026-09-20" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateMilestone).toHaveBeenCalledTimes(2));
    expect(api.updateMilestone.mock.calls[1][2].milestone_date).toBe(dateInstant("2026-09-20"));
  });

  it("stores a day at noon where the GM is, so it is that day everywhere (#1725)", () => {
    const was = process.env.TZ;
    try {
      process.env.TZ = "America/Los_Angeles";
      expect(dateInstant("2026-06-15")).toBe("2026-06-15T19:00:00.000Z");
      process.env.TZ = "Asia/Tokyo";
      expect(dateInstant("2026-06-15")).toBe("2026-06-15T03:00:00.000Z");
    } finally {
      if (was === undefined) delete process.env.TZ;
      else process.env.TZ = was;
    }
  });

  it("edits one in its own line, with the fields it was made from", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    const row = (await screen.findByText("The split key turns up")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Edit" }));

    expect(screen.getByLabelText("Milestone")).toHaveValue("The split key turns up");
    expect(screen.getByRole("button", { name: "Good" })).toHaveAttribute("aria-pressed", "true");

    await user.clear(screen.getByLabelText("Milestone"));
    await user.type(screen.getByLabelText("Milestone"), "The split key");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(api.updateMilestone).toHaveBeenCalledWith(
        CAMPAIGN,
        "m1",
        expect.objectContaining({ title: "The split key", icon: "good", session_id: "s13" }),
      ),
    );
  });

  it("removes one without asking, and offers the way back (D12's lightest tier)", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();

    const row = (await screen.findByText("The split key turns up")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Remove" }));

    await waitFor(() => expect(api.deleteMilestone).toHaveBeenCalledWith(CAMPAIGN, "m1"));
    expect(screen.queryByRole("dialog")).toBeNull();
    const undone = await screen.findByText("Removed “The split key turns up”");

    await user.click(within(undone.closest(".banner")).getByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(api.createMilestone).toHaveBeenCalledWith(CAMPAIGN, {
        title: "The split key turns up",
        description: "Half a brass key, and a mark Nix recognised.",
        session_id: "s13",
        milestone_date: MILESTONE.at,
        icon: "good",
      }),
    );
  });

  it("says so when the removal itself fails", async () => {
    const user = userEvent.setup();
    asGm();
    api.deleteMilestone.mockRejectedValue(broke());
    renderPage();

    const row = (await screen.findByText("The split key turns up")).closest("li");
    await user.click(within(row).getByRole("button", { name: "Remove" }));

    const banner = (await screen.findByText("Wayside Table couldn’t remove the milestone")).closest(".banner");
    expect(banner).toHaveTextContent("It is still on the timeline.");
  });
});

describe("Storyline · where the keyboard goes after a milestone (#1723)", () => {
  const add = () => screen.getByRole("button", { name: /Add a milestone/ });
  const rowOf = async (title = "The split key turns up") => within((await screen.findByText(title)).closest("li"));

  it("back to Add a milestone when adding is given up", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(add()).toHaveFocus());
  });

  it("and once one has been added", async () => {
    const user = userEvent.setup();
    asGm();
    renderPage();
    await user.click(await screen.findByRole("button", { name: /Add a milestone/ }));
    await user.type(screen.getByLabelText("Milestone"), "They reach Kettlebridge");
    await user.click(screen.getByRole("button", { name: "Add it" }));
    await waitFor(() => expect(add()).toHaveFocus());
  });

  it.each(["Cancel", "Save"])("back to the row’s own Edit after %s", async (press) => {
    const user = userEvent.setup();
    asGm();
    renderPage();
    await user.click((await rowOf()).getByRole("button", { name: "Edit" }));
    if (press === "Save") await user.type(screen.getByLabelText("Milestone"), "!");
    await user.click(screen.getByRole("button", { name: press }));
    const row = await rowOf();
    await waitFor(() => expect(row.getByRole("button", { name: "Edit" })).toHaveFocus());
  });

  it("to Undo when one is removed, and to the row put back", async () => {
    const user = userEvent.setup();
    asGm();
    api.createMilestone.mockResolvedValue({ id: "m-back" });
    api.deleteMilestone.mockImplementation(async () => {
      api.fetchTimeline.mockResolvedValue(TIMELINE.filter((e) => e.id !== "m1"));
    });
    renderPage();
    await user.click((await rowOf()).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveFocus());

    api.fetchTimeline.mockResolvedValue(TIMELINE.map((e) => (e.id === "m1" ? { ...e, id: "m-back" } : e)));
    await user.click(screen.getByRole("button", { name: "Undo" }));
    const row = await rowOf();
    await waitFor(() => expect(row.getByRole("button", { name: "Edit" })).toHaveFocus());
  });
});

/* ── Where it is ──────────────────────────────────────────────────────────── */

describe("Storyline · its address", () => {
  it("reads the campaign in the address, not the one it was opened on", async () => {
    const router = createMemoryRouter(
      [{ path: "/campaigns/:id/storyline", element: <CampaignStoryline /> }],
      { initialEntries: [`/campaigns/${CAMPAIGN}/storyline`] },
    );
    render(<RouterProvider router={router} />);
    await waitFor(() => expect(api.fetchStoryline).toHaveBeenCalledWith(CAMPAIGN));

    await router.navigate("/campaigns/c2/storyline");
    await waitFor(() => expect(api.fetchStoryline).toHaveBeenLastCalledWith("c2"));
    expect(api.fetchTimeline).toHaveBeenLastCalledWith("c2", {
      kinds: "session,milestone,wiki",
    });
  });

  const paths = (list, prefix = "") =>
    list.flatMap((r) => {
      const here = r.path ? `${prefix}/${r.path}`.replace(/\/+/g, "/") : prefix;
      return [here, ...paths(r.children ?? [], here)];
    });

  it("is a page of its own, and the wiki keeps its own address", () => {
    const all = paths(routes);
    expect(all).toContain("/campaigns/:id/storyline");
    expect(all).toContain("/campaigns/:id/wiki");
  });

  it("is in the campaign's Contents, and lights up when you are on it", () => {
    const { groups } = campaignContents({
      campaign: { name: "The Amberwake Accord", my_role: "player" },
      campaignId: CAMPAIGN,
      pathname: `/campaigns/${CAMPAIGN}/storyline`,
    });
    const entry = groups
      .flatMap((g) => g.items)
      .find((i) => i.href === `/campaigns/${CAMPAIGN}/storyline`);
    expect(entry).toMatchObject({ label: "Storyline", current: true });
  });
});
