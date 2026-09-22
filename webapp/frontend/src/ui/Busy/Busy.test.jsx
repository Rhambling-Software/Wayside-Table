import { render, screen, act } from "@testing-library/react";
import { Busy } from "./index.jsx";

describe("Busy", () => {
  it("is a polite status line with a spinner", () => {
    const { container } = render(<Busy>Loading…</Busy>);
    const p = screen.getByRole("status");
    expect(p).toHaveAttribute("aria-live", "polite");
    expect(p).toHaveTextContent("Loading…");
    expect(container.querySelector(".spin")).toHaveAttribute("aria-hidden", "true");
  });

  it("shows the elapsed time, hidden from the reader, and ticks", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-09-22T10:00:00Z"));
    const start = Date.now();
    render(
      <Busy since={start} usually="usually under a minute">
        Drafting
      </Busy>,
    );
    expect(screen.getByText("0:00")).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(24000);
    });
    expect(screen.getByText("0:24")).toBeInTheDocument();
    expect(screen.getByText("0:24").closest("[aria-hidden]")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText(/usually under a minute/)).toBeInTheDocument();
    vi.useRealTimers();
  });
});
