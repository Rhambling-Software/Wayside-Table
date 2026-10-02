import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Menu, MenuGroup, MenuItem } from "./index.jsx";
import { Button } from "../Button/index.jsx";

const WHY = "Only Dana, who owns this campaign, can hand it on.";

function Demo({ onSelect = () => {}, startOpen = false }) {
  const [open, setOpen] = useState(startOpen);
  return (
    <div>
      <button type="button">elsewhere</button>
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => setOpen(false)}
        label="Campaign actions"
        trigger={({ ref, props }) => (
          <Button ref={ref} {...props}>
            More
          </Button>
        )}
      >
        <MenuGroup>
          <MenuItem icon="edit" onSelect={onSelect}>
            Rename…
          </MenuItem>
          <MenuItem icon="members" onSelect={() => {}}>
            Members
          </MenuItem>
        </MenuGroup>
        <MenuGroup last>
          <MenuItem icon="owner" why={WHY}>
            Hand the campaign on
          </MenuItem>
        </MenuGroup>
      </Menu>
    </div>
  );
}

const trigger = () => screen.getByRole("button", { name: "More" });
const open = async () => {
  await userEvent.click(trigger());
  return screen.getByRole("menu", { name: "Campaign actions" });
};

describe("Menu", () => {
  it("is a menu button: closed, then a menu of menuitems", async () => {
    render(<Demo />);
    expect(trigger()).toHaveAttribute("aria-haspopup", "menu");
    expect(trigger()).toHaveAttribute("aria-expanded", "false");
    expect(trigger()).not.toHaveAttribute("aria-controls");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    const panel = await open();
    expect(trigger()).toHaveAttribute("aria-expanded", "true");
    expect(trigger()).toHaveAttribute("aria-controls", panel.id);
    expect(screen.getAllByRole("menuitem")).toHaveLength(3);
  });

  it("opens with Down on the trigger, and puts focus on the first item", async () => {
    render(<Demo />);
    trigger().focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Rename…" })).toHaveFocus();
  });

  it("does not take focus from a page that renders it already open", () => {
    render(<Demo startOpen />);
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(document.body).toHaveFocus();
  });

  it("Escape closes it and gives focus back to the trigger", async () => {
    render(<Demo />);
    await open();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();
  });

  it("Down, Up, Home and End move between the items", async () => {
    render(<Demo />);
    await open();
    const items = screen.getAllByRole("menuitem");
    expect(items[0]).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(items[1]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(items[0]).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(items[2]).toHaveFocus();
    await userEvent.keyboard("{Home}");
    expect(items[0]).toHaveFocus();
    await userEvent.keyboard("{End}");
    expect(items[2]).toHaveFocus();
  });

  it("Tab closes it and lets focus carry on out", async () => {
    render(<Demo />);
    await open();
    await userEvent.tab();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("a press outside closes it", async () => {
    render(<Demo />);
    await open();
    await userEvent.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("the trigger closes it again", async () => {
    render(<Demo />);
    await open();
    await userEvent.click(trigger());
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("choosing an item fires it, closes the menu and returns focus", async () => {
    const onSelect = vi.fn();
    render(<Demo onSelect={onSelect} />);
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Rename…" }));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();
  });

  it("an item that cannot be chosen says why, and does not fire", async () => {
    const onSelect = vi.fn();
    render(<Demo onSelect={onSelect} />);
    await open();
    const item = screen.getByRole("menuitem", { name: "Hand the campaign on" });
    expect(item).toHaveAttribute("aria-disabled", "true");
    expect(item).toHaveAccessibleDescription(WHY);
    await userEvent.click(item);
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getByRole("menu")).toBeInTheDocument();
  });

  it("says what it has when it has nothing, and still holds focus", async () => {
    function Empty() {
      const [on, setOn] = useState(false);
      return (
        <Menu
          open={on}
          onOpen={() => setOn(true)}
          onClose={() => setOn(false)}
          label="Notifications"
          empty="Nothing waiting."
          wide
          trigger={({ ref, props }) => (
            <Button ref={ref} {...props}>
              Notifications
            </Button>
          )}
        />
      );
    }
    render(<Empty />);
    await userEvent.click(screen.getByRole("button", { name: "Notifications" }));
    const panel = screen.getByRole("menu", { name: "Notifications" });
    // `wide` is on the panel's box, one level out from role="menu" now that
    // a `head` sits beside it rather than inside it (#745).
    expect(panel.closest(".menu")).toHaveClass("menu--wide");
    expect(screen.getByText("Nothing waiting.")).toHaveClass("menu__empty");
    expect(screen.queryAllByRole("menuitem")).toHaveLength(0);
    expect(panel).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});

// jsdom does not load the stylesheet, so the panel's containment is read from
// its rules (#1023): the panel is not itself a scroll container, and what is
// hidden inside the list is contained by the list.
describe("Menu — the panel does not scroll inside itself (#1023)", () => {
  const css = readFileSync(resolve(__dirname, "Menu.css"), "utf8").replace(/\r/g, "");
  const rule = (selector) => {
    const open = css.indexOf(`\n${selector} {`);
    return open < 0 ? "" : css.slice(open, css.indexOf("\n}", open));
  };
  it("clips rather than hides, so nothing can scroll the panel", () => {
    expect(rule(".menu")).toMatch(/overflow:\s*clip/);
    expect(rule(".menu")).not.toMatch(/overflow:\s*hidden/);
  });
  it("makes the list the containing block for visually hidden text", () => {
    expect(rule(".menu__scroll")).toMatch(/position:\s*relative/);
    expect(rule(".menu__scroll")).toMatch(/overflow-y:\s*auto/);
    expect(rule(".menu__panel")).toMatch(/position:\s*relative/);
  });
});

// jsdom lays nothing out, so the panel's box is given: what is under test is
// what the menu does about it (#1029).
describe("Menu — the panel stays on the screen (#1029)", () => {
  const css = readFileSync(resolve(__dirname, "Menu.css"), "utf8").replace(/\r/g, "");
  const box = (left, right) => ({ left, right, width: right - left, top: 0, bottom: 0, height: 0, x: left, y: 0 });
  // The window is 390 wide; `boxes` says where each kind of element is.
  const lay = (boxes) => {
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(390);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function rect() {
      const hit = Object.keys(boxes).find((cls) => this.classList.contains(cls));
      return hit ? box(...boxes[hit]) : box(0, 0);
    });
  };
  const nudge = (panel) => panel.closest(".menu").style.getPropertyValue("--menu-nudge");
  afterEach(() => vi.restoreAllMocks());

  it("moves a panel that hangs off the left back inside the gutter", async () => {
    lay({ anchor: [140, 242], menu: [-30, 242] });
    render(<Demo />);
    expect(nudge(await open())).toBe("46px");
  });

  it("moves a panel that hangs off the right back inside the gutter", async () => {
    lay({ anchor: [140, 250], menu: [140, 412] });
    render(<Demo />);
    expect(nudge(await open())).toBe("-38px");
  });

  it("leaves a panel that is on the screen where the stylesheet put it", async () => {
    lay({ anchor: [330, 374], menu: [102, 374] });
    render(<Demo />);
    expect(nudge(await open())).toBe("");
  });

  it("keeps inside whatever box would cut it: the page's scroller, which stops at the rail", async () => {
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1440);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function rect() {
      if (this.classList.contains("book__scroll")) return box(260, 1440);
      if (this.classList.contains("anchor")) return box(376, 472);
      return this.classList.contains("menu") ? box(200, 472) : box(0, 0);
    });
    render(
      <div className="book__scroll" style={{ overflowX: "auto" }}>
        <Demo />
      </div>,
    );
    expect(nudge(await open())).toBe("76px");
  });

  it("and the table's shelf board, which is no page scroller but cuts all the same", async () => {
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1440);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function rect() {
      if (this.classList.contains("board")) return box(24, 1012);
      if (this.classList.contains("anchor")) return box(240, 272);
      return this.classList.contains("menu") ? box(0, 272) : box(0, 0);
    });
    render(
      <div className="board" style={{ overflowX: "hidden" }}>
        <div>
          <Demo />
        </div>
      </div>,
    );
    expect(nudge(await open())).toBe("40px");
  });

  it("is not pushed further in than its own trigger sits: the Shelf menu, at the board's edge", async () => {
    vi.spyOn(document.documentElement, "clientWidth", "get").mockReturnValue(1440);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function rect() {
      if (this.classList.contains("board")) return box(24, 1012);
      if (this.classList.contains("anchor")) return box(976, 1012);
      return this.classList.contains("menu") ? box(740, 1012) : box(0, 0);
    });
    render(
      <div className="board" style={{ overflowX: "auto" }}>
        <Demo />
      </div>,
    );
    expect(nudge(await open())).toBe("");
  });

  it("measures again when the window changes width", async () => {
    lay({ anchor: [330, 374], menu: [102, 374] });
    render(<Demo />);
    const panel = await open();
    expect(nudge(panel)).toBe("");
    lay({ anchor: [140, 242], menu: [-30, 242] });
    window.dispatchEvent(new Event("resize"));
    expect(nudge(panel)).toBe("46px");
  });

  it("is moved by that much, and is never wider than the screen", () => {
    const open = css.indexOf("\n.menu {");
    const rule = css.slice(open, css.indexOf("\n}", open));
    expect(rule).toMatch(/translate:\s*var\(--menu-nudge, 0\) 0/);
    expect(rule).toMatch(/max-width:\s*calc\(100vw - 2 \* var\(--sp-4\)\)/);
  });
});
