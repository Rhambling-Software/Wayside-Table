import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import InlineError from "./InlineError.jsx";

describe("InlineError (#377)", () => {
  it("renders nothing without a message", () => {
    const { container } = render(<InlineError message={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("announces the message and offers no retry by default", () => {
    render(<InlineError message="Couldn't load the thing." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load the thing.");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("calls onRetry when the retry affordance is used", async () => {
    const onRetry = vi.fn();
    render(<InlineError message="Couldn't save." onRetry={onRetry} />);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("takes a custom retry label", () => {
    render(<InlineError message="Nope." onRetry={() => {}} retryLabel="Check again" />);
    expect(screen.getByRole("button", { name: "Check again" })).toBeInTheDocument();
  });
});
