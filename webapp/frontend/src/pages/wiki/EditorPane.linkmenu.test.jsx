/**
 * Where the `[[` menu opens (#1261). It stood under the text box's top edge
 * whatever line was being typed, so on any page with text it covered the first
 * lines and the link being written. It now opens under the caret's line, kept
 * inside the pane, and above the line when there is no room below.
 *
 * jsdom lays nothing out, so the caret's place is stubbed and the boxes are
 * given sizes: the pane and text box 600 × 400, the menu 288 × 90.
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import EditorPane from "./EditorPane.jsx";
import { caretPoint } from "../../wiki/caretPoint.js";

vi.mock("../../wiki/caretPoint.js", () => ({ caretPoint: vi.fn() }));

const ENTRIES = [{ id: "e-2", title: "Velara", entry_type: "settlement" }];

function Harness() {
  const [text, setText] = useState("");
  return (
    <MemoryRouter>
      <EditorPane
        campaignId="c-1"
        entryId="e-1"
        entries={ENTRIES}
        roster={[]}
        isGm
        phone={false}
        heading="Oakhaven"
        value={text}
        onChange={setText}
      />
    </MemoryRouter>
  );
}

const spies = [];
beforeAll(() => {
  const size = (prop, fn) => spies.push(vi.spyOn(HTMLElement.prototype, prop, "get").mockImplementation(fn));
  const isMenu = (el) => el.classList.contains("ed-ac");
  size("clientWidth", () => 600);
  size("clientHeight", () => 400);
  size("offsetWidth", function () {
    return isMenu(this) ? 288 : 600;
  });
  size("offsetHeight", function () {
    return isMenu(this) ? 90 : 400;
  });
});
afterAll(() => spies.forEach((s) => s.mockRestore()));

const typeLink = () => {
  const box = screen.getByRole("textbox", { name: "Page source (Markdown)" });
  const text = "Oakhaven is a fortress.\nA gateway to [[Vel";
  fireEvent.change(box, { target: { value: text, selectionEnd: text.length } });
  return screen.getByRole("listbox", { name: "Link to a page" });
};

describe("The [[ menu opens at the caret", () => {
  it("opens under the line being typed, kept inside the pane", () => {
    caretPoint.mockReturnValue({ top: 24, left: 500, height: 20 });
    render(<Harness />);
    const menu = typeLink();
    // One line under the caret's top, plus a 4px gap.
    expect(menu.style.top).toBe("48px");
    // 500 would run the 288px menu off a 600px pane: it stops 4px short.
    expect(menu.style.left).toBe("308px");
  });

  it("opens above the line when there is no room below", () => {
    caretPoint.mockReturnValue({ top: 360, left: 40, height: 20 });
    render(<Harness />);
    const menu = typeLink();
    expect(menu.style.top).toBe("266px");
    expect(menu.style.left).toBe("40px");
  });

  it("keeps the stylesheet's place when the caret can't be measured", () => {
    caretPoint.mockReturnValue(null);
    render(<Harness />);
    const menu = typeLink();
    expect(menu.style.top).toBe("");
    expect(menu.style.left).toBe("");
  });
});
