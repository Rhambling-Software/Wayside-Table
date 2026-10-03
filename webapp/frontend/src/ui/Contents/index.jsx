/**
 * Contents — the campaign's chapters (SH-2, SH-3). Two shapes, one list.
 *
 * `Contents` is the rail down the left of the Book on a desktop. `ContentsSheet`
 * is the same list as the bottom sheet a phone opens from the bar's Contents
 * button, plus the "You" group — because there is no identity disc in the phone
 * bar, so the sheet is where the account menu lives (SH-4, 15 September). The
 * desktop rail has no "You" group at all: the disc is two inches away on every
 * page and a second copy is only a second thing to keep in step.
 *
 *   <Contents
 *     title="The Amberwake Accord"
 *     meta={<>Pathfinder 2e · 6 members<br />You run it</>}
 *     groups={[
 *       { label: "Contents", items: [{ id: "thisweek", label: "This week", href: "…", current: true }] },
 *       { label: "Running it", items: [{ id: "prep", label: "Prep · Session 14", href: "…" }] },
 *     ]}
 *     back={{ label: "All campaigns", href: "/" }}
 *   />
 *
 * An item is `{ id, label, icon?, count?, countTitle?, href, current?, sub?, subHead? }`.
 * `countTitle` says what a count that is not a number means ("?": it could
 * not be counted, WK-017), to a pointer and to a screen reader.
 * `id` is also how it finds its icon, through `CONTENTS_ICONS` — the kit's
 * `ICON_BY_KEY`, exported so a caller can read it rather than repeat it. A few
 * keys mean different things in different places (Home's campaign list reuses
 * `thisweek`), so an item's own `icon` wins, as it does in the kit.
 *
 * Items are links, not buttons: they go somewhere, and the current one says so
 * with `aria-current="page"` (a sub-heading within the current page uses
 * `aria-current="location"`). The kit draws them as buttons because a mockup
 * has nowhere to go.
 *
 * The sheet (#367): Escape closes it, focus moves into the panel when it opens
 * and back to whatever opened it when it closes. Rendering one already open —
 * a still on /design — never takes focus, because nobody asked it to.
 */

import { useEffect, useId, useRef } from "react";
import { cx } from "../cx.js";
import { Button } from "../Button/index.jsx";
import { Icon } from "../Icon/index.jsx";
import { PersonDisc } from "../PersonDisc/index.jsx";
import { Segmented } from "../Segmented/index.jsx";
import "./Contents.css";

/** The kit's ICON_BY_KEY (shell.js): one icon per Contents entry, by its key. */
export const CONTENTS_ICONS = {
  thisweek: "this-week",
  sessions: "sessions",
  highlights: "highlights",
  storyline: "storyline",
  analytics: "analytics",
  settings: "settings",
  prep: "prep",
  suggestions: "suggestions",
  wiki: "wiki",
  "w-People": "people",
  "w-Places": "places",
  "w-Groups": "groups",
  "w-Things": "things",
  "w-Events": "events",
  "w-Lore": "lore",
  "w-quests": "quests",
  "w-map": "map",
  "w-party": "party",
  "w-handouts": "handouts",
  "w-rules": "rules",
  "w-health": "wiki-health",
  home: "home",
  needs: "needs-you",
  profile: "members",
  help: "help",
};

