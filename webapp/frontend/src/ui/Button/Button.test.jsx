import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button } from "./index.jsx";

describe("Button", () => {
  it("is a button of type button unless told otherwise", () => {
    render(<Button>Save</Button>);
    expect(screen.getByRole("button", { name: "Save" })).toHaveAttribute("type", "button");
  });

  it("wears the weight it is given", () => {
    render(<Button variant="danger">Delete</Button>);
    expect(screen.getByRole("button")).toHaveClass("btn", "btn--danger");
  });

  it("fires onClick when enabled", async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Go</Button>);
    await userEvent.click(screen.getByRole("button"));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("busy: says so, keeps its label, and will not fire", async () => {
    const onClick = vi.fn();
    render(
      <Button busy onClick={onClick}>
        Saving…
      </Button>,
    );
    const b = screen.getByRole("button", { name: "Saving…" });
    expect(b).toHaveAttribute("aria-busy", "true");
    await userEvent.click(b);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("why: stays focusable, is described by the reason, and will not fire", async () => {
    const onClick = vi.fn();
    render(
      <Button why="Assign the last roll first." onClick={onClick}>
        Next
      </Button>,
    );
    const b = screen.getByRole("button", { name: "Next" });
    expect(b).toHaveAttribute("aria-disabled", "true");
    expect(b).not.toBeDisabled();
    expect(b).toHaveAccessibleDescription("Assign the last roll first.");
    expect(screen.getByText("Assign the last roll first.")).toBeVisible();
    await userEvent.click(b);
    expect(onClick).not.toHaveBeenCalled();
  });

  it("plain disabled stays a real disabled button", () => {
    render(<Button disabled>Nope</Button>);
    expect(screen.getByRole("button")).toBeDisabled();
  });

  it("renders a link when given href", () => {
    render(<Button href="/help">Help</Button>);
    expect(screen.getByRole("link", { name: "Help" })).toHaveAttribute("href", "/help");
  });
});
