/**
 * Add to your calendar (#730; from This week): how long the event lasts, and
 * the two drawings of the two ways in.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CalendarMenu, CalendarPanel, eventEnd, googleCalendarUrl, icsHref } from "./calendar.jsx";

const START = "2026-09-22T01:00:00Z";
const session = (o = {}) => ({ id: "s-14", number: 14, title: null, confirmed_time: START, end_time: null, ...o });

it("lasts until the session's end when it has one", () => {
  expect(eventEnd(session({ end_time: "2026-09-22T03:30:00Z" }), 180).toISOString()).toBe(
    "2026-09-22T03:30:00.000Z",
  );
});

it("ignores an end that is not after the start", () => {
  const stale = session({ end_time: "2026-09-02T03:30:00Z" });
  expect(eventEnd(stale, 180).toISOString()).toBe("2026-09-22T04:00:00.000Z");
  expect(eventEnd(session({ end_time: START }), 180).toISOString()).toBe("2026-09-22T04:00:00.000Z");
});

it("lasts as the series plans when there is no end, and four hours as the last resort", () => {
  expect(eventEnd(session(), 180).toISOString()).toBe("2026-09-22T04:00:00.000Z");
  expect(eventEnd(session()).toISOString()).toBe("2026-09-22T05:00:00.000Z");
});

it("names the event by its title, or its number", () => {
  const params = (s) => new URL(googleCalendarUrl(s)).searchParams;
  expect(params(session()).get("text")).toBe("Session 14");
  expect(params(session({ title: "The Coast Road" })).get("text")).toBe("The Coast Road");
  expect(params(session()).get("dates")).toBe("20260922T010000Z/20260922T050000Z");
});

it("draws This week's two buttons", () => {
  render(<CalendarPanel session={session()} />);
  expect(screen.getByRole("link", { name: "Google Calendar" })).toHaveAttribute("target", "_blank");
  expect(screen.getByRole("link", { name: "Download .ics" })).toHaveAttribute("href", icsHref(session()));
});

it("draws the session page's menu, keyboard and all", async () => {
  const open = vi.spyOn(window, "open").mockImplementation(() => null);
  render(<CalendarMenu session={session()} minutes={120} />);
  const trigger = screen.getByRole("button", { name: /Add to your calendar/ });
  expect(trigger).toHaveAttribute("aria-haspopup", "menu");
  trigger.focus();
  await userEvent.keyboard("{ArrowDown}");
  const menu = screen.getByRole("menu", { name: "Add to your calendar" });
  expect(within(menu).getByRole("menuitem", { name: /Google Calendar/ })).toHaveFocus();
  await userEvent.keyboard("{Enter}");
  expect(open).toHaveBeenCalledWith(
    googleCalendarUrl(session(), { minutes: 120 }),
    "_blank",
    "noopener,noreferrer",
  );
  // Choosing closes the menu and gives focus back to the button.
  expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  expect(trigger).toHaveFocus();
  open.mockRestore();
});
