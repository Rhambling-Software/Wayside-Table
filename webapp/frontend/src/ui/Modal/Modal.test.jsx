import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Modal } from "./index.jsx";

describe("Modal", () => {
  it("is a dialog labelled by its title, shown when open", () => {
    render(
      <Modal open title="Show it?" onClose={() => {}}>
        <p>Body</p>
      </Modal>,
    );
    const d = screen.getByRole("dialog", { name: "Show it?" });
    expect(d).toHaveAttribute("open");
  });

  it("draws the way to say yes whenever there is something to do, with no tier named (#1725)", async () => {
    const onConfirm = vi.fn();
    render(
      <Modal open title="Merge them?" onClose={() => {}} confirmLabel="Merge them" onConfirm={onConfirm}>
        <p>Body</p>
      </Modal>,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Merge them" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("confirm tier: states the consequence and offers Cancel and the action", async () => {
    const onConfirm = vi.fn();
    const onClose = vi.fn();
    render(
      <Modal
        open
        tier="confirm"
        title="Remove a slot"
        consequence="One campaign becomes read-only."
        confirmLabel="Remove the slot"
        onConfirm={onConfirm}
        onClose={onClose}
      />,
    );
    expect(screen.getByText("One campaign becomes read-only.")).toHaveClass("modal__danger");
    await userEvent.click(screen.getByRole("button", { name: "Remove the slot" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("typed tier: the action waits, saying why, until the name is typed", async () => {
    const onConfirm = vi.fn();
    render(
      <Modal open tier="typed" typedName="Dana" title="Delete your account" confirmLabel="Delete" onConfirm={onConfirm} onClose={() => {}} />,
    );
    const btn = screen.getByRole("button", { name: "Delete" });
    expect(btn).toHaveAttribute("aria-disabled", "true");
    expect(btn).toHaveAccessibleDescription("Type “Dana” to continue.");
    await userEvent.click(btn);
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.type(screen.getByRole("textbox"), "Dana");
    expect(screen.getByRole("button", { name: "Delete" })).not.toHaveAttribute("aria-disabled");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("says why the action can’t be pressed, ahead of the typed name (#1680)", async () => {
    const onConfirm = vi.fn();
    render(
      <Modal open tier="confirm" title="Hand it on" confirmLabel="Hand it on" confirmWhy="There’s nobody to hand it to." onConfirm={onConfirm} onClose={() => {}} />,
    );
    const btn = screen.getByRole("button", { name: "Hand it on" });
    expect(btn).toHaveAttribute("aria-disabled", "true");
    expect(btn).toHaveAccessibleDescription("There’s nobody to hand it to.");
    await userEvent.click(btn);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("closes on Escape through onClose", async () => {
    const onClose = vi.fn();
    render(<Modal open title="Ask" onClose={onClose} />);
    screen.getByRole("dialog").dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("keeps Tab inside: past the last control is the first, and back", async () => {
    render(
      <>
        <button type="button">Behind</button>
        <Modal open title="Ask" onClose={() => {}} actions={<button type="button">Last</button>}>
          <input aria-label="First" />
        </Modal>
      </>,
    );
    const first = screen.getByRole("textbox", { name: "First" });
    const last = screen.getByRole("button", { name: "Last" });
    last.focus();
    await userEvent.tab();
    expect(document.activeElement).toBe(first);
    await userEvent.tab({ shift: true });
    expect(document.activeElement).toBe(last);
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
  });
  it("first focus skips disabled controls", () => {
    render(
      <Modal open title="Ask" onClose={() => {}}>
        <input aria-label="Off" disabled />
        <button type="button" disabled>
          Off too
        </button>
        <input aria-label="On" />
      </Modal>,
    );
    expect(screen.getByRole("textbox", { name: "On" })).toHaveFocus();
  });

  it("when what opened it is gone, focus goes to the page's heading, not the body", () => {
    function Page({ open, opener }) {
      return (
        <main>
          <h1>The page</h1>
          {opener && (
            <button type="button" id="opener">
              Delete
            </button>
          )}
          <Modal open={open} title="Ask" onClose={() => {}}>
            <input aria-label="Name" />
          </Modal>
        </main>
      );
    }
    const { rerender } = render(<Page open={false} opener />);
    document.getElementById("opener").focus();
    rerender(<Page open opener />);
    // The opener went with the thing it acted on, and the dialog closes.
    rerender(<Page open opener={false} />);
    rerender(<Page open={false} opener={false} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
  });
});

// jsdom lays nothing out, so this reads the rule. The layout is checked in a
// browser by the table journey (e2e/j4-run-the-table.spec.js), which makes the
// dialog taller than its content and looks at the rows.
describe("Modal — the rows keep their own height (#1110)", () => {
  const css = readFileSync(resolve(__dirname, "Modal.css"), "utf8").replace(/\r/g, "");
  const rule = (selector) => {
    const open = css.indexOf(`\n${selector} {`);
    return open < 0 ? "" : css.slice(open, css.indexOf("\n}", open));
  };
  it("packs the rows at the top rather than sharing spare height between them", () => {
    expect(rule(".modal[open]")).toMatch(/display:\s*grid/);
    expect(rule(".modal[open]")).toMatch(/align-content:\s*start/);
  });
});
