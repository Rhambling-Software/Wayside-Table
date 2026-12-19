/**
 * A played session's tabs (D27, #730): links, one of them the page you are
 * on, with a count where there is one — and a list, so another view is one
 * more entry (lane 7's Talk, D59).
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import SessionTabs from "./SessionTabs.jsx";

const TABS = [
  { id: "read", label: "Read the recap", icon: "recap", href: "/sessions/s-13" },
  { id: "review", label: "Review", icon: "edit", href: "/sessions/s-13/review", count: "3 to do" },
];

it("is a named navigation of links, the current one marked as the page", () => {
  render(<SessionTabs tabs={TABS} active="read" />);
  const nav = screen.getByRole("navigation", { name: "This session" });
  const read = within(nav).getByRole("link", { name: "Read the recap" });
  expect(read).toHaveAttribute("href", "/sessions/s-13");
  expect(read).toHaveAttribute("aria-current", "page");
  const review = within(nav).getByRole("link", { name: "Review 3 to do" });
  expect(review).toHaveAttribute("href", "/sessions/s-13/review");
  expect(review).not.toHaveAttribute("aria-current");
});

it("says a count only where there is one", () => {
  render(<SessionTabs tabs={[TABS[0], { ...TABS[1], count: null }]} active="review" />);
  expect(screen.getByRole("link", { name: "Review" })).toHaveAttribute("aria-current", "page");
});

it("takes another view as one more entry", () => {
  render(
    <SessionTabs
      tabs={[...TABS, { id: "talk", label: "Talk", icon: "discussions", href: "/sessions/s-13/talk" }]}
      active="read"
    />,
  );
  expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["Read the recap", "Review 3 to do", "Talk"]);
});

it("routes a plain click through the page's router", async () => {
  const go = vi.fn();
  const routed = (href) => ({
    href,
    onClick: (e) => {
      e.preventDefault();
      go(href);
    },
  });
  render(<SessionTabs tabs={TABS} active="read" routed={routed} />);
  await userEvent.click(screen.getByRole("link", { name: /Review/ }));
  expect(go).toHaveBeenCalledWith("/sessions/s-13/review");
});
