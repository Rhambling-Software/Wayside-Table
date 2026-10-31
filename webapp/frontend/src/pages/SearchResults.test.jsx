/**
 * SearchResults — the page behind the app bar's search (SH-9, #1033).
 *
 * What a reader may see is the server's to decide and is tested there
 * (`tests/test_campaign_search.py`); a player's page and a GM's differ here
 * only in what the server sent and in who is offered the transcript switch.
 * So these are the page's own promises: it asks the one search for everything,
 * draws every state, keeps what it shows in the address, and never sends a
 * player's `transcripts=1`.
 *
 * Every name is invented for this file.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import SearchResults from "./SearchResults.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  searchCampaign: vi.fn(),
  fetchReferenceEntry: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchCampaigns: api.fetchCampaigns,
}));
vi.mock("../api/search.js", async (importOriginal) => ({
  ...(await importOriginal()),
  searchCampaign: api.searchCampaign,
}));
vi.mock("../api/contentPacks.js", async (importOriginal) => ({
  ...(await importOriginal()),
  fetchReferenceEntry: api.fetchReferenceEntry,
}));

const GM = { id: "c1", name: "The Amberwake Accord", my_role: "gm" };
const PLAYER = { ...GM, my_role: "player" };

const SESSION = {
  id: "s12",
  kind: "session",
  title: "Low Tide at Sallow Reach",
  line: "2026-08-30 · the ferry, and what the tide left",
  href: "/sessions/s12",
};
const SPOKEN = {
  id: "s12",
  kind: "session",
  title: "Low Tide at Sallow Reach",
  line: "The tide has turned. · Wren · 0:19",
  href: "/sessions/s12#t=19",
  gm: true,
  spoken: true,
};
const PERSON = {
  id: "u1",
  kind: "person",
  title: "Ossian Vale",
  line: "Tidecaller · he/him · played by Priya",
  href: "/campaigns/c1/wiki/w-ossian",
};
const WIKI = {
  id: "w1",
  kind: "wiki",
  title: "The Tidewatch Ledger",
  line: "item · a coastal map of a dozen landings",
  href: "/campaigns/c1/wiki/w1",
};
const SECRET = {
  id: "w2",
  kind: "wiki",
  title: "The Ferryman's Tithe",
  line: "lore · what the tide is owed",
  href: "/campaigns/c1/wiki/w2",
  gm: true,
};
const RULE = { id: "r1", kind: "rule", title: "Tidal Surge", line: "hazard 3 · the water rises", href: null };

const answer = (items, by_kind) => {
  const counts = { session: 0, person: 0, wiki: 0, rule: 0, ...by_kind };
  for (const kind of Object.keys(counts)) {
    counts[kind] = Math.max(counts[kind], items.filter((i) => i.kind === kind).length);
  }
  return { q: "tide", items, by_kind: counts, total: Object.values(counts).reduce((a, b) => a + b, 0) };
};

function renderAt(search, { me = GM } = {}) {
  api.fetchCampaigns.mockResolvedValue([me]);
  const router = createMemoryRouter(
    [
      { path: "/campaigns/:id/search", element: <SearchResults /> },
      { path: "*", element: <p>Somewhere else</p> },
    ],
    { initialEntries: [`/campaigns/c1/search${search}`] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

const lastAsk = () => api.searchCampaign.mock.calls.at(-1);
/** Let the campaign list answer, for a test that asserts before it has. */
const settle = () => act(async () => {});

beforeEach(() => {
  vi.clearAllMocks();
  api.searchCampaign.mockResolvedValue(answer([SESSION, PERSON, WIKI, SECRET, RULE]));
});

