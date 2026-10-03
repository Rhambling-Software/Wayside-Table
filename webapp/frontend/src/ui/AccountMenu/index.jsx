/**
 * AccountMenu — the identity disc in the app bar, and what it opens (SH-4,
 * #656; the drawing is the kit's `accountMenu`).
 *
 *   <AccountMenu
 *     me={{ name: "Dana Whitlock", pronouns: "she/her", initial: "D", gm: true }}
 *     billing
 *     theme={{ value: mode, onChange: setMode }}
 *     onSignOut={signOut}
 *   />
 *
 * Four things, in the kit's order: who you are, the things you can go to, the
 * theme, and the way out. The name at the top is a *person's* — with their
 * pronouns, because #653 asks for them wherever a person is named and this is
 * the one place a person is named to themselves. A character's pronouns never
 * appear here, whatever they play.
 *
 * Theme is three choices, not a switch: a two-state toggle cannot say "follow
 * the system", which is the default and what most people want. It draws like
 * `Segmented` (the strip's own classes), but is a `role="group"` of
 * `menuitemradio`s rather than a `radiogroup` of `radio`s, because it lives
 * inside this menu and a menu's own children have to be group/menuitem*.
 *
 * Open state is the component's own unless the page takes it (`open` +
 * `onOpen`/`onClose`): the app bar has three popovers and only one may be open
 * at a time, so the shell has to be able to say which — but a menu on its own,
 * or a still on /design, should not need a reducer to be drawn.
 *
 * Props
 *   me         { name, pronouns, initial, pc, gm } — a person, never a character
 *   items      the rows between the identity block and Sign out;
 *              [{ label, icon, href?, onSelect? }], defaulting to the kit's
 *   billing    insert the kit's "Plan & billing" row after the first one
 *   theme      { value, onChange } — "light" | "dark" | "auto"
 *   onSignOut  the last row
 *   open/onOpen/onClose/defaultOpen  the popover, if the page owns it
 */

import { useId, useState } from "react";
import { Menu, MenuGroup, MenuItem } from "../Menu/index.jsx";
import { PersonDisc } from "../PersonDisc/index.jsx";
import { Icon } from "../Icon/index.jsx";
// The theme strip draws with the segmented strip's own classes (`.seg`,
// `.seg__btn`) without being a `Segmented` (see below) — its stylesheet, not
// its component, so the look is the kit's whether or not anything else on
// the page pulls in `Segmented` too.
import "../Segmented/Segmented.css";
import "./AccountMenu.css";

export const THEME_OPTIONS = [
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
  { value: "auto", label: "Auto" },
];

/* The kit's five entries. Admin is not among them: an instance admin gets it
   as one more row the caller passes, because whether this person is one is the
   shell's fact, not the menu's. */
const DEFAULT_ITEMS = [
  { label: "Profile", icon: "members", href: "/profile" },
  { label: "Help", icon: "help", href: "/help" },
  { label: "Accessibility", icon: "view-as", href: "/accessibility" },
];
const BILLING = { label: "Plan & billing", icon: "owner", href: "/billing" };

/* The theme strip is a group of `menuitemradio`s, not a `Segmented`: a menu's
   own children have to be group/menuitem* (#745), and inside a menu Up and
   Down already belong to Menu, moving between rows with the strip as one of
   them. So only Left/Right/Home/End move the roving focus here, and they stop
   the press before it reaches Menu's own handler; Enter and Space are a
   button's own click, needing nothing extra. Escape and Tab are left to carry
   on up: they belong to the panel. */
const STEP = { ArrowLeft: -1, ArrowRight: 1 };
function onThemeKeyDown(e) {
  const { key } = e;
  if (!(key in STEP) && key !== "Home" && key !== "End") return;
  e.preventDefault();
  e.stopPropagation();
  const btns = Array.from(e.currentTarget.parentElement.querySelectorAll('[role="menuitemradio"]'));
  const here = btns.indexOf(e.currentTarget);
  let next;
  if (key === "Home") next = 0;
  else if (key === "End") next = btns.length - 1;
  else next = (here + STEP[key] + btns.length) % btns.length;
  btns[next].focus();
}

/** One row: a link when it goes somewhere, a button when it does something. */
function AccountRow({ item, onDone }) {
  if (item.href) {
    return (
      <li role="none">
        {/* The kit's rows are all buttons because the prototype has no router.
            A row that goes to a page is a real link here, so it can be opened
            in a tab and its address copied. */}
        <a role="menuitem" href={item.href} onClick={onDone}>
          {item.icon && <Icon name={item.icon} />}
          {item.label}
        </a>
      </li>
    );
  }
  return (
    <MenuItem icon={item.icon} onSelect={item.onSelect}>
      {item.label}
    </MenuItem>
  );
}

export function AccountMenu({
  me,
  items = DEFAULT_ITEMS,
  billing = false,
  theme,
  onSignOut,
  open,
  onOpen,
  onClose,
  defaultOpen = false,
  className,
}) {
  const [self, setSelf] = useState(defaultOpen);
  const themeLabelId = useId();
  const isOpen = open ?? self;
  const openIt = () => (onOpen ? onOpen() : setSelf(true));
  const closeIt = () => (onClose ? onClose() : setSelf(false));

  const rows = billing ? [items[0], BILLING, ...items.slice(1)].filter(Boolean) : items;

  return (
    <Menu
      open={isOpen}
      onOpen={openIt}
      onClose={closeIt}
      label="Account"
      className={className}
      trigger={({ ref, props }) => (
        <button type="button" ref={ref} className="appbar__me" aria-label="Your account" {...props}>
          <PersonDisc initial={me.initial} pc={me.pc} gm={me.gm} />
        </button>
      )}
      head={
        <div className="menu__me">
          <PersonDisc initial={me.initial} pc={me.pc} gm={me.gm} />
          <div>
            <div className="menu__name">{me.name}</div>
            {me.pronouns && <div className="menu__pron">{me.pronouns}</div>}
          </div>
        </div>
      }
    >
      <MenuGroup>
        {rows.map((item) => (
          <AccountRow key={item.label} item={item} onDone={closeIt} />
        ))}
      </MenuGroup>
      {theme && (
        <div className="menu__theme">
          <span className="label" id={themeLabelId}>
            <Icon name="theme" /> Theme
          </span>
          <div role="group" aria-labelledby={themeLabelId} className="seg menu__theme-seg">
            {THEME_OPTIONS.map((o) => (
              <button
                key={o.value}
                type="button"
                role="menuitemradio"
                className="seg__btn"
                aria-checked={theme.value === o.value}
                onClick={() => theme.onChange(o.value)}
                onKeyDown={onThemeKeyDown}
              >
                {o.label}
              </button>
            ))}
          </div>
        </div>
      )}
      <MenuGroup last>
        <MenuItem icon="sign-out" onSelect={onSignOut}>
          Sign out
        </MenuItem>
      </MenuGroup>
    </Menu>
  );
}
