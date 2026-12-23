/**
 * A number box left without typing sends nothing (#1749): the figure may have
 * changed under it, and sending the old one would undo someone else's change.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TempInput } from "./HotBits.jsx";
import { paperBody } from "./Paper.jsx";

const hotStub = () => ({ apply: vi.fn().mockResolvedValue({}), isLocked: () => false });

describe("temporary hit points", () => {
  const draw = (value, hot) => <TempInput path="hp" label="Hit points" value={value} hot={hot} />;

  it("are not put back by leaving a box that changed while it had focus", () => {
    const hot = hotStub();
    const { rerender } = render(draw(0, hot));
    const box = screen.getByRole("spinbutton");
    box.focus();
    rerender(draw(8, hot));
    fireEvent.blur(box);
    expect(hot.apply).not.toHaveBeenCalled();
  });

  it("are sent when something was typed", async () => {
    const hot = hotStub();
    render(draw(0, hot));
    await userEvent.type(screen.getByRole("spinbutton"), "5");
    await userEvent.tab();
    expect(hot.apply).toHaveBeenCalledTimes(1);
  });
});

describe("the paper sheet's current hit points", () => {
  const model = (hp) => ({
    spec: (p) => (p === "hp" ? { type: "resource", label: "Hit points", max: 30 } : null),
    absent: new Set(),
    withheld: new Set(),
    resources: { hp: { current: hp } },
    value: () => undefined,
  });
  const draw = (hp, hot) =>
    paperBody({ model: model(hp), hot, linked: false }, { title: "HP" }, [{ t: "field", path: "hp" }], "pool");

  it("are not put back by opening the box, being hit, and leaving it", async () => {
    const hot = hotStub();
    const { rerender } = render(draw(20, hot));
    await userEvent.click(screen.getByRole("button", { name: /Hit points, change/ }));
    rerender(draw(5, hot));
    fireEvent.blur(screen.getByLabelText("Hit points"));
    expect(hot.apply).not.toHaveBeenCalled();
  });

  it("are sent when a figure was typed", async () => {
    const hot = hotStub();
    render(draw(20, hot));
    await userEvent.click(screen.getByRole("button", { name: /Hit points, change/ }));
    const box = screen.getByLabelText("Hit points");
    await userEvent.clear(box);
    await userEvent.type(box, "12");
    fireEvent.blur(box);
    expect(hot.apply).toHaveBeenCalledTimes(1);
  });
});
