import { useState } from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Bell } from "./index.jsx";

const NOTES = [
  {
    id: "n1",
    kind: "question",
    unread: true,
    what: "Marcus asked the table: “Did anyone actually keep the brass split-key?”",
    meta: "The Amberwake Accord · 20 minutes ago",
    href: "#q1",
  },
  {
    id: "n2",
    kind: "transcript",
    unread: true,
    what: "A transcript to review · Session 13",
    meta: "The Amberwake Accord · 2 hours ago",
    href: "#t1",
  },
  {
    id: "n3",
    kind: "rsvp",
    unread: false,
    what: "Priya is out for Session 14",
    meta: "The Amberwake Accord · 3 days ago",
    href: "#r1",
  },
];

function Demo(props) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button">elsewhere</button>
      <Bell items={NOTES} open={open} onOpen={() => setOpen(true)} onClose={() => setOpen(false)} {...props} />
    </div>
  );
}

const bell = (name = "Notifications, 2 unread") => screen.getByRole("button", { name });
const openIt = async (name) => {
  await userEvent.click(bell(name));
  return screen.getByRole("dialog", { name: "Notifications" });
};

describe("Bell · an invitation to a campaign (#125)", () => {
  const invite = (over) => ({
    id: "n9",
    kind: "members",
    unread: true,
    what: "Dana invited you to The Salt Chapel.",
    meta: "2 minutes ago",
    href: "/join/7qK2vR",
    ...over,
  });

  it("links to the join page while the invitation works", async () => {
    render(<Demo items={[invite()]} />);
    const panel = await openIt("Notifications, 1 unread");
    expect(within(panel).getByRole("link", { name: /Dana invited you to The Salt Chapel\./ })).toHaveAttribute(
      "href",
      "/join/7qK2vR",
    );
  });

  it("is a plain line, with no link, once it was used or withdrawn", async () => {
    render(
      <Demo
        items={[invite({ what: "Dana invited you to The Salt Chapel. The invitation was withdrawn.", href: null })]}
      />,
    );
    const panel = await openIt("Notifications, 1 unread");
    expect(within(panel).getByText(/The invitation was withdrawn\./)).toBeInTheDocument();
    expect(within(panel).queryByRole("link", { name: /invited you/ })).toBeNull();
  });
});

