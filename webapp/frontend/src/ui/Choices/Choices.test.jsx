import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Choices } from "./index.jsx";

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