describe("SearchResults — what it asks", () => {
  it("asks the one search for every match, and has no search box of its own", async () => {
    renderAt("?q=tide");
    expect(await screen.findByRole("heading", { level: 1, name: "Results for “tide”" })).toBeInTheDocument();
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(api.searchCampaign).toHaveBeenCalledTimes(1);
    expect(lastAsk().slice(0, 2)).toEqual(["c1", "tide"]);
    expect(lastAsk()[2]).toMatchObject({ full: true, transcripts: false });
    // Every kind, whatever the page is narrowed to: the filter's counts are
    // this one answer's.
    expect(lastAsk()[2].kinds).toBeUndefined();
    // #593: the app bar's box is the only one.
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("waits for a second letter, in the panel's words, and asks nothing", async () => {
    renderAt("?q=t");
    expect(screen.getByText("One more letter. A single one matches most of the campaign.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Search" })).toBeInTheDocument();
    await settle();
    expect(api.searchCampaign).not.toHaveBeenCalled();
  });

  it("says there is nothing to search for when the address has no query", async () => {
    renderAt("");
    expect(screen.getByText("Nothing to search for yet.")).toBeInTheDocument();
    await settle();
    expect(api.searchCampaign).not.toHaveBeenCalled();
  });
});

describe("SearchResults — its states", () => {
  it("says it is loading, as a status the journeys can wait on", async () => {
    api.searchCampaign.mockReturnValue(new Promise(() => {}));
    renderAt("?q=tide");
    expect(screen.getByRole("status")).toHaveTextContent(/^Loading the results…/);
    await settle();
  });

  it("says when nothing was found, naming the campaign", async () => {
    api.searchCampaign.mockResolvedValue(answer([]));
    renderAt("?q=zyzzyx");
    expect(await screen.findByText("Nothing in The Amberwake Accord for “zyzzyx”.")).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Kinds of result" })).not.toBeInTheDocument();
  });

  it("says when search is not answering, and tries again", async () => {
    api.searchCampaign.mockRejectedValueOnce(Object.assign(new Error("boom"), { status: 500 }));
    renderAt("?q=tide");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Search is not answering.");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Wiki · 2" })).toBeInTheDocument();
    expect(api.searchCampaign).toHaveBeenCalledTimes(2);
  });

  it("groups every match by kind in the server's order, each headed with its count", async () => {
    const wiki = Array.from({ length: 14 }, (_, i) => ({ ...WIKI, id: `w${i}`, title: `Tidemark ${i}`, href: `/campaigns/c1/wiki/w${i}` }));
    api.searchCampaign.mockResolvedValue(answer([SESSION, PERSON, ...wiki, RULE]));
    renderAt("?q=tide");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 14" });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Sessions · 1",
      "People · 1",
      "Wiki · 14",
      "Rules · 1",
    ]);
    // Each group is a list, and every one of the fourteen is in it.
    const lists = screen.getAllByRole("list");
    expect(lists).toHaveLength(4);
    expect(within(lists[2]).getAllByRole("listitem")).toHaveLength(14);
    // A row that goes somewhere is a link with a real address; the query is
    // marked in it.
    const row = screen.getByRole("link", { name: /Tidemark 3/ });
    expect(row).toHaveAttribute("href", "/campaigns/c1/wiki/w3");
    expect(row.querySelector("mark")).toHaveTextContent("Tide");
    expect(screen.getByRole("link", { name: /Low Tide at Sallow Reach/ })).toHaveAttribute("href", "/sessions/s12");
  });

  it("says so, truthfully, when a kind has more than the page was sent", async () => {
    const wiki = Array.from({ length: 5 }, (_, i) => ({ ...WIKI, id: `w${i}`, title: `Tidemark ${i}` }));
    api.searchCampaign.mockResolvedValue(answer(wiki, { wiki: 340 }));
    renderAt("?q=tide");
    expect(await screen.findByRole("heading", { level: 2, name: "Wiki · 340" })).toBeInTheDocument();
    expect(screen.getByText("The first 5 of 340, best matches first.")).toBeInTheDocument();
    expect(within(screen.getByRole("list")).getAllByRole("listitem")).toHaveLength(5);
  });

  it("marks a GM-only record and a line from a transcript, as the panel does", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION, SPOKEN, SECRET]));
    renderAt("?q=tide&transcripts=1");
    await screen.findByRole("heading", { level: 2, name: "Sessions · 2" });
    const spoken = screen.getByRole("link", { name: /The tide has turned/ });
    expect(within(spoken).getByText("Spoken")).toHaveClass("chip");
    expect(within(spoken).getByText("GMs only")).toHaveClass("chip--gm");
    expect(spoken).toHaveAttribute("href", "/sessions/s12#t=19");
    expect(within(screen.getByRole("link", { name: /Ferryman/ })).getByText("GMs only")).toBeInTheDocument();
  });

  it("draws a player whatever the server sent a player, and no more", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION, WIKI]));
    renderAt("?q=tide", { me: PLAYER });
    await screen.findByRole("heading", { level: 2, name: "Wiki · 1" });
    expect(screen.queryByText("GMs only")).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });
});

