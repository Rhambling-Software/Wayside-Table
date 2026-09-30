/**
 * Who can see this — the pill, and the dialog it opens (#593; the drawing's
 * `audPill` and `audMenu`, `shared/talk.js`, lane 6a's "Who can see this").
 *
 * Built once, here, because the catalogue says so twice: lane 7's threads use
 * it first, and lane 8's GM blocks, visibility blocks, map markers, reveals and
 * handouts and lane 11's sheet fields reuse it.
 *
 *   AudiencePill     how an audience reads, closed: a label on a row or a
 *                    post, or — `control` — the button that opens the picker
 *   AudienceMenu     the picker itself: the choices with a sentence each, and
 *                    for "Chosen people" a Players | Characters switch and a
 *                    checklist, with who is always included at its foot
 *   AudienceControl  the two together, anchored: what a form or a thread uses
 *
 * **The value is the server's read shape** (`audience.js`), names and all, so
 * the pill can say "Tomás, Ines and you" without asking anybody. `toWire`
 * turns it into what a page sends.
 *
 * **The roster** is who can be chosen, and who the GMs are:
 *
 *   { me: { user_id, name }, total, gms: [{ user_id, name }],
 *     players: [{ user_id, name, character }], characters: [{ character_id, name, played_by }],
 *     outsideParty: [names] }
 *
 * **Keyboard.** The pill is a button with `aria-haspopup="dialog"`. Opening it
 * moves focus to the current choice; the choices are real radios in a
 * fieldset, so the arrows move the choice as a radio group's do. Tab walks the
 * dialog and **stays in it** (focus is trapped while it is open); Enter or
 * Escape closes it and gives focus back to the pill; so does a press outside.
 * A pointer that picks anything but "Chosen people" closes it too, since that
 * choice is the whole of the answer — "Chosen people" stays open for the list.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { cx } from "../cx.js";
import { Icon } from "../Icon/index.jsx";
import { Segmented } from "../Segmented/index.jsx";
import { useOnClickOutside } from "../useOnClickOutside.js";
import { AUDIENCE_ICONS, alwaysIncluded, audienceText, isNarrow } from "./audience.js";
import "../Menu/Menu.css";
import "./AudiencePicker.css";

const NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
const count = (n) => NUMBERS[n] ?? String(n);

/** What each choice means, a sentence each — the drawing's words. */
function choicesFor({ gm, roster, byChars }) {
  const outside = roster?.outsideParty ?? [];
  const partyHere =
    outside.length > 0 && outside.length <= 3
      ? ` Here that is everyone but ${outside.length === 1 ? outside[0] : `${outside.slice(0, -1).join(", ")} and ${outside[outside.length - 1]}`}.`
      : "";
  const total = roster?.total ?? 0;
  const me = roster?.me?.user_id ?? null;
  const gms = roster?.gms ?? [];
  return [
    ["table", "Everyone at the table", total > 1 ? `All ${count(total)} of you.` : "Everyone in this campaign."],
    ["party", "The party", `Whoever plays one of the party’s characters.${partyHere}`],
    gm
      ? null
      : ["mine", audienceText({ kind: "mine", user: roster?.me, gms }, { me }), "Nobody else, until one of you widens it."],
    ["chosen", "Chosen people", byChars ? "Pick characters: whoever plays them now sees it." : "Pick who."],
    gm ? ["gm", "GMs only", "You, and any other GM of this campaign."] : null,
  ].filter(Boolean);
}

/**
 * AudiencePill — an audience, closed. Narrower than the table wears the GM
 * tint, so a private thing is never mistaken for a public one at a glance.
 */
export function AudiencePill({ audience, me, className, ...rest }) {
  if (!audience) return null;
  return (
    <span className={cx("audpill", `audpill--${audience.kind}`, "audpill--label", className)} {...rest}>
      <Icon name={AUDIENCE_ICONS[audience.kind]} />
      <span className="sr-only">Who can see it: </span>
      <span>{audienceText(audience, { me })}</span>
    </span>
  );
}

/** The pill as the control that opens the picker. */
function PillButton({ audience, me, open, panelId, label, onClick, buttonRef, className }) {
  const text = audienceText(audience, { me });
  return (
    <button
      type="button"
      ref={buttonRef}
      className={cx("audpill", `audpill--${audience?.kind}`, className)}
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-controls={open ? panelId : undefined}
      // "Who can see this: The party" — the question as well as the answer, so
      // the button says what it changes and not only what it is now.
      aria-label={`${label}: ${text}`}
      onClick={onClick}
    >
      <Icon name={AUDIENCE_ICONS[audience?.kind]} />
      <span>{text}</span>
      <span className="audpill__caret" aria-hidden="true">
        ▾
      </span>
    </button>
  );
}

