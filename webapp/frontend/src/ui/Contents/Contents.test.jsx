import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Contents, ContentsSheet, CONTENTS_ICONS } from "./index.jsx";

const GROUPS = [
  {
    label: "Contents",
    items: [
      { id: "thisweek", label: "This week", href: "/c/1" },
      { id: "sessions", label: "Sessions", href: "/c/1/sessions", count: 14 },
      {
        id: "highlights",
        label: "Highlights",
        href: "/c/1/highlights",
        current: true,
        subHead: "Session 14",
        sub: [
          { id: "quotes", label: "Quotes", href: "#quotes", current: true },
          { id: "moments", label: "Moments", href: "#moments" },
        ],
      },
    ],
  },
  { label: "Running it", items: [{ id: "prep", label: "Prep · Session 14", href: "/c/1/prep" }] },
];

const YOU = {
  name: "Dana",
  pronouns: "she/her",
  initial: "D",
  gm: true,
  items: [{ label: "Profile", icon: "members", href: "/profile" }],
  theme: { value: "auto", onChange: () => {} },
  onSignOut: vi.fn(),
};

function Frame({ open, onClose = () => {} }) {
  return (
    <>
      <button type="button">Contents</button>
      <ContentsSheet
        open={open}
        onClose={onClose}
        title="The Amberwake Accord"
        groups={GROUPS}
        you={YOU}
      />
    </>
  );
}

describe("Contents (the rail)", () => {
  it("is a named landmark with the campaign at the top", () => {
    render(<Contents title="The Amberwake Accord" meta="Pathfinder 2e · 6 members" groups={GROUPS} />);
    const nav = screen.getByRole("navigation", { name: "Contents" });
    expect(nav).toHaveClass("rail");
    expect(screen.getByText("The Amberwake Accord")).toBeInTheDocument();
    expect(screen.getByText("Pathfinder 2e · 6 members")).toBeInTheDocument();
  });

  it("draws entries as links, with the current one saying so", () => {
    render(<Contents groups={GROUPS} />);
    expect(screen.getByRole("link", { name: /This week/ })).toHaveAttribute("href", "/c/1");
    expect(screen.getByRole("link", { name: /Highlights/ })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /This week/ })).not.toHaveAttribute("aria-current");
  });

  it("shows a count beside an entry that has one", () => {
    const { container } = render(<Contents groups={GROUPS} />);
    expect(container.querySelector(".toc__count")).toHaveTextContent("14");
  });

  it("opens the current entry's own headings, and marks where you are in them", () => {
    const { container } = render(<Contents groups={GROUPS} />);
    const sub = container.querySelector(".toc--sub");
    expect(sub).toBeInTheDocument();
    expect(sub).toHaveTextContent("Session 14");
    expect(screen.getByRole("link", { name: "Quotes" })).toHaveAttribute("aria-current", "location");
    expect(screen.getByRole("link", { name: "Moments" })).not.toHaveAttribute("aria-current");
  });

  it("says what the current entry is inside even before it has headings of its own", () => {
    // A session's page names the session under Sessions (#760) while the
    // page's own sections are still to come.
    const bare = [
      {
        items: [
          { id: "sessions", label: "Sessions", href: "/c/1/sessions", current: true, subHead: "Session 14" },
        ],
      },
    ];
    const { container } = render(<Contents groups={bare} />);
    const sub = container.querySelector(".toc--sub");
    expect(sub).toHaveTextContent("Session 14");
    expect(sub.querySelectorAll("a")).toHaveLength(0);
  });

  it("keeps a closed entry's headings closed", () => {
    const shut = [{ items: [{ ...GROUPS[0].items[2], current: false }] }];
    const { container } = render(<Contents groups={shut} />);
    expect(container.querySelector(".toc--sub")).toBeNull();
  });

  it("puts the way back out at the foot", () => {
    render(<Contents groups={GROUPS} back={{ label: "All campaigns", href: "/" }} />);
    expect(screen.getByRole("link", { name: "All campaigns" })).toHaveAttribute("href", "/");
  });

  it("finds an entry's icon by its key, and lets the entry overrule it", () => {
    expect(CONTENTS_ICONS.thisweek).toBe("this-week");
    const { container } = render(
      <Contents groups={[{ items: [{ id: "thisweek", label: "This week", href: "#", icon: "gm" }] }]} />,
    );
    expect(container.querySelector("[data-icon]")).toHaveAttribute("data-icon", "gm");
  });
});

describe("ContentsSheet (the phone)", () => {
  it("is nothing at all until it is opened", () => {
    render(<Frame open={false} />);
    expect(screen.queryByRole("navigation", { name: "Contents" })).toBeNull();
  });

  it("opens as a named landmark with the same entries and a way to close", () => {
    render(<Frame open />);
    expect(screen.getByRole("navigation", { name: "Contents" })).toHaveClass("sheet__panel");
    expect(screen.getByRole("link", { name: /Sessions/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close contents" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("closes on the scrim, on Close, and on Escape", async () => {
    const onClose = vi.fn();
    const { rerender } = render(<Frame open onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "Close contents" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(3);
    rerender(<Frame open={false} onClose={onClose} />);
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it("moves focus into the panel when it opens and back when it closes", () => {
    const { rerender } = render(<Frame open={false} />);
    const opener = screen.getByRole("button", { name: "Contents" });
    opener.focus();

    rerender(<Frame open />);
    expect(screen.getByRole("navigation", { name: "Contents" })).toHaveFocus();

    rerender(<Frame open={false} />);
    expect(opener).toHaveFocus();
  });

  it("is a modal dialog, and keeps Tab inside it", async () => {
    render(<Frame open />);
    const dialog = screen.getByRole("dialog", { name: "Page contents" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    const stops = [...dialog.querySelectorAll("a[href], button, [tabindex]:not([tabindex='-1'])")];
    const first = stops[0];
    const last = stops[stops.length - 1];
    last.focus();
    await userEvent.tab();
    expect(first).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(last).toHaveFocus();
  });

  it("does not take focus from a sheet that was rendered already open", () => {
    render(<Frame open />);
    expect(document.body).toHaveFocus();
  });

  it("carries the account menu at its foot: the person, their entries, and three themes", () => {
    render(<Frame open />);
    expect(screen.getByText("Dana")).toBeInTheDocument();
    expect(screen.getByText("she/her")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Profile/ })).toHaveAttribute("href", "/profile");
    const theme = screen.getByRole("radiogroup", { name: "Theme" });
    expect(theme).toBeInTheDocument();
    // The way out is last, after the theme, as the kit draws it.
    const out = screen.getByRole("button", { name: /Sign out/ });
    expect(theme.compareDocumentPosition(out) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    out.click();
    expect(YOU.onSignOut).toHaveBeenCalled();
    expect(screen.getByRole("radio", { name: "Auto" })).toBeChecked();
    expect(screen.getAllByRole("radio")).toHaveLength(3);
  });
});
