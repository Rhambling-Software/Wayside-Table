import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AudiencePicker, audienceLabel } from "./index.jsx";

describe("AudiencePicker", () => {
  it("offers the five audiences, in the prototype's words", () => {
    render(<AudiencePicker value="table" />);
    expect(screen.getByRole("radiogroup", { name: "Who can see this" })).toBeInTheDocument();
    for (const name of [
      "Everyone at the table",
      "The party",
      "Just you and the GM",
      "Chosen people",
      "GMs only",
    ]) {
      expect(screen.getByRole("radio", { name })).toBeInTheDocument();
    }
  });

  it("has exactly one chosen", () => {
    render(<AudiencePicker value="party" />);
    expect(screen.getByRole("radio", { checked: true })).toHaveAccessibleName("The party");
    expect(screen.getAllByRole("radio", { checked: false })).toHaveLength(4);
  });

  it("reports the audience that was chosen", async () => {
    const onChange = vi.fn();
    render(<AudiencePicker value="table" onChange={onChange} />);
    await userEvent.click(screen.getByRole("radio", { name: "GMs only" }));
    expect(onChange).toHaveBeenCalledWith("gm");
  });

  it("names whose the narrow one is when it is not the viewer's", () => {
    render(<AudiencePicker value="mine" viewerName="Priya" />);
    expect(screen.getByRole("radio", { name: "Just Priya and the GM" })).toBeInTheDocument();
    expect(audienceLabel("mine")).toBe("Just you and the GM");
  });

  it("offers only the audiences that apply", () => {
    render(<AudiencePicker value="mine" options={["table", "party", "mine", "chosen"]} />);
    expect(screen.getAllByRole("radio")).toHaveLength(4);
    expect(screen.queryByRole("radio", { name: "GMs only" })).not.toBeInTheDocument();
  });

  it("draws anything narrower than the table in the GM tint", () => {
    render(<AudiencePicker value="table" />);
    // The class is the contract: it is what carries the tint.
    expect(screen.getByRole("radio", { name: "Everyone at the table" })).not.toHaveClass("chip--gm");
    expect(screen.getByRole("radio", { name: "The party" })).not.toHaveClass("chip--gm");
    for (const name of ["Just you and the GM", "Chosen people", "GMs only"]) {
      expect(screen.getByRole("radio", { name })).toHaveClass("chip--gm");
    }
  });

  it("can still be reached with nothing chosen (#1761)", async () => {
    render(<AudiencePicker value={null} />);
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: "Everyone at the table" })).toHaveFocus();
  });

  it("is one tab stop, and the arrows move the choice", async () => {
    const onChange = vi.fn();
    render(<AudiencePicker value="table" onChange={onChange} />);
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: "Everyone at the table" })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith("party");
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(onChange).toHaveBeenLastCalledWith("gm");
  });
});