/**
 * AudienceMenu — the picker. Drawn in place (a still on /design) unless
 * `floating`, when it hangs under its pill as the kit's popover does.
 *
 *   value      the audience (read shape)
 *   onChange   the next one, as the reader changes it
 *   roster     who can be chosen, and the GMs
 *   gm         the reader is a GM: GMs only instead of "just you and …"
 *   use        "thread" | "note" | "article": which list comes first when
 *              choosing people (IS-126), and the note's own heading
 *   onPick     a pointer chose a whole answer (not "Chosen people"), so the
 *              control can close
 */
export function AudienceMenu({
  value,
  onChange,
  roster,
  gm = false,
  use = "thread",
  options,
  label = "Who can see this",
  floating = false,
  panelRef,
  id,
  onPick,
  className,
}) {
  const auto = useId();
  const name = `aud-${id ?? auto}`;
  const titleId = `${name}-t`;
  const byChars = value?.kind === "chosen" ? value.by === "characters" : use === "article";
  const pointer = useRef(false);
  useEffect(() => {
    const press = () => {
      pointer.current = true;
    };
    const key = () => {
      pointer.current = false;
    };
    document.addEventListener("pointerdown", press, true);
    document.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("pointerdown", press, true);
      document.removeEventListener("keydown", key, true);
    };
  }, []);
  const gms = roster?.gms ?? [];
  const me = roster?.me ?? null;

  let opts = choicesFor({ gm, roster, byChars });
  if (options) opts = opts.filter(([k]) => options.includes(k));

  /* A player is always inside their own choice of people (the server adds
     them either way), so they are in the value from the start — that is what
     lets the pill say "Tomás, Ines and you" — and never a box to tick. */
  const always = !gm && me ? [{ user_id: me.user_id, name: me.name }] : [];

  /* The audience a choice makes, or the one in hand when it is already it. */
  const choose = (kind) => {
    if (value?.kind === kind) return value;
    const next =
      kind === "mine"
        ? { kind, user: me, people: [], by: "players", gms }
        : kind === "chosen"
          ? { kind, people: always, by: use === "article" ? "characters" : "players", gms }
          : { kind, people: [], by: "players", gms };
    onChange?.(next);
    return next;
  };

  const picks = byChars
    ? (roster?.characters ?? []).map((c) => ({
        key: `c:${c.character_id}`,
        ref: { character_id: c.character_id, name: c.name, played_by: c.played_by },
        name: c.name,
        sub: c.played_by ? `played by ${c.played_by.name}` : null,
      }))
    : (roster?.players ?? [])
        // A player is always in their own choice (the server adds them), so
        // they are not a box to tick — one that could be unticked would say
        // something the server will not do.
        .filter((p) => gm || p.user_id !== me?.user_id)
        .map((p) => ({
          key: `u:${p.user_id}`,
          ref: { user_id: p.user_id, name: p.name },
          name: p.name,
          sub: p.character ? `plays ${p.character.name}` : null,
        }));
  const chosenKeys = new Set(
    (value?.people ?? []).map((p) => (p.character_id ? `c:${p.character_id}` : `u:${p.user_id}`)),
  );

  const toggle = (pick) => {
    const people = value?.people ?? [];
    const next = chosenKeys.has(pick.key)
      ? people.filter((p) => (p.character_id ? `c:${p.character_id}` : `u:${p.user_id}`) !== pick.key)
      : [...people, pick.ref];
    onChange?.({ ...value, people: next });
  };

  return (
    <div
      ref={panelRef}
      id={id}
      className={cx("menu", "audmenu", !floating && "audmenu--still", floating && "menu--left", className)}
      role="dialog"
      aria-labelledby={titleId}
      // -1: the panel is not in the tab order, but it has to be able to hold
      // focus when it opens with nothing chosen yet.
      tabIndex={-1}
    >
      <div className="menu__head">
        <b id={titleId}>{label}</b>
        {use === "note" && <span className="faint audmenu__sub">A note for fewer people</span>}
      </div>
      <div className="menu__scroll">
        <fieldset className="audmenu__set">
          <legend className="sr-only">{label}</legend>
          <ul className="audmenu__list">
            {opts.map(([k, title, desc]) => (
              <li key={k}>
                <label
                  className={cx("audmenu__opt", value?.kind === k && "is-on", isNarrow(k) && "audmenu__opt--narrow")}
                >
                  {/* A pointer that picks a whole answer closes the picker;
                      the arrows moving the choice — which the browser also
                      reports as a click on the radio — must not. `pointer`
                      says which it was (set by a press, cleared by a key). */}
                  <input
                    type="radio"
                    name={name}
                    checked={value?.kind === k}
                    onChange={() => choose(k)}
                    onClick={() => {
                      if (!pointer.current) return;
                      pointer.current = false;
                      const next = choose(k);
                      if (k !== "chosen") onPick?.(next);
                    }}
                  />
                  <Icon name={AUDIENCE_ICONS[k]} />
                  <span>
                    <b>{title}</b>
                    <span className="faint">{desc}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
        {value?.kind === "chosen" && (
          <div className="audmenu__pick">
            <Segmented
              label="Choose by"
              value={byChars ? "characters" : "players"}
              options={[
                { value: "players", label: "Players" },
                { value: "characters", label: "Characters" },
              ]}
              // Switching lists starts the list again: a player ticked is
              // not a character ticked, and carrying one over would guess.
              onChange={(by) => onChange?.({ ...value, by, people: always })}
            />
            <fieldset className="audmenu__set">
              <legend className="sr-only">{byChars ? "Characters" : "Players"}</legend>
              {picks.length ? (
                <ul className="audmenu__people">
                  {picks.map((p) => (
                    <li key={p.key}>
                      <label>
                        <input type="checkbox" checked={chosenKeys.has(p.key)} onChange={() => toggle(p)} />{" "}
                        <b>{p.name}</b>
                        {p.sub && (
                          <>
                            {" "}
                            <span className="faint">{p.sub}</span>
                          </>
                        )}
                      </label>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="faint audmenu__none">
                  {byChars ? "Nobody is playing a character yet." : "There is nobody else to choose yet."}
                </p>
              )}
            </fieldset>
          </div>
        )}
      </div>
      <div className="menu__foot faint audmenu__foot">{alwaysIncluded(gms)}</div>
    </div>
  );
}

const FOCUSABLE = 'input:not([disabled]), button:not([disabled]), [href], select, textarea, [tabindex]:not([tabindex="-1"])';

/**
 * AudienceControl — the pill that opens the picker, anchored under it.
 *
 *   value / onChange   the audience, changed live as the reader picks
 *   onDone(value)      the picker closed, with what it closed on — a thread's
 *                      audience changes once, on close, not on every tick
 *   open / onOpen / onClose   optional: a page that opens it from elsewhere
 *                      (a thread's "Change who can see it") holds the state
 */
export function AudienceControl({
  value,
  onChange,
  onDone,
  roster,
  gm = false,
  use = "thread",
  options,
  label = "Who can see this",
  open: openProp,
  onOpen,
  onClose,
  className,
}) {
  const [inner, setInner] = useState(false);
  const open = openProp ?? inner;
  const anchorRef = useRef(null);
  const buttonRef = useRef(null);
  const panelRef = useRef(null);
  const wasOpen = useRef(null);
  const latest = useRef(value);
  useEffect(() => {
    latest.current = value;
  });
  const panelId = useId();

  /* `final` is the answer a pointer has just picked, which has not been
     rendered yet and so is not in `latest`. */
  const close = useCallback(
    (returnFocus = true, final = undefined) => {
      if (openProp === undefined) setInner(false);
      onClose?.();
      onDone?.(final ?? latest.current);
      if (returnFocus) buttonRef.current?.focus();
    },
    [openProp, onClose, onDone],
  );

  // On the click, not the press: the panel can sit in a dialog whose layout
  // moves when it closes, and the press would move the reader's target out
  // from under the release (#918).
  useOnClickOutside(anchorRef, () => close(false), open, { on: "click" });

  // Focus goes in on the false → true edge only, as Menu's does: to the
  // current choice, where the arrows will move it.
  useEffect(() => {
    const prev = wasOpen.current;
    wasOpen.current = open;
    if (!open || prev === true) return;
    const panel = panelRef.current;
    (panel?.querySelector("input[type=radio]:checked") ?? panel?.querySelector("input") ?? panel)?.focus();
  }, [open]);

  // Escape, Enter and the trap, heard on the document as the Bell's are: a
  // dialog is not an interactive role, so a key handler on it is not where
  // the keys arrive.
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      const panel = panelRef.current;
      if (!panel || !panel.contains(e.target)) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close();
      } else if (e.key === "Enter" && e.target.matches?.("input")) {
        // A radio or a box inside a form would submit it; here it is "done".
        e.preventDefault();
        close();
      } else if (e.key === "Tab") {
        const all = Array.from(panel.querySelectorAll(FOCUSABLE)).filter(
          (el) => !(el.type === "radio" && !el.checked && panel.querySelector(`input[name="${el.name}"]:checked`)),
        );
        if (!all.length) return;
        const first = all[0];
        const last = all[all.length - 1];
        if (e.shiftKey && (document.activeElement === first || document.activeElement === panel)) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open, close]);

  return (
    <span className={cx("anchor", "audctl", className)} ref={anchorRef}>
      <PillButton
        audience={value}
        me={roster?.me?.user_id ?? null}
        open={open}
        panelId={panelId}
        label={label}
        buttonRef={buttonRef}
        onClick={() => {
          if (open) close();
          else if (openProp === undefined) {
            setInner(true);
            onOpen?.();
          } else onOpen?.();
        }}
      />
      {open && (
        <AudienceMenu
          floating
          id={panelId}
          panelRef={panelRef}
          value={value}
          onChange={onChange}
          roster={roster}
          gm={gm}
          use={use}
          options={options}
          label={label}
          onPick={(next) => close(true, next)}
        />
      )}
    </span>
  );
}
