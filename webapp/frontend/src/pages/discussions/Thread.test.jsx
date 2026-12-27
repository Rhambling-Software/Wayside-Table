/**
 * A thread (CAMP-20), with the server stubbed. What it promises is mostly
 * about who may do what, so the tests are organised by reader: the one who
 * asked, another player, and the GM.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import Thread from "./Thread.jsx";
import { ApiError } from "../../api/client.js";
import { searchCampaign } from "../../api/search.js";
import { CAMPAIGN, DANA, GMS, MEMBERS, MINE, PRIYA, author, post, thread } from "./testData.js";

const api = vi.hoisted(() => ({
  user: { id: "u-priya" },
  fetchThread: vi.fn(),
  markThreadRead: vi.fn().mockResolvedValue(undefined),
  followThread: vi.fn(),
  markAnswer: vi.fn(),
  replyToThread: vi.fn(),
  checkNoteAudience: vi.fn(),
  setVerdict: vi.fn(),
  lockThread: vi.fn(),
  deleteThread: vi.fn(),
  restoreThread: vi.fn(),
  hidePost: vi.fn(),
  deletePost: vi.fn(),
  editPost: vi.fn(),
  makeCanon: vi.fn(),
  previewAudienceChange: vi.fn(),
  updateThread: vi.fn(),
  fetchMembers: vi.fn(),
}));
vi.mock("../../api/discussions.js", () => ({
  fetchThread: api.fetchThread,
  markThreadRead: api.markThreadRead,
  followThread: api.followThread,
  markAnswer: api.markAnswer,
  replyToThread: api.replyToThread,
  checkNoteAudience: api.checkNoteAudience,
  setVerdict: api.setVerdict,
  lockThread: api.lockThread,
  deleteThread: api.deleteThread,
  restoreThread: api.restoreThread,
  hidePost: api.hidePost,
  deletePost: api.deletePost,
  editPost: api.editPost,
  makeCanon: api.makeCanon,
  previewAudienceChange: api.previewAudienceChange,
  updateThread: api.updateThread,
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: api.fetchMembers }));
vi.mock("../../api/search.js", () => ({ searchCampaign: vi.fn().mockResolvedValue({ items: [] }) }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: api.user }) }));

function renderThread() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/discussions/t1`]}>
      <Routes>
        <Route path="/campaigns/:id/discussions/:threadId" element={<Thread />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => {
  api.user = { id: DANA.user_id };
};

beforeEach(() => {
  api.user = { id: PRIYA.user_id };
  api.fetchMembers.mockResolvedValue(MEMBERS);
  api.fetchThread.mockResolvedValue(thread());
  searchCampaign.mockResolvedValue({ items: [] });
});
afterEach(() => vi.clearAllMocks());

/** Whether closing the tab now would be asked about. */
const asksBeforeLeaving = () => {
  const ev = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(ev);
  return ev.defaultPrevented;
};

describe("leaving it", () => {
  it("asks while a reply is typed and not posted (#1820)", async () => {
    api.replyToThread.mockResolvedValue({});
    renderThread();
    const box = await screen.findByRole("textbox", { name: "Reply" });
    expect(asksBeforeLeaving()).toBe(false);
    await userEvent.type(box, "I'll bring the map.");
    expect(asksBeforeLeaving()).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: /^(Post|Reply)/ }));
    await waitFor(() => expect(box).toHaveValue(""));
    await waitFor(() => expect(asksBeforeLeaving()).toBe(false));
  });
});

