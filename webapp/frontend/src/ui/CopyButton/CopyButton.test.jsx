import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CopyButton } from "./index.jsx";

const writeText = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  writeText.mockReset().mockResolvedValue();
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
});
afterEach(() => vi.useRealTimers());

async function press() {
  const button = screen.getByRole("button", { name: "Copy link" });
  button.focus();
  await act(async () => fireEvent.click(button));
  return button;
}

describe("CopyButton (#1686)", () => {
  it("copies, keeps the button and its focus, and says so in a region that was already there", async () => {
    render(<CopyButton text="https://x.test/join/1">Copy link</CopyButton>);
    const region = screen.getByRole("status");
    expect(region).toBeEmptyDOMElement();

    const button = await press();

    expect(writeText).toHaveBeenCalledWith("https://x.test/join/1");
    expect(screen.getByRole("status")).toBe(region);
    expect(region).toHaveTextContent("Copied");
    expect(button).toBeInTheDocument();
    expect(button).toHaveFocus();
    act(() => vi.advanceTimersByTime(2000));
    expect(region).toBeEmptyDOMElement();
  });

  it("says what to do when the browser refuses, if the page has something to say", async () => {
    writeText.mockRejectedValue(new Error("denied"));
    render(
      <CopyButton text="x" refused="Select the link above and copy it yourself.">
        Copy link
      </CopyButton>,
    );
    await press();
    expect(screen.getByRole("status")).toHaveTextContent("Select the link above and copy it yourself.");
  });

  it("stays quiet about a refusal otherwise", async () => {
    writeText.mockRejectedValue(new Error("denied"));
    render(<CopyButton text="x">Copy link</CopyButton>);
    await press();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("works as a text link", async () => {
    render(
      <CopyButton text="x" linkish>
        Copy link
      </CopyButton>,
    );
    expect(await press()).toHaveClass("linkish");
    expect(screen.getByRole("status")).toHaveTextContent("Copied");
  });
});