const THEMES = [
  { value: "auto", label: "Auto" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];

function TocItem({ item }) {
  const icon = item.icon ?? CONTENTS_ICONS[item.id];
  // A current entry with a sub-head but no rows under it yet still says what
  // it is inside — "Session 14" under Sessions (#760) — so the head is drawn
  // on its own rather than dropped with the empty list.
  const sub = item.current && (item.sub?.length || item.subHead) ? (item.sub ?? []) : null;
  return (
    <li>
      <a href={item.href} aria-current={item.current ? "page" : undefined}>
        <span>
          {icon && <Icon name={icon} />}
          {item.label}
        </span>
        {item.count != null && (
          <span className="toc__count" title={item.countTitle}>
            {item.count}
            {item.countTitle && <span className="sr-only"> {item.countTitle}</span>}
          </span>
        )}
      </a>
      {sub && (
        <ul className="toc toc--sub">
          {item.subHead && (
            <li>
              <span className="label">{item.subHead}</span>
            </li>
          )}
          {sub.map((s) => (
            <li key={s.id}>
              <a href={s.href} aria-current={s.current ? "location" : undefined}>
                {s.label}
              </a>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/* The body both shapes share: the groups, then the way back out. The first
   group carries no `.rail__group`, which is the class that puts air above a
   group; the first one has the title above it already. */
function TocGroups({ groups, back }) {
  return (
    <>
      {groups.map((g, i) => (
        <div key={g.label ?? `group-${i}`} className={i > 0 ? "rail__group" : undefined}>
          {g.label && <span className="label">{g.label}</span>}
          <ul className="toc">
            {g.items.map((item) => (
              <TocItem key={item.id} item={item} />
            ))}
          </ul>
        </div>
      ))}
      {back && (
        <div className="rail__back">
          <ul className="toc">
            <li>
              <a href={back.href}>
                <span>
                  <Icon name="back" />
                  {back.label}
                </span>
              </a>
            </li>
          </ul>
        </div>
      )}
    </>
  );
}

function YouGroup({ you, labelId }) {
  return (
    <div className="rail__group you">
      <div className="you__me">
        <PersonDisc initial={you.initial} pc={you.pc} gm={you.gm} />
        <div>
          <div className="you__name">{you.name}</div>
          {you.pronouns && <div className="you__pron">{you.pronouns}</div>}
        </div>
      </div>
      {you.items?.length > 0 && (
        <ul className="toc">
          {you.items.map((item) => (
            <li key={item.label}>
              <a href={item.href}>
                <span>
                  {item.icon && <Icon name={item.icon} />}
                  {item.label}
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
      {you.theme && (
        <div className="you__theme">
          <span className="label" id={labelId}>
            <Icon name="theme" /> Theme
          </span>
          {/* Three choices, not a switch: a two-state toggle cannot say "follow
              the system", which is the default (SH-4). */}
          <Segmented
            options={THEMES}
            value={you.theme.value}
            onChange={you.theme.onChange}
            aria-labelledby={labelId}
          />
        </div>
      )}
      {/* The way out is last, and on its own, as the kit draws it. */}
      {you.onSignOut && (
        <ul className="toc">
          <li>
            <button type="button" onClick={you.onSignOut}>
              <span>
                <Icon name="sign-out" />
                Sign out
              </span>
            </button>
          </li>
        </ul>
      )}
    </div>
  );
}

export function Contents({ title, meta, groups = [], back, className, ...rest }) {
  return (
    <nav className={cx("rail", className)} aria-label="Contents" {...rest}>
      {title && <div className="rail__title">{title}</div>}
      {meta && <div className="rail__meta">{meta}</div>}
      <TocGroups groups={groups} back={back} />
    </nav>
  );
}

const SHEET_FOCUSABLE =
  "a[href], button:not([disabled]), input:not([disabled]):not([type='hidden']), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

export function ContentsSheet({ title, groups = [], back, you, open = false, onClose, className }) {
  const panelRef = useRef(null);
  const sheetRef = useRef(null);
  const wasOpen = useRef(null);
  const returnTo = useRef(null);
  const themeId = useId();

  // On the edges, not on every commit that happens to be open: a sheet that
  // mounts open (a still) never asked for focus, and taking it would move the
  // reader somewhere they did not go. `null` is "not seen yet", which is what
  // makes mounting open different from opening.
  useEffect(() => {
    const prev = wasOpen.current;
    wasOpen.current = open;
    if (open) {
      if (prev !== false) return;
      returnTo.current = document.activeElement;
      panelRef.current?.focus();
      return;
    }
    if (prev !== true) return;
    const to = returnTo.current;
    returnTo.current = null;
    if (to && typeof to.focus === "function") to.focus();
  }, [open]);

  // On the document rather than on the panel: the sheet covers the app, so
  // Escape has to work wherever focus happens to be — including on the scrim.
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      onClose?.();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  // Containment: the sheet covers the app but does not make it inert, so Tab
  // wraps inside it, last to first and back (as `Modal` does), and a Tab from
  // somewhere outside it comes back in. On the document, like Escape above.
  useEffect(() => {
    if (!open) return undefined;
    const onTab = (e) => {
      if (e.key !== "Tab" || !sheetRef.current) return;
      const stops = [...sheetRef.current.querySelectorAll(SHEET_FOCUSABLE)];
      if (!stops.length) return;
      const first = stops[0];
      const last = stops[stops.length - 1];
      const at = document.activeElement;
      const inside = sheetRef.current.contains(at);
      if (e.shiftKey && (at === first || at === panelRef.current || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (at === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onTab);
    return () => document.removeEventListener("keydown", onTab);
  }, [open]);

  if (!open) return null;
  return (
    <div
      className={cx("sheet", className)}
      role="dialog"
      aria-modal="true"
      aria-label="Page contents"
      ref={sheetRef}
    >
      <button type="button" className="sheet__scrim" aria-label="Close contents" onClick={onClose} />
      <nav className="sheet__panel" aria-label="Contents" tabIndex={-1} ref={panelRef}>
        <div className="sheet__grip" aria-hidden="true" />
        <div className="spread">
          <span className="rail__title">{title}</span>
          <Button size="sm" onClick={onClose}>
            Close
          </Button>
        </div>
        <TocGroups groups={groups} back={back} />
        {you && <YouGroup you={you} labelId={themeId} />}
      </nav>
    </div>
  );
}