describe("SearchResults — the kinds", () => {
  const kinds = () => screen.getByRole("navigation", { name: "Kinds of result" });
  const kindLinks = () =>
    within(kinds())
      .getAllByRole("link")
      .map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")]);

  it("offers All and each kind that has matches, with its count, as links", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION, WIKI, SECRET]));
    renderAt("?q=tide");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(kindLinks()).toEqual([
      ["All 3", "/campaigns/c1/search?q=tide", "page"],
      ["Sessions 1", "/campaigns/c1/search?q=tide&kind=session", null],
      ["Wiki 2", "/campaigns/c1/search?q=tide&kind=wiki", null],
    ]);
  });

  it("draws only the kind the address names, and marks it", async () => {
    renderAt("?q=tide&kind=wiki");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(screen.getAllByRole("heading", { level: 2 })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /Low Tide/ })).not.toBeInTheDocument();
    const current = kindLinks().filter(([, , now]) => now === "page");
    expect(current).toEqual([["Wiki 2", "/campaigns/c1/search?q=tide&kind=wiki", "page"]]);
  });

  it("following a kind changes the address and asks for nothing", async () => {
    const router = renderAt("?q=tide");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    await userEvent.click(within(kinds()).getByRole("link", { name: "Rules 1" }));
    expect(router.state.location.search).toBe("?q=tide&kind=rule");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Rules · 1"]);
    expect(api.searchCampaign).toHaveBeenCalledTimes(1);
  });

  it("takes several kinds with commas: the wiki's own box means the wiki and the rules", async () => {
    renderAt("?q=tide&kind=wiki,rule");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Wiki · 2", "Rules · 1"]);
    const current = kindLinks().filter(([, , now]) => now === "page");
    expect(current).toEqual([["Wiki and Rules 3", "/campaigns/c1/search?q=tide&kind=wiki%2Crule", "page"]]);
  });

  it("ignores a kind that is not one, rather than failing", async () => {
    renderAt("?q=tide&kind=spells");
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(screen.getAllByRole("heading", { level: 2 })).toHaveLength(4);
  });

  it("says a named kind has nothing, and still offers the others", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION]));
    renderAt("?q=tide&kind=rule");
    expect(await screen.findByText("Nothing in Rules for “tide”.")).toBeInTheDocument();
    expect(kindLinks().map(([text]) => text)).toEqual(["All 1", "Sessions 1", "Rules 0"]);
  });
});