describe("Bell", () => {
  it("carries the count in its name as well as on the badge", () => {
    render(<Demo />);
    expect(bell()).toHaveAttribute("aria-haspopup", "dialog");
    expect(bell()).toHaveAttribute("aria-expanded", "false");
    expect(bell().querySelector(".appbar__badge")).toHaveTextContent("2");
    // The badge repeats what the name already says, so it is not read twice.
    expect(bell().querySelector(".appbar__badge")).toHaveAttribute("aria-hidden", "true");
  });

  it("no badge, and a plain name, when nothing is unread", () => {
    render(<Demo items={NOTES.map((n) => ({ ...n, unread: false }))} />);
    const b = bell("Notifications");
    expect(b.querySelector(".appbar__badge")).toBeNull();
  });

  it("opens a dialog, not a menu: the rows are links and the panel has a heading", async () => {
    render(<Demo />);
    const panel = await openIt();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(within(panel).getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /Priya is out for Session 14/ })).toHaveAttribute("href", "#r1");
    expect(within(panel).getByRole("link", { name: "Notification settings" })).toBeInTheDocument();
  });

  it("says unread in words as well as in weight and a dot", async () => {
    render(<Demo />);
    const panel = await openIt();
    const rows = within(panel).getAllByRole("listitem");
    expect(rows[0]).toHaveClass("notes__row--unread");
    expect(rows[0].querySelector(".notes__dot")).not.toBeNull();
    expect(within(rows[0]).getByRole("link")).toHaveAccessibleName(/unread/);
    expect(rows[2]).not.toHaveClass("notes__row--unread");
    expect(rows[2].querySelector(".notes__dot")).toBeNull();
  });

  it("drops a kind it does not know rather than drawing it wrong", async () => {
    render(<Demo items={[...NOTES, { id: "n9", kind: "weather", what: "It is raining", meta: "now", href: "#w" }]} />);
    const panel = await openIt();
    expect(within(panel).getAllByRole("listitem")).toHaveLength(3);
    expect(screen.queryByText("It is raining")).not.toBeInTheDocument();
  });

  it("focus goes into the panel, Tab moves inside it, Escape closes and comes back", async () => {
    render(<Demo />);
    const panel = await openIt();
    expect(panel).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Mark all read" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(bell()).toHaveFocus();
  });

  it("a press outside closes it", async () => {
    render(<Demo />);
    await openIt();
    await userEvent.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("marks everything read, and offers nothing to do when there is nothing", async () => {
    const onMarkAll = vi.fn();
    const { unmount } = render(<Demo onMarkAll={onMarkAll} />);
    await openIt();
    await userEvent.click(screen.getByRole("button", { name: "Mark all read" }));
    expect(onMarkAll).toHaveBeenCalledTimes(1);
    unmount();

    render(<Demo items={NOTES.map((n) => ({ ...n, unread: false }))} />);
    await openIt("Notifications");
    expect(screen.queryByRole("button", { name: "Mark all read" })).not.toBeInTheDocument();
    expect(screen.getByText("All read")).toBeInTheDocument();
  });

  it("marks one row read on its own (IS-160)", async () => {
    const onRead = vi.fn();
    render(<Demo onRead={onRead} />);
    const panel = await openIt();
    const rows = within(panel).getAllByRole("listitem");
    expect(within(rows[2]).queryByRole("button")).not.toBeInTheDocument();
    await userEvent.click(within(rows[1]).getByRole("button", { name: /Mark as read/ }));
    expect(onRead).toHaveBeenCalledWith("n2");
  });

  describe("opening a row marks it read (#1020)", () => {
    const rowLink = (panel, name) => within(panel).getByRole("link", { name });

    it("on a click of its link, once", async () => {
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      await userEvent.click(rowLink(panel, /A transcript to review/));
      expect(onRead).toHaveBeenCalledTimes(1);
      expect(onRead).toHaveBeenCalledWith("n2");
    });

    it("on Enter on the focused link", async () => {
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      rowLink(panel, /Marcus asked the table/).focus();
      await userEvent.keyboard("{Enter}");
      expect(onRead).toHaveBeenCalledTimes(1);
      expect(onRead).toHaveBeenCalledWith("n1");
    });

    it("on ctrl-click and on middle-click, which open a new tab", async () => {
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      const link = rowLink(panel, /A transcript to review/);
      fireEvent.click(link, { ctrlKey: true });
      expect(onRead).toHaveBeenCalledTimes(1);
      fireEvent(link, new MouseEvent("auxclick", { bubbles: true, cancelable: true, button: 1 }));
      expect(onRead).toHaveBeenCalledTimes(2);
      expect(onRead).toHaveBeenLastCalledWith("n2");
      // Any other auxiliary button (right-click's own event aside) is not opening it.
      fireEvent(link, new MouseEvent("auxclick", { bubbles: true, cancelable: true, button: 2 }));
      expect(onRead).toHaveBeenCalledTimes(2);
    });

    it("not for a row that is already read", async () => {
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      await userEvent.click(rowLink(panel, /Priya is out for Session 14/));
      fireEvent(
        rowLink(panel, /Priya is out for Session 14/),
        new MouseEvent("auxclick", { bubbles: true, cancelable: true, button: 1 }),
      );
      expect(onRead).not.toHaveBeenCalled();
    });

    it("before anything between the link and React's root can swallow the click", async () => {
      // The frame closes the panel from a native click listener below React's
      // root, and a browser flushes that between the two listeners: so the row
      // is gone before a bubble-phase `onClick` is dispatched. A listener that
      // stops the click's bubble stands in for it here.
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      panel.addEventListener("click", (e) => e.stopPropagation());
      await userEvent.click(rowLink(panel, /A transcript to review/));
      expect(onRead).toHaveBeenCalledWith("n2");
    });

    it("leaves the separate control alone: it marks without opening", async () => {
      const onRead = vi.fn();
      render(<Demo onRead={onRead} />);
      const panel = await openIt();
      await userEvent.click(within(panel).getAllByRole("button", { name: /Mark as read/ })[0]);
      expect(onRead).toHaveBeenCalledTimes(1);
    });
  });

  // The thing a row is about can be deleted after the row is written. The
  // server says so rather than dropping the row, and a row with nowhere to go
  // must not be a dead link in the tab order.
  it("draws a row with nowhere to go as plain text, not a link", async () => {
    const gone = [
      {
        id: "n9",
        kind: "session",
        unread: true,
        what: "No longer available",
        meta: "The Amberwake Accord · last week",
        unavailable: true,
      },
    ];
    render(<Demo items={gone} />);
    const panel = await openIt("Notifications, 1 unread");

    const row = within(panel).getByRole("listitem");
    expect(within(row).getByText("No longer available")).toBeInTheDocument();
    expect(within(row).queryByRole("link")).not.toBeInTheDocument();
    // Still markable: the row is gone, the fact that it was unread is not.
    expect(within(panel).getByRole("button", { name: /Mark as read/ })).toBeInTheDocument();
  });

  it("says what turns up here when nothing has", async () => {
    render(<Demo items={[]} />);
    await openIt("Notifications");
    expect(screen.getByText(/Nothing needs you/)).toHaveClass("menu__empty");
  });

  it("offers Show older only when it is given a way to fetch them", async () => {
    const onMore = vi.fn();
    const { rerender } = render(<Demo />);
    await openIt();
    expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument();
    rerender(<Demo onMore={onMore} />);
    await userEvent.click(screen.getByRole("button", { name: "Show older" }));
    expect(onMore).toHaveBeenCalledTimes(1);
  });

  it("says Loading… on a busy Show older, and does not fire it again", async () => {
    const onMore = vi.fn();
    render(<Demo onMore={onMore} moreBusy />);
    await openIt();
    await userEvent.click(screen.getByRole("button", { name: "Loading…" }));
    expect(onMore).not.toHaveBeenCalled();
  });

  it("says it is loading", async () => {
    render(<Demo items={[]} loading />);
    await openIt("Notifications");
    expect(screen.getByRole("status")).toHaveTextContent("Loading your notifications…");
  });

  it("says it did not load, and offers the way back", async () => {
    const onRetry = vi.fn();
    render(<Demo items={[]} error="The server did not answer." onRetry={onRetry} />);
    await openIt("Notifications");
    expect(screen.getByRole("alert")).toHaveTextContent("Wayside Table couldn’t load your notifications.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