describe("reading it", () => {
  it("marks the thread read once when it is shown, and not again on a refetch that changed nothing (#1163)", async () => {
    renderThread();
    await screen.findAllByRole("article");
    expect(api.markThreadRead).toHaveBeenCalledTimes(1);
    expect(api.markThreadRead).toHaveBeenCalledWith("t1", "c1", "2026-09-26T09:20:00Z");
    window.dispatchEvent(new Event("focus"));
    await waitFor(() => expect(api.fetchThread).toHaveBeenCalledTimes(2));
    expect(api.markThreadRead).toHaveBeenCalledTimes(1);
  });

  it("marks it again once when a refetch brings a new post into view", async () => {
    const base = thread();
    renderThread();
    await screen.findAllByRole("article");
    api.fetchThread.mockResolvedValue({
      ...base,
      posts: [...base.posts, post({ id: "p-late", author: author(DANA), body: "Arrived while reading." })],
    });
    window.dispatchEvent(new Event("focus"));
    await screen.findByText("Arrived while reading.");
    await waitFor(() => expect(api.markThreadRead).toHaveBeenCalledTimes(2));
    window.dispatchEvent(new Event("focus"));
    await waitFor(() => expect(api.fetchThread.mock.calls.length).toBeGreaterThanOrEqual(3));
    expect(api.markThreadRead).toHaveBeenCalledTimes(2);
  });

  it("does not mark while the tab is hidden, only once it is visible", async () => {
    let state = "hidden";
    const spy = vi.spyOn(document, "visibilityState", "get").mockImplementation(() => state);
    try {
      renderThread();
      await screen.findAllByRole("article");
      expect(api.markThreadRead).not.toHaveBeenCalled();
      state = "visible";
      document.dispatchEvent(new Event("visibilitychange"));
      await waitFor(() => expect(api.markThreadRead).toHaveBeenCalledTimes(1));
      // The refetch the same event triggers changes nothing: no second post.
      await waitFor(() => expect(api.fetchThread).toHaveBeenCalledTimes(2));
      expect(api.markThreadRead).toHaveBeenCalledTimes(1);
    } finally {
      spy.mockRestore();
    }
  });

  it("does not mark a thread it could not show", async () => {
    api.fetchThread.mockRejectedValue(new ApiError("Thread not found", 404));
    renderThread();
    await screen.findByText(/isn’t here|not found/i);
    expect(api.markThreadRead).not.toHaveBeenCalled();
  });

  it("draws the question, then the replies oldest first, each with its person", async () => {
    renderThread();
    expect(await screen.findByRole("heading", { level: 1, name: "Did anyone actually keep the brass split-key?" })).toBeInTheDocument();
    const posts = screen.getAllByRole("article");
    expect(posts.map((p) => p.querySelector(".post__body").textContent)).toEqual([
      "Wren remembers Bastian picking it up in the Drowned Halls.",
      "Ossian has it, I think.",
      "It went into the river with the bridge.",
    ]);
    // The person, their own pronouns, and who they play (#653).
    expect(posts[1]).toHaveTextContent("Priya (you)");
    expect(posts[1]).toHaveTextContent("she/they · plays Ossian Vale");
    expect(posts[2]).toHaveTextContent("she/her · runs the table");
    expect(screen.getByText("Question")).toBeInTheDocument();
    expect(screen.getByText(/Started by Marcus/)).toBeInTheDocument();
    expect(screen.getByText("Everyone at the table")).toBeInTheDocument();
  });

  describe("what was unread when it was opened (#1020)", () => {
    const withNew = (over = {}) =>
      thread({
        read_through: "2026-09-26T09:05:00Z",
        posts: [
          post({ id: "p0", is_opening: true, author: author(DANA), body: "Opening.", created_at: "2026-09-26T09:00:00Z" }),
          post({ id: "p1", author: author(DANA), body: "Seen already.", created_at: "2026-09-26T09:04:00Z" }),
          post({ id: "p2", author: author(DANA), body: "First new.", created_at: "2026-09-26T09:10:00Z", is_new: true }),
          post({ id: "p3", author: author(DANA), body: "Second new.", created_at: "2026-09-26T09:20:00Z", is_new: true }),
        ],
        ...over,
      });

    it("marks each post that was new, in words and a dot, not by colour alone", async () => {
      api.fetchThread.mockResolvedValue(withNew());
      renderThread();
      const posts = await screen.findAllByRole("article");
      expect(within(posts[0]).queryByText("New")).not.toBeInTheDocument();
      expect(within(posts[1]).queryByText("New")).not.toBeInTheDocument();
      expect(posts[2]).toHaveClass("post--new");
      expect(posts[3]).toHaveClass("post--new");
      expect(within(posts[2]).getByText("New")).toBeInTheDocument();
      expect(within(posts[3]).getByText("New")).toBeInTheDocument();
      expect(posts[2].querySelector(".post__newdot")).toHaveAttribute("aria-hidden", "true");
    });

    it("draws one 'New since you were last here' line, just above the first of them", async () => {
      api.fetchThread.mockResolvedValue(withNew());
      renderThread();
      const line = await screen.findByText("New since you were last here");
      expect(screen.getAllByText("New since you were last here")).toHaveLength(1);
      const posts = screen.getAllByRole("article");
      expect(line.nextElementSibling).toBe(posts[2]);
    });

    it("keeps them marked after the thread is read again, which says nothing is new", async () => {
      api.fetchThread.mockResolvedValueOnce(withNew());
      renderThread();
      await screen.findAllByRole("article");
      // The server marked it read on the first read: a refresh on focus now
      // answers with nothing new, and a fourth reply from someone else.
      api.fetchThread.mockResolvedValue(
        withNew({
          read_through: "2026-09-26T09:30:00Z",
          posts: [
            post({ id: "p0", is_opening: true, author: author(DANA), body: "Opening." }),
            post({ id: "p1", author: author(DANA), body: "Seen already." }),
            post({ id: "p2", author: author(DANA), body: "First new." }),
            post({ id: "p3", author: author(DANA), body: "Second new." }),
            post({ id: "p4", author: author(DANA), body: "Arrived while reading.", is_new: true }),
          ],
        }),
      );
      window.dispatchEvent(new Event("focus"));
      await screen.findByText("Arrived while reading.");
      const posts = screen.getAllByRole("article");
      expect(posts.map((p) => p.classList.contains("post--new"))).toEqual([false, false, true, true, true]);
      // The line stays where it was drawn on the first read.
      expect(screen.getByText("New since you were last here").nextElementSibling).toBe(posts[2]);
      expect(api.fetchThread).toHaveBeenCalledTimes(2);
    });

    it("marks them, with no 'since you were last here', for a thread never opened before", async () => {
      api.fetchThread.mockResolvedValue(withNew({ read_through: null }));
      renderThread();
      const posts = await screen.findAllByRole("article");
      expect(posts[2]).toHaveClass("post--new");
      expect(screen.queryByText("New since you were last here")).not.toBeInTheDocument();
    });

    it("marks nothing when nothing was new", async () => {
      renderThread();
      await screen.findAllByRole("article");
      expect(document.querySelector(".post--new")).toBeNull();
      expect(screen.queryByText("New since you were last here")).not.toBeInTheDocument();
    });

    it("does not scroll to the first of them (D237: nothing the reader did not ask for glides)", async () => {
      const scroll = vi.fn();
      Element.prototype.scrollIntoView = scroll;
      api.fetchThread.mockResolvedValue(withNew());
      renderThread();
      await screen.findAllByRole("article");
      expect(scroll).not.toHaveBeenCalled();
    });
  });

  it("says a thread the reader cannot see is not here", async () => {
    api.fetchThread.mockRejectedValue(new ApiError("Thread not found", 404));
    renderThread();
    expect(await screen.findByRole("heading", { level: 1, name: "This thread isn’t here" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Discussions" })).toHaveAttribute(
      "href",
      `/campaigns/${CAMPAIGN}/discussions`,
    );
  });

  it("says a post was hidden, and never shows its words", async () => {
    api.fetchThread.mockResolvedValue(
      thread({
        posts: [
          post({ id: "p0", is_opening: true }),
          post({ id: "p1", body: null, hidden: { at: "2026-09-26T10:00:00Z", by: DANA } }),
        ],
      }),
    );
    renderThread();
    expect(await screen.findByText("A post was hidden by Dana.")).toBeInTheDocument();
  });

  it("says an edit, and whose it was (T9(a))", async () => {
    api.fetchThread.mockResolvedValue(
      thread({
        posts: [
          post({ id: "p0", is_opening: true, edited: { at: "2026-09-26T10:00:00Z", by: null } }),
          post({ id: "p1", edited: { at: "2026-09-26T10:00:00Z", by: DANA } }),
        ],
      }),
    );
    renderThread();
    const posts = await screen.findAllByRole("article");
    expect(posts[0]).toHaveTextContent("Edited");
    expect(posts[1]).toHaveTextContent("Edited by Dana");
  });

  it("has no box to type into once it is locked, and says so", async () => {
    api.fetchThread.mockResolvedValue(thread({ locked: { at: "2026-09-18T12:00:00Z", by: DANA } }));
    renderThread();
    const day = new Date("2026-09-18T12:00:00Z").toLocaleDateString(undefined, { day: "numeric", month: "long" });
    expect(await screen.findByText(`Dana locked this thread on ${day}. It can still be read.`)).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Reply" })).not.toBeInTheDocument();
  });

  it("keeps what somebody was writing when it is locked under them (#1750)", async () => {
    const user = userEvent.setup();
    renderThread();
    await user.type(await screen.findByRole("textbox", { name: "Reply" }), "It went into the river.");
    api.replyToThread.mockRejectedValue(new ApiError("The thread is locked", 409));
    api.fetchThread.mockResolvedValue(thread({ locked: { at: "2026-09-18T12:00:00Z", by: DANA } }));
    await user.click(screen.getByRole("button", { name: "Reply" }));
    expect(
      await screen.findByText("The thread was locked while you were writing. What you wrote is still here."),
    ).toBeInTheDocument();
    expect(screen.getByText(/Dana locked this thread/)).toBeInTheDocument();
    const box = screen.getByRole("textbox", { name: "Reply" });
    expect(box).toHaveValue("It went into the river.");
    expect(box).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Reply" })).not.toBeInTheDocument();
  });
});

describe("an action that finds nothing there (#1750)", () => {
  const follow = async () => {
    const user = userEvent.setup();
    renderThread();
    const button = await screen.findByRole("button", { name: "Follow" });
    api.followThread.mockRejectedValue(new ApiError("Post not found", 404));
    return () => user.click(button);
  };

  it("keeps the thread on screen while it is still there", async () => {
    const press = await follow();
    await press();
    expect(await screen.findByText("Post not found")).toBeInTheDocument();
    expect(screen.getAllByRole("article").length).toBeGreaterThan(0);
  });

  it("says the thread is gone when it is", async () => {
    const press = await follow();
    api.fetchThread.mockRejectedValue(new ApiError("Thread not found", 404));
    await press();
    expect(await screen.findByText(/isn’t here|not found/i)).toBeInTheDocument();
    expect(screen.queryAllByRole("article")).toHaveLength(0);
  });
});

describe("the one who asked", () => {
  beforeEach(() => api.fetchThread.mockResolvedValue(thread({ started_by_you: true })));

  it("marks the reply that settles it — never the question itself", async () => {
    const user = userEvent.setup();
    api.markAnswer.mockResolvedValue(
      thread({
        started_by_you: true,
        state: "answered",
        posts: [
          post({ id: "p0", is_opening: true }),
          post({ id: "p1" }),
          post({ id: "p2", author: author(DANA), is_answer: true, body: "It went into the river." }),
        ],
      }),
    );
    renderThread();
    const posts = await screen.findAllByRole("article");
    expect(within(posts[0]).queryByRole("button", { name: "Mark as the answer" })).not.toBeInTheDocument();
    await user.click(within(posts[2]).getByRole("button", { name: "Mark as the answer" }));
    expect(api.markAnswer).toHaveBeenCalledWith("t1", "p2");
    expect(await screen.findByText("The answer")).toBeInTheDocument();
    expect(screen.getByText("Answered")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark as the answer" })).not.toBeInTheDocument();
  });

  it("follows and unfollows, as a real toggle", async () => {
    const user = userEvent.setup();
    api.followThread.mockResolvedValue({ following: true });
    renderThread();
    const follow = await screen.findByRole("button", { name: "Follow" });
    expect(follow).toHaveAttribute("aria-pressed", "false");
    await user.click(follow);
    expect(api.followThread).toHaveBeenCalledWith("t1", true);
    expect(await screen.findByRole("button", { name: "Following" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("another player", () => {
  it("cannot mark an answer, and replies to exactly the thread's audience", async () => {
    const user = userEvent.setup();
    api.replyToThread.mockResolvedValue(post({ id: "p9" }));
    renderThread();
    await screen.findAllByRole("article");
    expect(screen.queryByRole("button", { name: "Mark as the answer" })).not.toBeInTheDocument();
    expect(screen.getByText("Seen by everyone who can read this thread: everyone at the table")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make it a note for fewer people" })).not.toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Reply" }), "Checked: it’s in Ossian’s pack.");
    await user.click(screen.getByRole("button", { name: "Reply" }));
    expect(api.replyToThread).toHaveBeenCalledWith("t1", { body: "Checked: it’s in Ossian’s pack.", audience: null });
    // Read again after posting, so the reply is the server's and in its place.
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Reply" })).toHaveValue(""));
    expect(api.fetchThread.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("edits their own post", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(
      thread({ posts: [post({ id: "p0", is_opening: true, author: author(DANA) }), post({ id: "p1", can_edit: true })] }),
    );
    api.editPost.mockResolvedValue(post({ id: "p1", body: "Ossian has it." }));
    renderThread();
    const posts = await screen.findAllByRole("article");
    await user.click(within(posts[1]).getByRole("button", { name: "Edit" }));
    const box = screen.getByRole("textbox", { name: "Edit the post" });
    await user.clear(box);
    await user.type(box, "Ossian has it.");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(api.editPost).toHaveBeenCalledWith("p1", "Ossian has it.");
  });

  it("says at once that a reply needs some words (#1754)", async () => {
    const user = userEvent.setup();
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Reply" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write something first.");
    expect(screen.getByRole("textbox", { name: "Reply" })).toHaveAccessibleDescription("Write something first.");
  });

  it("moves into the box to edit, and back out of it (#1754)", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(
      thread({ posts: [post({ id: "p0", is_opening: true, author: author(DANA) }), post({ id: "p1", can_edit: true })] }),
    );
    renderThread();
    const mine = (await screen.findAllByRole("article"))[1];
    await user.click(within(mine).getByRole("button", { name: "Edit" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Edit the post" })).toHaveFocus());
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(within(mine).getByRole("button", { name: "Edit" })).toHaveFocus());
  });
});

describe("the GM", () => {
  beforeEach(asGm);

  it("confirms a rumour, and the page says it is true in the story", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(thread({ kind: "rumour", you_are_gm: true, title: "Someone saw Quill" }));
    api.setVerdict.mockResolvedValue(
      thread({
        kind: "rumour",
        state: "confirmed",
        you_are_gm: true,
        title: "Someone saw Quill",
        verdict: { verdict: "confirmed", at: "2026-09-26T10:00:00Z", by: DANA },
      }),
    );
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Confirm it" }));
    expect(api.setVerdict).toHaveBeenCalledWith("t1", "confirmed");
    expect(await screen.findByText("Dana confirmed this. It is true in the story.")).toBeInTheDocument();
    expect(screen.getByText("Rumor · confirmed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm it" })).not.toBeInTheDocument();
  });

  it("is told before posting that a note cannot reach further than its thread (IS-145)", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(thread({ you_are_gm: true, audience: MINE }));
    const reason = "This thread is only Priya and you, so a post in it cannot reach further.";
    api.checkNoteAudience.mockResolvedValue({ ok: false, reason });
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Make it a note for fewer people" }));
    const dialog = screen.getByRole("dialog", { name: "Who can see this" });
    expect(within(dialog).getByText("A note for fewer people")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("checkbox", { name: /^Marcus/ }));
    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(api.checkNoteAudience).toHaveBeenCalledWith("t1", {
        kind: "chosen",
        people: [{ user_id: "u-marcus" }],
        by: "players",
      }),
    );
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Post the note" })).toBeDisabled();
  });

  it("posts a note to exactly the people chosen for it", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(thread({ you_are_gm: true }));
    api.checkNoteAudience.mockResolvedValue({ ok: true });
    api.replyToThread.mockResolvedValue(post({ id: "p9" }));
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Make it a note for fewer people" }));
    const dialog = screen.getByRole("dialog", { name: "Who can see this" });
    await user.click(within(dialog).getByRole("checkbox", { name: /^Marcus/ }));
    await user.keyboard("{Escape}");
    await user.type(screen.getByRole("textbox", { name: "A note" }), "Only you saw it.");
    await user.click(screen.getByRole("button", { name: "Post the note" }));
    await waitFor(() =>
      expect(api.replyToThread).toHaveBeenCalledWith("t1", {
        body: "Only you saw it.",
        audience: { kind: "chosen", people: [{ user_id: "u-marcus" }], by: "players" },
      }),
    );
  });

  it("widens a private thread only once she has seen who it lets in (IS-142)", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(
      thread({ you_are_gm: true, audience: MINE, started_by: author(PRIYA), started_by_you: false }),
    );
    api.previewAudienceChange.mockResolvedValue({
      gains: [
        { user_id: "u-marcus", name: "Marcus" },
        { user_id: "u-tomas", name: "Tomás" },
      ],
      loses: [],
    });
    api.updateThread.mockResolvedValue(thread({ you_are_gm: true, audience: { kind: "table", people: [], by: "players", gms: GMS } }));
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Who can see this: Priya and you" }));
    await user.click(screen.getByRole("radio", { name: /Everyone at the table/ }));
    const ask = await screen.findByRole("dialog", { name: "Let everyone at the table see this?" });
    expect(ask).toHaveTextContent("Marcus and Tomás will see the whole thread, including Priya’s first post. Priya is told.");
    expect(api.updateThread).not.toHaveBeenCalled();
    await user.click(within(ask).getByRole("button", { name: "Widen it" }));
    expect(api.updateThread).toHaveBeenCalledWith("t1", { audience: { kind: "table" } });
  });

  it("asks before deleting a post, offering to hide it instead", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(thread({ you_are_gm: true }));
    api.deletePost.mockResolvedValue(null);
    renderThread();
    const posts = await screen.findAllByRole("article");
    // The opening post is never deleted on its own.
    await user.click(within(posts[0]).getByRole("button", { name: "Moderate this post" }));
    expect(screen.queryByRole("menuitem", { name: "Delete it" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.click(within(posts[1]).getByRole("button", { name: "Moderate this post" }));
    expect(screen.getByRole("menuitem", { name: "Edit Priya’s post" })).toBeInTheDocument();
    await user.click(screen.getByRole("menuitem", { name: "Delete it" }));
    const ask = await screen.findByRole("dialog", { name: "Delete Priya’s post?" });
    expect(within(ask).getByRole("button", { name: "Hide it instead" })).toBeInTheDocument();
    await user.click(within(ask).getByRole("button", { name: "Delete it" }));
    expect(api.deletePost).toHaveBeenCalledWith("p1");
  });

  it("deletes the thread at once, with Undo where it happened (D12)", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(thread({ you_are_gm: true }));
    api.deleteThread.mockResolvedValue({ id: "t1", deleted_at: "2026-09-26T10:00:00Z" });
    api.restoreThread.mockResolvedValue(thread({ you_are_gm: true }));
    renderThread();
    await user.click(await screen.findByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "Delete the thread" }));
    expect(await screen.findByText("“Did anyone actually keep the brass split-key?” is deleted.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(api.restoreThread).toHaveBeenCalledWith("t1");
    expect(await screen.findByRole("heading", { level: 1, name: "Did anyone actually keep the brass split-key?" })).toBeInTheDocument();
  });

  it("makes a marked answer canon as a new article (IS-146)", async () => {
    const user = userEvent.setup();
    api.fetchThread.mockResolvedValue(
      thread({
        you_are_gm: true,
        state: "answered",
        posts: [post({ id: "p0", is_opening: true }), post({ id: "p1", author: author(DANA), is_answer: true })],
      }),
    );
    api.makeCanon.mockResolvedValue({ lore_entry_id: "l1" });
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Make it canon" }));
    const ask = await screen.findByRole("dialog", { name: "Make this answer canon" });
    await user.click(within(ask).getByRole("button", { name: "Make it canon" }));
    expect(api.makeCanon).toHaveBeenCalledWith("p1", {
      target: "new",
      title: "Did anyone actually keep the brass split-key?",
      entry_type: "historical_event",
    });
  });

  it("says how many articles match, and when none do (#1754)", async () => {
    const user = userEvent.setup();
    searchCampaign.mockImplementation((_id, q) =>
      Promise.resolve({ items: q === "ledger" ? [{ id: "l1", kind: "wiki", title: "The Tidewatch Ledger" }] : [] }),
    );
    api.fetchThread.mockResolvedValue(
      thread({
        you_are_gm: true,
        state: "answered",
        posts: [post({ id: "p0", is_opening: true }), post({ id: "p1", author: author(DANA), is_answer: true })],
      }),
    );
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Make it canon" }));
    const ask = await screen.findByRole("dialog", { name: "Make this answer canon" });
    await user.click(within(ask).getByRole("radio", { name: /A section of an existing one/ }));
    const box = within(ask).getByRole("searchbox");
    await user.type(box, "ledger");
    expect(await within(ask).findByText("1 article")).toBeInTheDocument();
    await user.type(box, "s");
    // Nothing is said about the new word until its own answer is in.
    expect(within(ask).queryByText("1 article")).toBeNull();
    expect(await within(ask).findByText("No articles match.")).toBeInTheDocument();
  });

  it("says when the article search didn't answer, and asks again (#1753)", async () => {
    const user = userEvent.setup();
    searchCampaign.mockReset().mockRejectedValueOnce(new Error("network down")).mockResolvedValue({ items: [] });
    api.fetchThread.mockResolvedValue(
      thread({
        you_are_gm: true,
        state: "answered",
        posts: [post({ id: "p0", is_opening: true }), post({ id: "p1", author: author(DANA), is_answer: true })],
      }),
    );
    renderThread();
    await user.click(await screen.findByRole("button", { name: "Make it canon" }));
    const ask = await screen.findByRole("dialog", { name: "Make this answer canon" });
    await user.click(within(ask).getByRole("radio", { name: /A section of an existing one/ }));
    await user.type(within(ask).getByRole("searchbox"), "ledger");
    expect(await within(ask).findByText("The search didn’t answer.")).toBeInTheDocument();
    expect(within(ask).queryByText("No articles match.")).toBeNull();
    await user.click(within(ask).getByRole("button", { name: "Try again" }));
    expect(await within(ask).findByText("No articles match.")).toBeInTheDocument();
  });

  it("offers no canon on a narrower thread (T7(a))", async () => {
    api.fetchThread.mockResolvedValue(
      thread({
        you_are_gm: true,
        state: "answered",
        audience: MINE,
        posts: [post({ id: "p0", is_opening: true }), post({ id: "p1", author: author(DANA), is_answer: true })],
      }),
    );
    renderThread();
    expect(await screen.findByText("The answer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make it canon" })).not.toBeInTheDocument();
  });

  // The party's answer would land in a page the whole table reads, so it waits
  // for lane 8's party blocks as the server does (CANON_AUDIENCES).
  it("offers no canon on a party thread either", async () => {
    api.fetchThread.mockResolvedValue(
      thread({
        you_are_gm: true,
        state: "answered",
        audience: { kind: "party", user: null, people: [], by: "players", gms: GMS },
        posts: [post({ id: "p0", is_opening: true }), post({ id: "p1", author: author(DANA), is_answer: true })],
      }),
    );
    renderThread();
    expect(await screen.findByText("The answer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make it canon" })).not.toBeInTheDocument();
  });
});
