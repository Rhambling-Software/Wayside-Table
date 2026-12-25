/**
 * Remind who hasn't answered (D302): the GM's button, its limit shown as a
 * disabled reason, and the quiet line afterwards.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import RemindUnanswered, { NOBODY_LINKED, nextAllowed, remindedLine } from "./RemindUnanswered.jsx";

const api = vi.hoisted(() => ({ remindUnanswered: vi.fn() }));
vi.mock("../../api/sessions.js", () => ({ remindUnanswered: api.remindUnanswered }));

const session = (over = {}) => ({
  id: "s1",
  status: "confirmed",
  scheduling_mode: "direct",
  rsvp_nudged_at: null,
  ...over,
});
const gm = { user_id: "u-gm", role: "gm", status: null };
const ana = { user_id: "u-ana", role: "player", status: null };
const bea = { user_id: "u-bea", role: "player", status: "maybe" };

const BUTTON = { name: /Remind who hasn’t answered/ };

beforeEach(() => api.remindUnanswered.mockReset());

describe("RemindUnanswered", () => {
  it("is there for a GM when somebody has not answered", () => {
    render(<RemindUnanswered session={session()} roster={[gm, ana, bea]} isGm />);
    expect(screen.getByRole("button", BUTTON)).toBeEnabled();
  });

  it("is not there for a player", () => {
    render(<RemindUnanswered session={session()} roster={[gm, ana]} isGm={false} />);
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
  });

  it("is not there when only the GM, or nobody, is unanswered (a maybe is an answer)", () => {
    const { rerender } = render(
      <RemindUnanswered session={session()} roster={[gm, bea]} isGm />,
    );
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
    rerender(<RemindUnanswered session={session()} roster={[]} isGm />);
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
  });

  it("is not there for a session that is not confirmed", () => {
    render(
      <RemindUnanswered
        session={session({ status: "proposed", scheduling_mode: "tentative" })}
        roster={[gm, ana]}
        isGm
      />,
    );
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
  });

  it("is disabled, and says why, inside twelve hours of the last one", () => {
    const at = new Date(Date.now() - 2 * 3600 * 1000).toISOString();
    render(<RemindUnanswered session={session({ rsvp_nudged_at: at })} roster={[ana]} isGm />);
    const button = screen.getByRole("button", BUTTON);
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleDescription(/You can remind them again after/);
  });

  it("is enabled again after twelve hours", () => {
    const at = new Date(Date.now() - 13 * 3600 * 1000).toISOString();
    render(<RemindUnanswered session={session({ rsvp_nudged_at: at })} roster={[ana]} isGm />);
    const button = screen.getByRole("button", BUTTON);
    expect(button).toBeEnabled();
    expect(button).not.toHaveAttribute("aria-disabled");
  });

  it("sends, then says how many were reminded and when, and waits", async () => {
    const user = userEvent.setup();
    const at = new Date().toISOString();
    api.remindUnanswered.mockResolvedValue({ reminded: 5, via: "discord", at });
    const onSent = vi.fn();
    render(<RemindUnanswered session={session()} roster={[ana]} isGm onSent={onSent} />);

    await user.click(screen.getByRole("button", BUTTON));

    await waitFor(() => expect(screen.getByText(/^Reminded 5 people at /)).toBeInTheDocument());
    expect(api.remindUnanswered).toHaveBeenCalledWith("s1");
    expect(onSent).toHaveBeenCalled();
    expect(screen.getByRole("button", BUTTON)).toHaveAttribute("aria-disabled", "true");
  });

  it("says the server's sentence when it refuses", async () => {
    const user = userEvent.setup();
    // Thrown, not a rejected promise: the mock's own bookkeeping leaves a
    // rejection of its own unhandled, which vitest reports against the test.
    api.remindUnanswered.mockRejectedValueOnce({
      message: "People were reminded recently; again after Wed 8:02 AM.",
      status: 409,
    });
    render(<RemindUnanswered session={session()} roster={[ana]} isGm />);

    await user.click(screen.getByRole("button", BUTTON));

    expect(await screen.findByRole("alert")).toHaveTextContent("People were reminded recently");
  });

  it.each([
    [409, "The bot is an older version and can't post this yet. Ask whoever runs Wayside Table to update it."],
    [503, "The bot isn't answering. Try again in a minute."],
  ])("says the bot's state as the server does (%i)", async (status, message) => {
    const user = userEvent.setup();
    api.remindUnanswered.mockRejectedValueOnce({ message, status });
    render(<RemindUnanswered session={session()} roster={[ana]} isGm />);

    await user.click(screen.getByRole("button", BUTTON));

    expect(await screen.findByRole("alert")).toHaveTextContent(message);
  });

  it("says one person, not '1 people'", () => {
    expect(remindedLine(1, "2026-10-13T20:02:00Z")).toMatch(/^Reminded 1 person at /);
    expect(remindedLine(2, "2026-10-13T20:02:00Z")).toMatch(/^Reminded 2 people at /);
  });

  it("reads the limit as twelve hours after the last", () => {
    const now = Date.parse("2026-10-13T20:00:00Z");
    expect(nextAllowed(null, now)).toBeNull();
    expect(nextAllowed("2026-10-13T07:00:00Z", now)).toBeNull();
    expect(nextAllowed("2026-10-13T10:00:00Z", now)?.toISOString()).toBe(
      "2026-10-13T22:00:00.000Z",
    );
  });

  it("says so, and not a count, when nothing was posted because nobody is linked", async () => {
    const user = userEvent.setup();
    api.remindUnanswered.mockResolvedValue({
      reminded: 2,
      via: "app",
      at: new Date().toISOString(),
    });
    render(<RemindUnanswered session={session()} roster={[ana]} isGm />);
    await user.click(screen.getByRole("button", BUTTON));
    expect(await screen.findByText(NOBODY_LINKED)).toBeInTheDocument();
    expect(screen.queryByText(/Reminded/)).not.toBeInTheDocument();
  });

  it("takes the server's count over the roster's when the page has one", () => {
    const { rerender } = render(
      <RemindUnanswered session={session()} roster={[ana]} unanswered={0} isGm />,
    );
    expect(screen.queryByRole("button", BUTTON)).not.toBeInTheDocument();
    rerender(<RemindUnanswered session={session()} roster={[]} unanswered={2} isGm />);
    expect(screen.getByRole("button", BUTTON)).toBeEnabled();
  });
});
