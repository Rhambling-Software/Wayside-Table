/**
 * The reference page is also the regression net: every component's every
 * state renders, in both themes, without throwing. A state that throws is
 * caught by its SectionBoundary and shows as an alert, which this test
 * treats as a failure.
 */

import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import DesignReference, { SPECS } from "./DesignReference.jsx";

// Asked for within its own group: a search by role over the whole page works
// out the name of every button on it, and takes seconds each time.
const themes = () => document.querySelector('.design__head [aria-label="Theme"]');

describe("/design", () => {
  it("collects every component's states", () => {
    expect(SPECS.length).toBeGreaterThanOrEqual(7);
    for (const s of SPECS) {
      expect(s.title).toBeTruthy();
      expect(s.states.length).toBeGreaterThan(0);
      for (const st of s.states) expect(typeof st.render).toBe("function");
    }
  });

  // This renders the whole page: fifty components, some 230 states. That is
  // seconds on a quiet machine and has passed the suite's 15s on a busy CI
  // runner more than once (#1024's first run; local runs under load), with
  // nothing wrong. It gets the room the test below already has, and checks
  // everything that needs the page as it opens in one render (#1601).
  it("renders every state without a section failing, and switches the mode on the root", () => {
    render(<DesignReference />);
    expect(screen.getByRole("heading", { level: 1, name: /Every component, every state/ })).toBeInTheDocument();
    const failed = screen.queryAllByText(/could not be shown/);
    expect(failed).toHaveLength(0);

    fireEvent.click(within(themes()).getByRole("button", { name: "Dark" }));
    expect(document.documentElement.getAttribute("data-mode")).toBe("dark");
  }, 60000);
});

/**
 * "Selecting anything causes some of the modals to go blank" (#1020).
 *
 * The panels the page draws open (the bell's, the menus', the account menu's,
 * search's) close on a press anywhere outside them and on Escape — which on
 * this page is everything else — and nothing brought them back. A specimen
 * must survive whatever is pressed on the page, and each Modal's own buttons.
 */
describe("/design: a specimen cannot be dismissed into a blank cell", () => {
  // What a cell shows that a dismissal would take away: a panel or a dialog.
  const PANELS = '[role="menu"], [role="dialog"], .menu, .notes, .appsearch-anchor > .menu';
  const boxes = () => [...document.querySelectorAll(".design__box")];
  const snapshot = () =>
    boxes().map((b) => ({ panels: b.querySelectorAll(PANELS).length, text: b.textContent.length, html: b.innerHTML.length, name: b.closest(".design__sec")?.querySelector("h2")?.textContent + ": " + b.parentElement.querySelector(".design__cap")?.textContent }));

  const same = (before, after) => {
    expect(after).toHaveLength(before.length);
    before.forEach((was, i) => {
      expect(after[i].html > 0, `${was.name} (cell ${i}) still has content`).toBe(was.html > 0);
      expect(after[i].panels, `${was.name} (cell ${i}) still has its panel`).toBeGreaterThanOrEqual(was.panels);
    });
  };

  it("keeps every cell's panel through a press elsewhere, Escape, and the mode switches", async () => {
    // Nothing here turns pointer events off, and looking for it takes longer
    // than the presses.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    render(<DesignReference />);
    const before = snapshot();
    expect(before.some((b) => b.panels > 0)).toBe(true);

    // A press that is outside every panel: the page's own heading.
    await user.click(document.querySelector(".design__head h1"));
    same(before, snapshot());

    await user.keyboard("{Escape}");
    same(before, snapshot());

    for (const name of ["Dark", "Light", "Table mode", "Table mode"]) {
      await user.click(within(themes()).getByRole("button", { name }));
      same(before, snapshot());
    }

    // And a press inside one cell is outside every other.
    const first = boxes().find((b) => b.querySelector(PANELS));
    await user.click(first);
    same(before, snapshot());
  }, 60000);

  it("keeps a Modal specimen's cell full after each control inside it is used", async () => {
    const user = userEvent.setup();
    const { SPECS: specs } = await import("./DesignReference.jsx");
    const modal = specs.find((s) => s.title === "Modal");
    expect(modal.states.length).toBeGreaterThan(0);

    for (const state of modal.states) {
      const { container, unmount } = render(<>{state.render()}</>);
      // The opener is the only thing in the cell before it is opened.
      await user.click(screen.getByRole("button", { name: /…$|^Open/ }));
      const dialog = container.querySelector("dialog");
      expect(dialog, `${state.name} opens`).toHaveAttribute("open");

      // Every control inside it, one at a time, re-opening between.
      const count = dialog.querySelectorAll("button").length;
      expect(count, `${state.name} has controls`).toBeGreaterThan(0);
      for (let i = 0; i < count; i += 1) {
        const d = container.querySelector("dialog");
        if (!d.hasAttribute("open")) await user.click(screen.getByRole("button", { name: /…$|^Open/ }));
        const target = container.querySelector("dialog").querySelectorAll("button")[i];
        await user.click(target);
        expect(container.textContent.length, `${state.name}, control ${i}`).toBeGreaterThan(0);
        expect(screen.getAllByRole("button", { hidden: true }).length).toBeGreaterThan(0);
      }
      // Escape, which a <dialog> turns into a `cancel` event.
      if (!container.querySelector("dialog").hasAttribute("open")) {
        await user.click(screen.getByRole("button", { name: /…$|^Open/ }));
      }
      fireEvent(container.querySelector("dialog"), new Event("cancel", { cancelable: true }));
      expect(container.textContent.length, `${state.name}, after Escape`).toBeGreaterThan(0);
      expect(container.querySelector("dialog")).not.toBeNull();
      unmount();
    }
  });
});
