/**
 * History: a page's versions, one of them read, and two compared (WIKI-5;
 * #1825, lane 6m, D419).
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import History from "./History.jsx";
import HistoryCompare from "./HistoryCompare.jsx";
import HistoryVersion from "./HistoryVersion.jsx";
import { whatChanged } from "./historyWords.js";

const api = vi.hoisted(() => ({
  fetchPageHistory: vi.fn(),
  fetchPageVersion: vi.fn(),
  comparePageVersions: vi.fn(),
  restoreLoreVersion: vi.fn(),
}));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));
const role = vi.hoisted(() => ({ gm: true }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/discussions.js", () => discussionsApi);
vi.mock("../../hooks/useCampaignRole.js", () => ({ useIsGm: () => ({ gm: role.gm }) }));

const BASE = "/campaigns/c1/wiki/e1";
const none = { is_now: false, is_first: false, is_shared: false, same_as: null, gm_only: false, before_id: null };
const NOW = { ...none, id: "now", is_now: true, saved_at: "2026-09-16T20:00:00Z", saved_by: "Dana", before_id: "v2", gm_only: true, changes: { paragraphs_added: 1 } };
const V2 = { ...none, id: "v2", saved_at: "2026-09-08T20:00:00Z", saved_by: "Marcus", before_id: "v1", changes: { paragraphs_changed: 2, facts: 1 } };
const V1 = { ...none, id: "v1", is_first: true, saved_at: "2026-07-07T20:00:00Z", saved_by: "Dana", changes: null };
const history = (versions, more = {}) => ({
  title: "Odile Marsh", entry_type: "npc", total: versions.length, version_id: "at-3", can_restore: true, versions, ...more,
});
const comparison = (more = {}) => ({
  title: "Odile Marsh", before: V1, after: NOW, same: false, name: null, kind: null, pronouns: null, text: [], spacing: false,
  facts: [], facts_reordered: false, timeline: [], timeline_reordered: false, stats: false,
  version_id: "at-3", can_restore: true, versions: [NOW, V2, V1], ...more,
});
const version = (more = {}) => ({
  ...V2, title: "Surveyor Marsh", entry_type: "npc", pronouns: null, text: "She works alone.",
  sidebar_fields: [{ id: "f1", label: "Attitude", value: "Wary" }], timeline_events: [{ id: "t1", title: "Takes a statement" }],
  links: [], older_id: "v1", newer_id: "now", version_id: "at-3", can_restore: true, ...more,
});

function Where() {
  const location = useLocation();
  return <output data-testid="where">{location.pathname + location.search}</output>;
}
const where = () => screen.getByTestId("where").textContent;
const show = (path = `${BASE}/history`) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Where />
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId" element={<p>The page itself</p>} />
        <Route path="/campaigns/:id/wiki/:entryId/history" element={<History />} />
        <Route path="/campaigns/:id/wiki/:entryId/history/compare" element={<HistoryCompare />} />
        <Route path="/campaigns/:id/wiki/:entryId/history/:versionId" element={<HistoryVersion />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  role.gm = true;
  discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
  api.fetchPageHistory.mockResolvedValue(history([NOW, V2, V1]));
  api.fetchPageVersion.mockResolvedValue(version());
  api.comparePageVersions.mockResolvedValue(comparison());
  api.restoreLoreVersion.mockResolvedValue({ version_id: "at-4", undo_version_id: "v3" });
});

describe("the list", () => {
  it("says when, who and what changed, and links to the changes and the version", async () => {
    show();
    const rows = await screen.findAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(screen.getByText("3 versions, newest first")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Now")).toBeInTheDocument();
    expect(within(rows[0]).getByText("GMs only")).toBeInTheDocument();
    expect(within(rows[1]).getByText("· Marcus")).toBeInTheDocument();
    expect(within(rows[1]).getByText("2 paragraphs changed · 1 fact changed")).toBeInTheDocument();
    expect(within(rows[2]).getByText("First version")).toBeInTheDocument();

    expect(within(rows[1]).getByRole("link", { name: /^See changes/ })).toHaveAttribute("href", `${BASE}/history/compare?from=v1&to=v2`);
    expect(within(rows[1]).getByRole("link", { name: /^Read/ })).toHaveAttribute("href", `${BASE}/history/v2`);
    // The page as it is has nowhere else to be read, and the first has nothing before it.
    expect(within(rows[0]).queryByRole("link", { name: /^Read/ })).toBeNull();
    expect(within(rows[2]).queryByRole("link", { name: /^See changes/ })).toBeNull();
    // Restore is where a version has been seen.
    expect(screen.queryByRole("button", { name: /Restore/ })).toBeNull();
  });

  it("says when nobody has changed the page", async () => {
    api.fetchPageHistory.mockResolvedValue(history([{ ...V1, id: "now", is_now: true }]));
    show();
    expect(await screen.findByText(/^Nobody has changed this page since Dana wrote it on/)).toBeInTheDocument();
  });

  it("doesn’t tell a player that nobody changed the page", async () => {
    role.gm = false;
    api.fetchPageHistory.mockResolvedValue(history([{ ...V1, id: "now", is_now: true }]));
    show();
    expect(await screen.findByText("No earlier versions yet.")).toBeInTheDocument();
  });

  it("shows thirty, and as many again when asked", async () => {
    const many = Array.from({ length: 45 }, (_, i) => ({ ...V2, id: `v${i}` }));
    api.fetchPageHistory.mockImplementation((_c, _e, { limit }) => Promise.resolve(history(many.slice(0, limit), { total: 45 })));
    show();
    expect(await screen.findAllByRole("listitem")).toHaveLength(30);
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(45));
    await waitFor(() => expect(screen.getByRole("group", { name: "Versions of this page" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("says why when the history isn’t this reader’s", async () => {
    api.fetchPageHistory.mockRejectedValue(Object.assign(new Error("no"), { status: 403 }));
    show();
    expect(await screen.findByRole("heading", { name: "You can’t see this page’s history" })).toBeInTheDocument();
  });

  it("offers to try again when it didn’t load", async () => {
    api.fetchPageHistory.mockRejectedValueOnce(new Error("no"));
    show();
    expect(await screen.findByText("Wayside Table couldn’t load the history")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("3 versions, newest first")).toBeInTheDocument();
  });
});

describe("what a row says", () => {
  it.each([
    [{ ...V2, same_as: V1 }, /^Restored the version from .*Jul/],
    [{ ...V2, is_shared: true, changes: null }, /^First shared with you$/],
    [{ ...V2, changes: { renamed_from: "Surveyor Marsh", kind: true, stats: true } }, /^Renamed from “Surveyor Marsh” · Kind of page changed · Stat block changed$/],
    [{ ...V2, changes: { paragraphs_added: 1, paragraphs_removed: 2, timeline: 1 } }, /^1 paragraph added · 2 paragraphs removed · 1 timeline event changed$/],
    [{ ...V2, changes: { spacing: true } }, /^Spacing changed$/],
  ])("%#", (row, words) => expect(whatChanged(row)).toMatch(words));
});

describe("one version", () => {
  it("is the page as it was, under a bar that says it is old", async () => {
    show(`${BASE}/history/v2`);
    expect(await screen.findByRole("heading", { level: 1, name: "Surveyor Marsh" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent(/You’re reading an old version: .*, by Marcus/);
    expect(screen.getByText("She works alone.")).toBeInTheDocument();
    expect(screen.getByText("Wary")).toBeInTheDocument();
    expect(screen.getByText("Takes a statement")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Compare with now" })).toHaveAttribute("href", `${BASE}/history/compare?from=v2&to=now`);
    expect(screen.getByRole("link", { name: "‹ Older" })).toHaveAttribute("href", `${BASE}/history/v1`);
  });

  it("can’t be restored by someone who may only read it", async () => {
    api.fetchPageVersion.mockResolvedValue(version({ can_restore: false }));
    show(`${BASE}/history/v2`);
    await screen.findByRole("note");
    expect(screen.queryByRole("button", { name: "Restore this version" })).toBeNull();
  });

  it("goes to the page itself when it is the page now", async () => {
    api.fetchPageVersion.mockResolvedValue(version({ is_now: true, id: "now" }));
    show(`${BASE}/history/v9`);
    expect(await screen.findByText("The page itself")).toBeInTheDocument();
  });

  it("is restored at once, and undone from the list", async () => {
    show(`${BASE}/history/v2`);
    await userEvent.click(await screen.findByRole("button", { name: "Restore this version" }));
    expect(api.restoreLoreVersion).toHaveBeenCalledWith("c1", "e1", "v2", { ifVersionId: "at-3" });
    expect(await screen.findByText(/^Restored the version from .*Sep/)).toBeInTheDocument();
    expect(where()).toBe(`${BASE}/history`);

    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(api.restoreLoreVersion).toHaveBeenLastCalledWith("c1", "e1", "v3", { ifVersionId: "at-4" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).toBeNull());
    expect(api.fetchPageHistory).toHaveBeenCalledTimes(2);
  });

  it("says someone changed the page in the meantime, and offers to compare again", async () => {
    api.restoreLoreVersion.mockRejectedValue(Object.assign(new Error("changed"), { status: 409 }));
    show(`${BASE}/history/v2`);
    await userEvent.click(await screen.findByRole("button", { name: "Restore this version" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Someone changed the page while you were reading. Compare again, then restore.");
    expect(within(alert).getByRole("link", { name: "Compare with now" })).toHaveAttribute("href", `${BASE}/history/compare?from=v2&to=now`);
  });
});

describe("a comparison", () => {
  const path = `${BASE}/history/compare?from=v1&to=now`;

  it("marks each change with a word, and folds what stayed the same", async () => {
    api.comparePageVersions.mockResolvedValue(
      comparison({
        name: { was: "Surveyor Marsh", now: "Odile Marsh" },
        text: [
          { op: "same", paragraphs: [{ text: "She is polite.", block: null }] },
          { op: "changed", block: null, was_block: null, words: [{ op: "same", text: "She signs with a" }, { op: "removed", text: "key." }, { op: "added", text: "wren." }] },
          { op: "added", text: "She will not fight.", block: { kind: "gm", who: [], party: null } },
        ],
        facts: [
          { op: "changed", was: { label: "Attitude", value: "Friendly" }, now: { label: "Attitude", value: "Wary" }, only_details: false },
          { op: "removed", was: { label: "Age", value: "40" }, now: null, only_details: false },
        ],
        timeline: [{ op: "added", was: null, now: { title: "Seen on the road", details: "With two clerks." }, only_details: false }],
        stats: true,
      }),
    );
    show(path);
    expect(await screen.findByRole("heading", { level: 1, name: "Changes to Odile Marsh" })).toBeInTheDocument();
    expect(api.comparePageVersions).toHaveBeenCalledWith("c1", "e1", "v1", "now");
    const part = (name) => screen.getByRole("heading", { level: 2, name }).closest("section");
    expect(part("Name")).toHaveTextContent("± Changed removed: Surveyor Marsh added: Odile Marsh");
    expect(part("Text")).toHaveTextContent("She signs with a removed: key. added: wren.");
    expect(part("Text")).toHaveTextContent("+ Added GMs only She will not fight.");
    expect(part("Facts")).toHaveTextContent("Attitude: removed: Friendly added: Wary");
    expect(part("Facts")).toHaveTextContent("− Removed Age: 40");
    expect(part("Timeline")).toHaveTextContent("+ Added Seen on the road: With two clerks.");
    expect(part("Stat block")).toHaveTextContent("The stat block changed.");

    expect(screen.queryByText("She is polite.")).toBeNull();
    const fold = screen.getByRole("button", { name: /1 unchanged paragraph/ });
    expect(fold).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(fold);
    expect(screen.getByText("She is polite.")).toBeInTheDocument();
  });

  it("says who can see a paragraph or a fact when that is what changed", async () => {
    const aud = (kind) => ({ kind, people: [], gms: [] });
    api.comparePageVersions.mockResolvedValue(
      comparison({
        text: [{ op: "changed", was_block: null, block: { kind: "gm", who: [], party: null }, words: [{ op: "same", text: "She will not fight." }] }],
        facts: [
          { op: "changed", only_details: true, was: { label: "Age", value: "40", audience: aud("gm") }, now: { label: "Age", value: "40", audience: aud("table") } },
        ],
      }),
    );
    show(path);
    expect(await screen.findByText(/She will not fight/)).toBeInTheDocument();
    const said = screen.getAllByText(/^Who can see it:/);
    expect(said[0]).toHaveTextContent("removed: Everyone who can read the page added: GMs only");
    expect(said[1]).toHaveTextContent("removed: GMs only added: Everyone at the table");
  });

  it("can be of any two versions, and keeps the keyboard on the list that was changed", async () => {
    show(path);
    const from = await screen.findByRole("combobox", { name: "From" });
    expect(within(from).getAllByRole("option")).toHaveLength(3);
    let answer;
    api.comparePageVersions.mockReturnValueOnce(new Promise((ok) => (answer = ok)));
    await userEvent.selectOptions(from, "v2");
    expect(where()).toBe(`${BASE}/history/compare?from=v2&to=now`);
    expect(from).toHaveFocus();
    await act(async () => answer(comparison({ before: V2, same: true })));
    expect(screen.getByText("These two versions are the same.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "From" })).toBe(from);
    expect(from).toHaveFocus();
    expect(screen.queryByRole("button", { name: /^Restore/ })).toBeNull();
  });

  it("restores the older of the two", async () => {
    api.comparePageVersions.mockResolvedValue(comparison({ before: NOW, after: V2, spacing: true }));
    show(`${BASE}/history/compare?from=now&to=v2`);
    await userEvent.click(await screen.findByRole("button", { name: /^Restore .*Sep/ }));
    expect(api.restoreLoreVersion).toHaveBeenCalledWith("c1", "e1", "v2", { ifVersionId: "at-3" });
  });

  it("offers a player who can’t restore only to read it", async () => {
    api.comparePageVersions.mockResolvedValue(comparison({ can_restore: false, spacing: true }));
    show(path);
    expect(await screen.findByRole("link", { name: "Read the earlier version" })).toHaveAttribute("href", `${BASE}/history/v1`);
    expect(screen.queryByRole("button", { name: /^Restore/ })).toBeNull();
  });
});
