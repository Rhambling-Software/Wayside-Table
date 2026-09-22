import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { InlineError } from "./index.jsx";

describe("InlineError", () => {
  it("is an alert carrying what failed", () => {
    render(<InlineError>Couldn&rsquo;t fetch title ideas.</InlineError>);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Couldn’t fetch title ideas.");
    // The class is the contract: the kit draws the error line with it.
    expect(alert).toHaveClass("form__err");
  });

  it("offers no retry unless it is given one", () => {
    render(<InlineError>Nothing answered.</InlineError>);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("retries when asked", async () => {
    const onRetry = vi.fn();
    render(<InlineError onRetry={onRetry}>Nothing answered.</InlineError>);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("lets the retry be named for what it does", () => {
    render(
      <InlineError onRetry={() => {}} retryLabel="Ask again">
        The summary came back empty.
      </InlineError>,
    );
    expect(screen.getByRole("button", { name: "Ask again" })).toBeInTheDocument();
  });
});
