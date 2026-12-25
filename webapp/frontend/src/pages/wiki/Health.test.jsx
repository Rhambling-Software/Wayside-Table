/**
 * Health — Wiki health's five lists, each row with its fix (WIKI-16, IS-055
 * to IS-060, lane 8 PR P4).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Health from "./Health.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchWikiHealth: vi.fn(),
  fetchLoreTrash: vi.fn(),
  startLoreMerge: vi.fn(),
  linkWikiMention: vi.fn(),
  restoreLoreVersion: vi.fn(),
  bringPicturesIn: vi.fn(),
}));
vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const page = (id, title, entry_type = "npc") => ({ id, title, entry_type });

const REPORT = {
  wanted: [{ title: "The Sallow Reach", wanted_by: ["e-1", "e-2"], count: 2 }],
  unlinked_mentions: [{ from: page("e-odile", "Odile Marsh"), to: page("e-kettle", "Kettlebridge", "settlement") }],
  possible_duplicates: [{ a: page("e-odile", "Odile Marsh"), b: page("e-surveyor", "Surveyor Marsh"), exact: false }],
  orphans: [page("e-garrow", "Garrow")],
  stale: [{ ...page("e-halls", "The Drowned Halls", "geography"), appeared_in_session: 12 }],
  outside_pictures: [],
};

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/campaigns/c1/wiki/health"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/health" element={<Health />} />
        <Route path="/campaigns/:id/wiki/:entryId/draft" element={<p>The merge draft</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  api.fetchWikiHealth.mockResolvedValue(REPORT);
  api.fetchLoreTrash.mockResolvedValue([{ id: "x" }, { id: "y" }]);
});

it("turns a player away without reading the report", async () => {
  api.fetchCampaigns.mockResolvedValue([{ id: "c1", my_role: "player" }]);
  renderIt();
  expect(await screen.findByText("You have strayed from the path")).toBeInTheDocument();
  expect(api.fetchWikiHealth).not.toHaveBeenCalled();
});

it("lists the five kinds of loose end, each row with its fix", async () => {
  renderIt();
  expect(await screen.findByRole("heading", { name: /Wanted pages/ })).toBeInTheDocument();
  for (const title of ["Unlinked mentions", "Orphans", "Possible duplicates", "Stale"]) {
    expect(screen.getByRole("heading", { name: new RegExp(title) })).toBeInTheDocument();
  }
  expect(screen.getByRole("link", { name: "Create" })).toHaveAttribute("href", "/campaigns/c1/wiki/new?title=The%20Sallow%20Reach");
  expect(screen.getByRole("button", { name: "Link it: Kettlebridge in Odile Marsh" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Find a home for Garrow" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-garrow");
  expect(screen.getByRole("link", { name: "Review The Drowned Halls" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-halls/edit");
  expect(screen.getByText(/in Session 12, and not updated since/)).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Deleted articles · 2" })).toHaveAttribute("href", "/campaigns/c1/wiki/deleted");
});

it("merges a possible duplicate through a merge draft (IS-060)", async () => {
  api.startLoreMerge.mockResolvedValue({ id: "d-1" });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Merge Surveyor Marsh into Odile Marsh" }));
  await waitFor(() => expect(api.startLoreMerge).toHaveBeenCalledWith("c1", "e-odile", "e-surveyor"));
  expect(await screen.findByText("The merge draft")).toBeInTheDocument();
});

it("says on the row why a merge did not start", async () => {
  api.startLoreMerge.mockRejectedValue(Object.assign(new Error("exists"), { status: 409 }));
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Merge Surveyor Marsh into Odile Marsh" }));
  expect(await screen.findByText("Odile Marsh already has a draft. Finish or throw that one away first.")).toBeInTheDocument();
});

it("keeps both, and remembers it on this device", async () => {
  const { unmount } = renderIt();
  const section = (await screen.findByRole("heading", { name: /Possible duplicates/ })).closest("section");
  await userEvent.click(within(section).getByRole("button", { name: "Keep both Odile Marsh and Surveyor Marsh" }));
  await waitFor(() => expect(screen.queryByText("“Surveyor Marsh”", { exact: false })).not.toBeInTheDocument());
  unmount();
  renderIt();
  await screen.findByRole("heading", { name: /Possible duplicates/ });
  expect(screen.queryByRole("button", { name: /Keep both/ })).not.toBeInTheDocument();
});

it("says there is nothing to tidy", async () => {
  api.fetchWikiHealth.mockResolvedValue({ wanted: [], unlinked_mentions: [], possible_duplicates: [], orphans: [], stale: [] });
  renderIt();
  expect(
    await screen.findByText("Nothing to tidy: every link goes somewhere, and every page is linked from another."),
  ).toBeInTheDocument();
});

it("says it did not load, and tries again", async () => {
  api.fetchWikiHealth.mockRejectedValueOnce(new Error("down"));
  renderIt();
  expect(await screen.findByText("Wiki health didn’t load")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { name: /Wanted pages/ })).toBeInTheDocument();
});

const LINK_IT = { name: "Link it: Kettlebridge in Odile Marsh" };
const done = { from: page("e-odile", "Odile Marsh"), to: page("e-kettle", "Kettlebridge"), written: "[[Kettlebridge]]", version_id: "v-2", undo_version_id: "v-1" };

describe("Link it (D301)", () => {
  it("makes the link in one press and leaves one quiet line with an Undo", async () => {
    api.linkWikiMention.mockResolvedValue(done);
    renderIt();
    const section = (await screen.findByRole("heading", { name: /Unlinked mentions/ })).closest("section");
    expect(within(section).getByText("1", { selector: ".health__n" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", LINK_IT));
    await waitFor(() => expect(api.linkWikiMention).toHaveBeenCalledWith("c1", "e-odile", "e-kettle"));
    const line = await within(section).findByRole("status");
    expect(line).toHaveTextContent("Linked in Odile Marsh.");
    expect(within(line).getByRole("link", { name: "Odile Marsh" })).toHaveAttribute("href", "/campaigns/c1/wiki/e-odile");
    expect(screen.queryByRole("button", LINK_IT)).not.toBeInTheDocument();
    // The section's count drops; the Undo has focus.
    expect(within(section).getByText("0", { selector: ".health__n" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo: linked in Odile Marsh" })).toHaveFocus();
  });

  it("puts the page back with Undo, only if it is still at the version the link made", async () => {
    api.linkWikiMention.mockResolvedValue(done);
    api.restoreLoreVersion.mockResolvedValue({});
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    await userEvent.click(await screen.findByRole("button", { name: "Undo: linked in Odile Marsh" }));
    await waitFor(() =>
      expect(api.restoreLoreVersion).toHaveBeenCalledWith("c1", "e-odile", "v-1", { ifVersionId: "v-2" }),
    );
    expect(await screen.findByText("Put back.")).toBeInTheDocument();
  });

  it("refuses an Undo once the page has changed, with a sentence", async () => {
    api.linkWikiMention.mockResolvedValue(done);
    api.restoreLoreVersion.mockRejectedValue(Object.assign(new Error("changed"), { status: 409 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    await userEvent.click(await screen.findByRole("button", { name: "Undo: linked in Odile Marsh" }));
    expect(
      await screen.findByText("Odile Marsh has changed since. See its History."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Undo/ })).not.toBeInTheDocument();
  });

  it("says the mention is gone on a 409, and the row goes", async () => {
    api.linkWikiMention.mockRejectedValue(
      Object.assign(new Error("That mention is gone; the page has changed."), { status: 409 }),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    expect(await screen.findByText("That mention is gone; the page has changed.")).toBeInTheDocument();
    expect(screen.queryByRole("button", LINK_IT)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Undo/ })).not.toBeInTheDocument();
  });

  it("keeps the row and says why when the link could not be made", async () => {
    api.linkWikiMention.mockRejectedValue(Object.assign(new Error("boom"), { status: 500 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    expect(await screen.findByText("Not linked. Try again.")).toBeInTheDocument();
    expect(screen.getByRole("button", LINK_IT)).toBeEnabled();
  });

  it("is busy on its own row only", async () => {
    const two = {
      ...REPORT,
      unlinked_mentions: [
        { from: page("e-odile", "Odile Marsh"), to: page("e-kettle", "Kettlebridge", "settlement") },
        { from: page("e-garrow", "Garrow"), to: page("e-kettle", "Kettlebridge", "settlement") },
      ],
    };
    api.fetchWikiHealth.mockResolvedValue(two);
    let release;
    api.linkWikiMention.mockImplementation(() => new Promise((resolve) => (release = resolve)));
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    const mine = screen.getByRole("button", LINK_IT);
    const other = screen.getByRole("button", { name: "Link it: Kettlebridge in Garrow" });
    expect(mine).toHaveAttribute("aria-busy", "true");
    expect(other).not.toHaveAttribute("aria-busy", "true");
    expect(other).toBeEnabled();
    release(done);
    expect(await screen.findByText(/Linked in/)).toBeInTheDocument();
  });

  it("keeps focus on the line when the Undo goes", async () => {
    api.linkWikiMention.mockResolvedValue(done);
    api.restoreLoreVersion.mockRejectedValue(Object.assign(new Error("changed"), { status: 409 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    await userEvent.click(await screen.findByRole("button", { name: "Undo: linked in Odile Marsh" }));
    const line = await screen.findByText("Odile Marsh has changed since. See its History.");
    await waitFor(() => expect(line.closest("[role=status]")).toHaveFocus());
  });

  it("reads the report again after Link it and after Undo, and keeps the line", async () => {
    api.linkWikiMention.mockResolvedValue(done);
    api.restoreLoreVersion.mockResolvedValue({});
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    await waitFor(() => expect(api.fetchWikiHealth).toHaveBeenCalledTimes(2));
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, unlinked_mentions: [], orphans: [] });
    await userEvent.click(await screen.findByRole("button", { name: "Undo: linked in Odile Marsh" }));
    await waitFor(() => expect(api.fetchWikiHealth).toHaveBeenCalledTimes(3));
    expect(await screen.findByText("Put back.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Find a home for Garrow" })).not.toBeInTheDocument();
  });

  it("says the page is gone on a 404, not try again", async () => {
    api.linkWikiMention.mockRejectedValue(Object.assign(new Error("Wayside Table can't find that page."), { status: 404 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", LINK_IT));
    expect(await screen.findByText("That page is gone.")).toBeInTheDocument();
    expect(screen.queryByText(/Try again/)).not.toBeInTheDocument();
  });
});

const OUTSIDE = {
  ...page("e-heron", "The Heron Stairs", "geography"),
  count: 2,
  pictures: [
    { url: "https://a.example/1.png", host: "a.example" },
    { url: "https://b.example/2.png", host: "b.example" },
  ],
};
const BRING_IT = { name: "Bring it in: 2 pictures on The Heron Stairs" };
const brought = {
  page: { id: "e-heron", title: "The Heron Stairs" },
  brought_in: [{ from: "https://a.example/1.png" }, { from: "https://b.example/2.png" }],
  failed: [],
  remaining: 0,
  version_id: "v-2",
  undo_version_id: "v-1",
};

describe("Pictures still on other sites (#1181)", () => {
  it("lists a page with its pictures' hosts and a Bring it in button", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    renderIt();
    const section = (await screen.findByRole("heading", { name: /Pictures still on other sites/ })).closest("section");
    expect(within(section).getByText("1", { selector: ".health__n" })).toBeInTheDocument();
    expect(within(section).getByText(/2 pictures on a\.example, b\.example/)).toBeInTheDocument();
    expect(within(section).getByRole("button", BRING_IT)).toBeInTheDocument();
  });

  it("says 1 picture, not 1 pictures", async () => {
    const one = { ...OUTSIDE, count: 1, pictures: [OUTSIDE.pictures[0]] };
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [one] });
    renderIt();
    expect(await screen.findByRole("button", { name: "Bring it in: 1 picture on The Heron Stairs" })).toBeInTheDocument();
    expect(screen.getByText(/1 picture on a\.example/)).toBeInTheDocument();
  });

  it("has no section row when nothing is on another site", async () => {
    renderIt();
    await screen.findByRole("heading", { name: /Wanted pages/ });
    expect(screen.getByRole("heading", { name: /Pictures still on other sites/ }).closest("section")).not.toHaveTextContent("Bring it in");
  });

  it("brings the page's pictures in with one press and leaves a quiet line with an Undo", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockResolvedValue(brought);
    renderIt();
    const section = (await screen.findByRole("heading", { name: /Pictures still on other sites/ })).closest("section");
    await userEvent.click(within(section).getByRole("button", BRING_IT));
    await waitFor(() => expect(api.bringPicturesIn).toHaveBeenCalledWith("c1", "e-heron"));
    const line = await within(section).findByRole("status");
    expect(line).toHaveTextContent("Brought in 2 pictures on The Heron Stairs.");
    expect(within(section).getByText("0", { selector: ".health__n" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo: pictures brought in on The Heron Stairs" })).toHaveFocus();
  });

  it("says what is left and what could not be fetched, in the server's words", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockResolvedValue({
      ...brought,
      brought_in: [brought.brought_in[0]],
      failed: [{ url: "https://b.example/2.png", detail: "That site would not give the picture." }],
      remaining: 1,
    });
    renderIt();
    await userEvent.click(await screen.findByRole("button", BRING_IT));
    const line = await screen.findByText(/Brought in 1 picture on/);
    expect(line).toHaveTextContent("1 is still on other sites.");
    expect(line).toHaveTextContent("1 couldn’t be brought in: That site would not give the picture.");
  });

  it("puts the page back with Undo, only if it is still at the version it made", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockResolvedValue(brought);
    api.restoreLoreVersion.mockResolvedValue({});
    renderIt();
    await userEvent.click(await screen.findByRole("button", BRING_IT));
    await userEvent.click(await screen.findByRole("button", { name: "Undo: pictures brought in on The Heron Stairs" }));
    await waitFor(() =>
      expect(api.restoreLoreVersion).toHaveBeenCalledWith("c1", "e-heron", "v-1", { ifVersionId: "v-2" }),
    );
    expect(await screen.findByText("Put back.")).toBeInTheDocument();
  });

  it("refuses an Undo once the page has changed, with a sentence", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockResolvedValue(brought);
    api.restoreLoreVersion.mockRejectedValue(Object.assign(new Error("changed"), { status: 409 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", BRING_IT));
    await userEvent.click(await screen.findByRole("button", { name: /^Undo/ }));
    expect(await screen.findByText("The Heron Stairs has changed since. See its History.")).toBeInTheDocument();
  });

  it("keeps the row and gives the server's reason when nothing could be fetched (422)", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockRejectedValue(Object.assign(new Error("That address can't be reached from here."), { status: 422 }));
    renderIt();
    await userEvent.click(await screen.findByRole("button", BRING_IT));
    expect(await screen.findByText("That address can't be reached from here.")).toBeInTheDocument();
    expect(screen.getByRole("button", BRING_IT)).toBeEnabled();
  });

  it("says the pictures are gone on a 409", async () => {
    api.fetchWikiHealth.mockResolvedValue({ ...REPORT, outside_pictures: [OUTSIDE] });
    api.bringPicturesIn.mockRejectedValue(
      Object.assign(new Error("That picture is gone; the page has changed."), { status: 409 }),
    );
    renderIt();
    await userEvent.click(await screen.findByRole("button", BRING_IT));
    expect(await screen.findByText("That picture is gone; the page has changed.")).toBeInTheDocument();
    expect(screen.queryByRole("button", BRING_IT)).not.toBeInTheDocument();
  });
});

it("says so when the reader's role could not be read, and tries again (#1722)", async () => {
  api.fetchCampaigns.mockReset();
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue([{ id: "c1", my_role: "gm" }]);
  renderIt();
  expect(await screen.findByText("Wiki health didn’t load")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("heading", { name: /Wanted pages/ })).toBeInTheDocument();
});

it("says a list as long as the server sends may have more (#1725)", async () => {
  api.fetchWikiHealth.mockResolvedValue({ ...REPORT, orphans: Array.from({ length: 100 }, (_, i) => page(`o${i}`, `Orphan ${i}`)) });
  renderIt();
  const section = (await screen.findByRole("heading", { name: /Orphans/ })).closest("section");
  expect(within(section).getByRole("heading")).toHaveTextContent("100+");
  expect(within(section).getByRole("button", { name: /or more$/ })).toBeInTheDocument();
});
