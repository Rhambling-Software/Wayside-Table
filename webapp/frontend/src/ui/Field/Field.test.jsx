import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Field, Select, Textarea } from "./index.jsx";

describe("Field", () => {
  it("labels the control with a real label", async () => {
    render(<Field label="Campaign name" />);
    const input = screen.getByLabelText("Campaign name");
    await userEvent.type(input, "Amberwake");
    expect(input).toHaveValue("Amberwake");
  });

  it("reads the hint out as the control's description", () => {
    render(<Field label="Session title" hint="Left empty, it is named after its number." />);
    expect(screen.getByLabelText("Session title")).toHaveAccessibleDescription(
      "Left empty, it is named after its number.",
    );
  });

  it("an error marks the control invalid and is part of its description", () => {
    render(<Field label="Channel id" error="That is a name, not an id." />);
    const input = screen.getByLabelText("Channel id");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("That is a name, not an id.");
    // The class is the contract: the kit draws the error line with it.
    expect(screen.getByText("That is a name, not an id.")).toHaveClass("form__err");
    expect(screen.getByRole("alert")).toHaveTextContent("That is a name, not an id.");
  });

  it("describes the control by the hint and the error together", () => {
    render(<Field label="Endpoint" hint="The GPU box." error="Nothing answered." />);
    expect(screen.getByLabelText("Endpoint")).toHaveAccessibleDescription("The GPU box. Nothing answered.");
  });

  it("says required in words and in the attribute", () => {
    render(<Field label="Why" required />);
    expect(screen.getByLabelText(/Why/)).toBeRequired();
    expect(screen.getByText("· required")).toBeInTheDocument();
  });

  it("passes the usual input props through", () => {
    render(<Field label="Email" type="email" placeholder="you@example.com" />);
    const input = screen.getByLabelText("Email");
    expect(input).toHaveAttribute("type", "email");
    expect(input).toHaveAttribute("placeholder", "you@example.com");
  });
});

describe("Select", () => {
  it("is a labelled select that can be chosen from", async () => {
    const onChange = vi.fn();
    render(
      <Select
        label="Scheduling"
        defaultValue="vote"
        onChange={onChange}
        options={[
          { value: "vote", label: "Let the table vote" },
          { value: "direct", label: "I will set the time" },
        ]}
      />,
    );
    const select = screen.getByRole("combobox", { name: "Scheduling" });
    await userEvent.selectOptions(select, "direct");
    expect(select).toHaveValue("direct");
    expect(onChange).toHaveBeenCalled();
  });

  it("takes option children when it is given no options", () => {
    render(
      <Select label="Kind">
        <option value="npc">A person</option>
      </Select>,
    );
    expect(screen.getByRole("option", { name: "A person" })).toBeInTheDocument();
  });
});

describe("Textarea", () => {
  it("is a labelled textarea carrying its hint", async () => {
    render(<Textarea label="What happened" hint="The players read this one." rows={3} />);
    const area = screen.getByRole("textbox", { name: "What happened" });
    expect(area.tagName).toBe("TEXTAREA");
    expect(area).toHaveAccessibleDescription("The players read this one.");
    await userEvent.type(area, "The bell rang.");
    expect(area).toHaveValue("The bell rang.");
  });
});
