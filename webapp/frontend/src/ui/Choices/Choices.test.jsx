import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Check, Choices } from "./index.jsx";

const OPTIONS = [
  { value: "blank", title: "Start from nothing", description: "A name, a game, and you are in." },
  { value: "oneshot", title: "A one-shot", description: "One session, pencilled in." },
];

describe("Choices", () => {
  it("is a named group of radios", () => {
    render(<Choices legend="How do you want to start?" name="start" options={OPTIONS} value="blank" />);
    expect(screen.getByRole("group", { name: "How do you want to start?" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Start from nothing/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /A one-shot/ })).not.toBeChecked();
  });

  it("names each option by its title and its reason", () => {
    render(<Choices name="start" options={OPTIONS} value="blank" />);
    expect(screen.getByRole("radio", { name: /A name, a game, and you are in\./ })).toBeInTheDocument();
  });

  it("reports the value that was chosen", async () => {
    const onChange = vi.fn();
    render(<Choices name="start" options={OPTIONS} value="blank" onChange={onChange} />);
    await userEvent.click(screen.getByRole("radio", { name: /A one-shot/ }));
    expect(onChange).toHaveBeenCalledWith("oneshot");
  });

  it("marks the chosen one with more than the tint", () => {
    render(<Choices name="start" options={OPTIONS} value="oneshot" />);
    const chosen = screen.getByRole("radio", { name: /A one-shot/ });
    expect(chosen).toBeChecked();
    expect(chosen.closest("label")).toHaveClass("choice--on");
  });
});

describe("Check", () => {
  it("is a real labelled checkbox, and says its consequence", () => {
    render(<Check label="I have kept a copy somewhere safe" hint="Not in the backup itself." />);
    const box = screen.getByRole("checkbox", { name: /I have kept a copy somewhere safe/ });
    expect(box).not.toBeChecked();
    expect(box).toHaveAccessibleDescription("Not in the backup itself.");
  });

  it("reports whether it is now ticked, not its own value", async () => {
    const onChange = vi.fn();
    render(<Check label="I have kept a copy somewhere safe" onChange={onChange} />);
    await userEvent.click(screen.getByRole("checkbox"));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("marks a ticked box with more than the tint", () => {
    render(<Check label="I have kept a copy somewhere safe" checked />);
    const box = screen.getByRole("checkbox");
    expect(box).toBeChecked();
    expect(box.closest("label")).toHaveClass("choice--on");
  });
});
