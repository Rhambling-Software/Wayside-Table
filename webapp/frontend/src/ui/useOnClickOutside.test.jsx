import { useRef, useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useOnClickOutside } from "./useOnClickOutside.js";

function Harness({ onOutside, active = true }) {
  const ref = useRef(null);
  useOnClickOutside(ref, onOutside, active);
  return (
    <div>
      <div ref={ref}>
        <button type="button">inside</button>
      </div>
      <button type="button">outside</button>
    </div>
  );
}

describe("useOnClickOutside", () => {
  it("does not fire for a press inside", async () => {
    const onOutside = vi.fn();
    render(<Harness onOutside={onOutside} />);
    await userEvent.click(screen.getByRole("button", { name: "inside" }));
    expect(onOutside).not.toHaveBeenCalled();
  });

  it("fires for a press outside", async () => {
    const onOutside = vi.fn();
    render(<Harness onOutside={onOutside} />);
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(onOutside).toHaveBeenCalledTimes(1);
  });

  it("fires even when something in between stops propagation", async () => {
    const onOutside = vi.fn();
    render(<Harness onOutside={onOutside} />);
    const outside = screen.getByRole("button", { name: "outside" });
    outside.addEventListener("mousedown", (e) => e.stopPropagation());
    await userEvent.click(outside);
    expect(onOutside).toHaveBeenCalledTimes(1);
  });

  it("with on: click, waits for the click rather than the press (#918)", async () => {
    const onOutside = vi.fn();
    function Clicky() {
      const ref = useRef(null);
      useOnClickOutside(ref, onOutside, true, { on: "click" });
      return (
        <div>
          <div ref={ref}>
            <button type="button">inside</button>
          </div>
          <button type="button">outside</button>
        </div>
      );
    }
    render(<Clicky />);
    const outside = screen.getByRole("button", { name: "outside" });
    fireEvent.mouseDown(outside);
    expect(onOutside).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "inside" }));
    expect(onOutside).not.toHaveBeenCalled();
    await userEvent.click(outside);
    expect(onOutside).toHaveBeenCalledTimes(1);
  });

  it("subscribes nothing while it is inactive", async () => {
    const onOutside = vi.fn();
    render(<Harness onOutside={onOutside} active={false} />);
    await userEvent.click(screen.getByRole("button", { name: "outside" }));
    expect(onOutside).not.toHaveBeenCalled();
  });

  it("stops listening when it is unmounted", async () => {
    const onOutside = vi.fn();
    function Host() {
      const [on, setOn] = useState(true);
      return (
        <div>
          <button type="button" onClick={() => setOn(false)}>
            unmount
          </button>
          {on && <Harness onOutside={onOutside} />}
        </div>
      );
    }
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: "unmount" }));
    onOutside.mockClear();
    await userEvent.click(screen.getByRole("button", { name: "unmount" }));
    expect(onOutside).not.toHaveBeenCalled();
  });
});
