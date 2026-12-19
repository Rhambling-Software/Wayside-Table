/**
 * Is it ready? — the line drawn (#730). What it says is `read.test.js`'s;
 * here, that each state is a word and a sentence beside its icon, and that
 * still working is lane 0's Busy with how long so far.
 */

import { render, screen } from "@testing-library/react";
import { onTestFinished } from "vitest";
import TranscriptState from "./TranscriptState.jsx";

it("draws a title and its sentence, in the state's look", () => {
  const { container } = render(
    <TranscriptState
      state={{ key: "gone", look: "gone", icon: "lock", title: "Recording deleted", body: "The transcript and summary stay." }}
    />,
  );
  expect(screen.getByText("Recording deleted")).toBeInTheDocument();
  expect(screen.getByText("The transcript and summary stay.")).toBeInTheDocument();
  expect(container.firstChild).toHaveClass("tstate", "tstate--gone");
  expect(container.querySelector('[data-icon="lock"]')).toHaveAttribute("aria-hidden", "true");
});

it("says still working as a busy line with how long it usually takes", () => {
  // Only `Date` is faked, never the timers (#803): the clock reads one instant.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(Date.parse("2026-09-10T17:00:00Z"));
  onTestFinished(() => vi.useRealTimers());
  render(
    <TranscriptState
      state={{
        key: "working",
        look: "processing",
        icon: null,
        title: "Still working",
        busy: {
          text: "Transcribing and summarizing",
          since: Date.now() - 6 * 60_000 - 20_000,
          usually: "usually two to five minutes",
        },
        body: "You can leave this page.",
      }}
    />,
  );
  const busy = screen.getByRole("status");
  expect(busy).toHaveTextContent("Transcribing and summarizing");
  expect(busy).toHaveTextContent("6:20");
  expect(busy).toHaveTextContent("usually two to five minutes");
  expect(screen.getByText("You can leave this page.")).toBeInTheDocument();
});

it("draws nothing when there is nothing to say", () => {
  const { container } = render(<TranscriptState state={null} />);
  expect(container).toBeEmptyDOMElement();
});

it("keeps one status region mounted across states, so ready and failed are announced", () => {
  const working = {
    key: "working",
    look: "processing",
    icon: null,
    title: "Still working",
    busy: { text: "Transcribing", usually: "usually two minutes" },
  };
  const ready = { key: "ready", look: "ready", icon: "yes", title: "Ready", body: "Read it below." };
  const { rerender } = render(<TranscriptState state={working} />);
  const region = screen.getByRole("status");
  expect(region).toHaveTextContent("Still working");
  // One live region, not two nested.
  expect(screen.getAllByRole("status")).toHaveLength(1);
  rerender(<TranscriptState state={ready} />);
  expect(screen.getByRole("status")).toBe(region);
  expect(region).toHaveTextContent("Ready");
  expect(region).not.toHaveTextContent("Still working");
});
