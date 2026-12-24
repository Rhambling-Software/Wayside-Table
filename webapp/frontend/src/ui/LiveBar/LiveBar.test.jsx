import { render, screen } from "@testing-library/react";
import { LiveBar } from "./index.jsx";

const ACTION = { label: "Back to the table", href: "/c/1/table" };

describe("LiveBar", () => {
  it("recording: says so, shows the clock, and pulses", () => {
    const { container } = render(
      <LiveBar
        state="recording"
        session="Session 14"
        since="1:42:17"
        meta="In progress since 8:04 PM CDT"
        action={ACTION}
      />,
    );
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent("Session 14 · recording 1:42:17");
    expect(container.querySelector(".clock")).toHaveTextContent("1:42:17");
    // A clock read out every second would drown the sentence it sits in (#1761).
    expect(container.querySelector(".clock").closest("[aria-live]")).toHaveAttribute("aria-live", "off");
    expect(container.querySelector(".dot--live")).toBeInTheDocument();
    expect(bar).not.toHaveClass("livebar--quiet", "livebar--stale");
  });

  it("playing: a different sentence, not a different tint", () => {
    const { container } = render(
      <LiveBar state="playing" session="Session 14" since="1:42:17" meta="In progress since 8:04 PM" action={ACTION} />,
    );
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent("Session 14 · not being recorded");
    expect(bar).toHaveClass("livebar--quiet");
    // No clock: nothing is running, so there is nothing to run.
    expect(container.querySelector(".clock")).toBeNull();
    expect(container.querySelector(".dot--live")).toBeNull();
  });

  it.each([
    ["mic-failing", "the recording isn’t being saved", "livebar--stale"],
    ["mic-muted", "the microphone is muted", "livebar--stale"],
    ["mic-sending", "sending the end of the recording", "livebar--quiet"],
    ["mic-unsent", "the end of the recording isn’t sent", "livebar--stale"],
    ["mic-stopped", "the recording on this device stopped", "livebar--stale"],
  ])("%s: says so in words, with an icon and no clock", (state, words, tint) => {
    const { container } = render(<LiveBar state={state} session="Session 14" since="1:42:17" action={ACTION} />);
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent(`Session 14 · ${words}`);
    expect(bar).toHaveClass(tint);
    expect(bar.querySelector("svg use, svg path")).toBeInTheDocument();
    expect(container.querySelector(".clock")).toBeNull();
  });

  it("stale: says the reading may be old rather than claiming it is fine", () => {
    render(
      <LiveBar
        state="stale"
        session="Session 14"
        meta="Last heard from the bot 4 minutes ago, at 1:42:17"
        action={ACTION}
      />,
    );
    const bar = screen.getByRole("status");
    expect(bar).toHaveTextContent("Session 14 · recording may have stopped");
    expect(bar).toHaveTextContent("Last heard from the bot 4 minutes ago");
    expect(bar).toHaveClass("livebar--stale");
  });

  it("keeps the state in the bold line, where a phone cannot drop it", () => {
    const { container } = render(
      <LiveBar state="recording" session="Session 14" since="1:42:17" meta="In progress since 8:04 PM CDT" />,
    );
    // The meta line is the part the phone hides; it must not be carrying the state.
    expect(container.querySelector(".livebar__body b")).toHaveTextContent("recording");
    expect(container.querySelector(".livebar__meta")).not.toHaveTextContent("recording");
  });

  it("gives the bar one button, at the end", () => {
    render(<LiveBar state="recording" session="Session 14" action={ACTION} />);
    const back = screen.getByRole("link", { name: "Back to the table" });
    expect(back).toHaveAttribute("href", "/c/1/table");
    expect(back).toHaveClass("btn--primary");
    expect(screen.getByRole("status").lastElementChild).toBe(back);
  });

  it("draws no button when there is nowhere to go", () => {
    render(<LiveBar state="playing" session="Session 14" />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});
