import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Track } from "./index.jsx";

describe("Track", () => {
  it("read-only is one image whose name carries the state", () => {
    render(<Track label="Dying" size={4} value={1} />);
    expect(screen.getByRole("img", { name: "Dying, 1 of 4" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("draws labels on the boxes that have them", () => {
    render(<Track label="Wounded" size={3} value={0} labels={["Bruised", "Bleeding"]} />);
    expect(screen.getByText("Bruised")).toBeInTheDocument();
  });

  it("interactive draws a button per box with its state", () => {
    render(<Track label="Dying" size={4} value={2} onChange={() => {}} />);
    expect(screen.getByRole("group", { name: "Dying, 2 of 4" })).toBeInTheDocument();
    const boxes = screen.getAllByRole("button");
    expect(boxes).toHaveLength(4);
    expect(boxes[1]).toHaveAttribute("aria-pressed", "true");
    expect(boxes[2]).toHaveAttribute("aria-pressed", "false");
    expect(boxes[2]).toHaveAccessibleName("Dying, box 3 of 4");
  });

  it("pressing an empty box fills up to it; the last filled box empties", async () => {
    const onChange = vi.fn();
    render(<Track label="Dying" size={4} value={2} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: "Dying, box 4 of 4" }));
    expect(onChange).toHaveBeenLastCalledWith(4);
    await userEvent.click(screen.getByRole("button", { name: "Dying, box 2 of 4" }));
    expect(onChange).toHaveBeenLastCalledWith(1);
  });

  it("boxes work from the keyboard", async () => {
    const onChange = vi.fn();
    render(<Track label="Dying" size={3} value={0} onChange={onChange} />);
    await userEvent.tab();
    await userEvent.keyboard("{Enter}");
    expect(onChange).toHaveBeenCalledWith(1);
  });
});
