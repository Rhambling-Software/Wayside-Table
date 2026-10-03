import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AccountMenu } from "./index.jsx";

const DANA = { name: "Dana Whitlock", pronouns: "she/her", initial: "D", gm: true };

const trigger = () => screen.getByRole("button", { name: "Your account" });
const open = async () => {
  await userEvent.click(trigger());
  return screen.getByRole("menu", { name: "Account" });
};

describe("AccountMenu", () => {
  it("is the identity disc, and says nothing else until it is opened", () => {
    render(<AccountMenu me={DANA} />);
    expect(trigger()).toHaveAttribute("aria-haspopup", "menu");
    expect(trigger()).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(screen.queryByText("Dana Whitlock")).not.toBeInTheDocument();
  });

  it("names the person and their pronouns at the top", async () => {
    render(<AccountMenu me={DANA} />);
    await open();
    expect(screen.getByText("Dana Whitlock")).toBeInTheDocument();
    expect(screen.getByText("she/her")).toBeInTheDocument();
  });

  it("keeps the identity block out of the menu role — it is a heading, not something to choose", async () => {
    render(<AccountMenu me={DANA} />);
    const menu = await open();
    expect(within(menu).queryByText("Dana Whitlock")).not.toBeInTheDocument();
    expect(screen.getByText("Dana Whitlock")).toBeInTheDocument();
  });

  it("draws the kit's rows: Profile, Help and Accessibility, and Sign out last", async () => {
    render(<AccountMenu me={DANA} />);
    await open();
    const items = screen.getAllByRole("menuitem").map((el) => el.textContent);
    expect(items).toEqual(["Profile", "Help", "Accessibility", "Sign out"]);
    expect(screen.getByRole("menuitem", { name: "Profile" })).toHaveAttribute("href", "/profile");
    expect(screen.getByRole("menuitem", { name: "Accessibility" })).toHaveAttribute("href", "/accessibility");
  });

  it("Plan & billing only when the instance sells anything", async () => {
    const { unmount } = render(<AccountMenu me={DANA} />);
    await open();
    expect(screen.queryByRole("menuitem", { name: "Plan & billing" })).not.toBeInTheDocument();
    unmount();

    render(<AccountMenu me={DANA} billing />);
    await open();
    expect(screen.getAllByRole("menuitem").map((el) => el.textContent)).toEqual([
      "Profile",
      "Plan & billing",
      "Help",
      "Accessibility",
      "Sign out",
    ]);
  });

  it("takes the rows it is given, as buttons when they do something", async () => {
    const onSelect = vi.fn();
    render(<AccountMenu me={DANA} items={[{ label: "Admin", icon: "settings", onSelect }]} />);
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Admin" }));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("theme is three choices in one group, and says which one is on", async () => {
    const onChange = vi.fn();
    render(<AccountMenu me={DANA} theme={{ value: "auto", onChange }} />);
    await open();
    const strip = screen.getByRole("group", { name: "Theme" });
    expect(strip).toBeInTheDocument();
    expect(screen.getByRole("menuitemradio", { name: "Auto" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("menuitemradio", { name: "Light" })).toHaveAttribute("aria-checked", "false");
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Dark" }));
    expect(onChange).toHaveBeenCalledWith("dark");
  });

  it("Left and Right move focus within the strip without picking — Enter or Space does that", async () => {
    const onChange = vi.fn();
    render(<AccountMenu me={DANA} theme={{ value: "light", onChange }} />);
    await open();
    screen.getByRole("menuitemradio", { name: "Light" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    // Not the first menu item: the strip's own Right answers first and stops
    // the press before it reaches Menu's Down.
    expect(screen.getByRole("menuitemradio", { name: "Dark" })).toHaveFocus();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("Down from the strip moves to the next menu item (Sign out), as one stop", async () => {
    const onSignOut = vi.fn();
    render(<AccountMenu me={DANA} theme={{ value: "auto", onChange: () => {} }} onSignOut={onSignOut} />);
    await open();
    screen.getByRole("menuitemradio", { name: "Auto" }).focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toHaveFocus();
  });

  it("Escape still closes it from inside the theme strip", async () => {
    render(<AccountMenu me={DANA} theme={{ value: "auto", onChange: () => {} }} />);
    await open();
    screen.getByRole("menuitemradio", { name: "Auto" }).focus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();
  });

  it("signs out, and closes", async () => {
    const onSignOut = vi.fn();
    render(<AccountMenu me={DANA} onSignOut={onSignOut} />);
    await open();
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(onSignOut).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger()).toHaveFocus();
  });

  it("can be drawn already open without taking focus", () => {
    render(<AccountMenu me={DANA} defaultOpen />);
    expect(screen.getByRole("menu", { name: "Account" })).toBeInTheDocument();
    expect(document.body).toHaveFocus();
  });

  it("lets the page own the popover when it has more than one", async () => {
    const onOpen = vi.fn();
    render(<AccountMenu me={DANA} open={false} onOpen={onOpen} onClose={() => {}} />);
    await userEvent.click(trigger());
    expect(onOpen).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });
});