describe("SearchResults — the GM's transcripts (D16)", () => {
  it("gives a GM the panel's switch, off, and keeps it in the address", async () => {
    const router = renderAt("?q=tide&kind=session");
    const sw = await screen.findByRole("switch", { name: "Look inside transcripts" });
    expect(sw).not.toBeChecked();
    await screen.findByRole("heading", { level: 2, name: "Sessions · 1" });

    api.searchCampaign.mockResolvedValue(answer([SESSION, SPOKEN]));
    await userEvent.click(sw);
    await waitFor(() => expect(router.state.location.search).toBe("?q=tide&kind=session&transcripts=1"));
    expect(await screen.findByRole("heading", { level: 2, name: "Sessions · 2" })).toBeInTheDocument();
    expect(lastAsk()[2]).toMatchObject({ full: true, transcripts: true });
    expect(screen.getByRole("switch", { name: "Look inside transcripts" })).toBeChecked();
    // The kinds' links carry it, so narrowing does not drop it.
    expect(screen.getByRole("link", { name: "All 2" })).toHaveAttribute(
      "href",
      "/campaigns/c1/search?q=tide&transcripts=1",
    );
  });

  it("a link or a reload with the switch on asks once, with transcripts", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION, SPOKEN]));
    renderAt("?q=tide&transcripts=1");
    await screen.findByRole("heading", { level: 2, name: "Sessions · 2" });
    expect(api.searchCampaign).toHaveBeenCalledTimes(1);
    expect(lastAsk()[2]).toMatchObject({ transcripts: true });
    expect(screen.getByRole("switch", { name: "Look inside transcripts" })).toBeChecked();
  });

  it("never sends a player's transcripts=1: the page is the results without them", async () => {
    api.searchCampaign.mockResolvedValue(answer([SESSION]));
    renderAt("?q=tide&transcripts=1", { me: PLAYER });
    await screen.findByRole("heading", { level: 2, name: "Sessions · 1" });
    expect(api.searchCampaign).toHaveBeenCalledTimes(1);
    expect(lastAsk()[2]).toMatchObject({ transcripts: false });
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the results without them when the server refuses a GM all the same", async () => {
    api.searchCampaign.mockImplementation((_id, _q, { transcripts }) =>
      transcripts
        ? Promise.reject(Object.assign(new Error("Only a GM of this campaign can search transcripts"), { status: 403 }))
        : Promise.resolve(answer([SESSION])),
    );
    renderAt("?q=tide&transcripts=1");
    await screen.findByRole("heading", { level: 2, name: "Sessions · 1" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it("does not wait for ever on the role when the campaign list fails", async () => {
    api.fetchCampaigns.mockRejectedValue(new Error("down"));
    const router = createMemoryRouter([{ path: "/campaigns/:id/search", element: <SearchResults /> }], {
      initialEntries: ["/campaigns/c1/search?q=tide&transcripts=1"],
    });
    render(<RouterProvider router={router} />);
    await screen.findByRole("heading", { level: 2, name: "Wiki · 2" });
    expect(lastAsk()[2]).toMatchObject({ transcripts: false });
  });
});

describe("SearchResults — a rules entry opens in place", () => {
  it("is a button, opens a dialog named for the rule, and Escape gives focus back to the row", async () => {
    api.fetchReferenceEntry.mockResolvedValue({
      id: "r1",
      name: "Tidal Surge",
      kind: "hazard",
      level: 3,
      summary: "The water rises a foot a round.",
      traits: ["environmental"],
      stats: null,
    });
    renderAt("?q=tide&kind=rule");
    await screen.findByRole("heading", { level: 2, name: "Rules · 1" });
    expect(screen.queryByRole("link", { name: /Tidal Surge/ })).not.toBeInTheDocument();
    const row = screen.getByRole("button", { name: /Tidal Surge/ });
    expect(row).toHaveAttribute("aria-haspopup", "dialog");

    row.focus();
    await userEvent.keyboard("{Enter}");
    const dialog = await screen.findByRole("dialog", { name: "Tidal Surge" });
    expect(await within(dialog).findByText("The water rises a foot a round.")).toBeInTheDocument();
    expect(api.fetchReferenceEntry).toHaveBeenCalledWith("r1", { campaignId: "c1" });
    // Named once: the dialog's title is the name, and the panel under it
    // says only what kind of thing it is.
    expect(within(dialog).getAllByText("Tidal Surge")).toHaveLength(1);

    // Escape, as the browser delivers it to a <dialog>.
    act(() => {
      dialog.dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(row).toHaveFocus();
  });

  it("Close does the same", async () => {
    api.fetchReferenceEntry.mockResolvedValue({ id: "r1", name: "Tidal Surge", kind: "hazard", summary: "It rises." });
    renderAt("?q=tide&kind=rule");
    const row = await screen.findByRole("button", { name: /Tidal Surge/ });
    await userEvent.click(row);
    const dialog = await screen.findByRole("dialog", { name: "Tidal Surge" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(row).toHaveFocus();
  });
});
