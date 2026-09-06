import { act, render, screen } from "@testing-library/react";
import ElapsedTimer, {
  AUDIO_PIPELINE_HINT,
  formatElapsed,
} from "./ElapsedTimer.jsx";

describe("formatElapsed", () => {
  it("reads as seconds, then minutes, then hours", () => {
    expect(formatElapsed(0)).toBe("0s");
    expect(formatElapsed(45)).toBe("45s");
    expect(formatElapsed(59)).toBe("59s");
    expect(formatElapsed(60)).toBe("1m 00s");
    expect(formatElapsed(185)).toBe("3m 05s");
    expect(formatElapsed(3600)).toBe("1h 00m");
    expect(formatElapsed(4335)).toBe("1h 12m");
  });

  it("never counts backwards", () => {
    // A viewer's clock running ahead of the server would otherwise produce a
    // negative age for something that has only just started.
    expect(formatElapsed(-30)).toBe("0s");
  });
});

describe("ElapsedTimer", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-09-05T12:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("counts up once a second from `since`", async () => {
    render(<ElapsedTimer since="2026-09-05T11:58:30Z" />);

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 1m 30s");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 1m 35s");
  });

  it("counts from mount when nothing knows when the work started", async () => {
    render(<ElapsedTimer since={null} />);

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 0s");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 3s");
  });

  it("shows the typical duration beside the count", () => {
    render(<ElapsedTimer since="2026-09-05T11:59:00Z" hint={AUDIO_PIPELINE_HINT} />);

    // The elapsed number alone says "time is passing"; only the hint says
    // whether that is normal.
    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent(
      "Elapsed 1m 00s · usually 2–5 minutes for a 3-hour session, longer when other recordings are queued",
    );
  });

  it("falls back to mount when `since` is not a date", () => {
    render(<ElapsedTimer since="not a timestamp" />);

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 0s");
  });

  it("stops ticking when it unmounts", async () => {
    const { unmount } = render(<ElapsedTimer since={null} />);
    unmount();

    // No "state update on an unmounted component" and no leaked interval.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(vi.getTimerCount()).toBe(0);
  });
});
