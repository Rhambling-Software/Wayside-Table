/**
 * Who was involved in an event, as the Reword box edits it (#1190): the people
 * as removable chips, and an "Add someone" combobox that searches the
 * campaign's characters, members and NPC pages.
 *
 * - **The list is the value.** `value` is the names, `onChange` takes the new
 *   list. Nobody is allowed and said plainly, "No one in particular" — scenery
 *   and a narrated happening have no one.
 * - **Combobox**, the pattern Find (the table's search) uses: the input carries
 *   `role="combobox"` over a `role="listbox"`, `aria-activedescendant` says
 *   which row the arrows are on, Enter adds it, Escape closes the list (and a
 *   second Escape is the caller's, `onEscape`). There is no shared combobox in
 *   `src/ui` to reuse: Search says it has none on purpose, and Find's is inline.
 * - **A name that matches nothing is still a name**: "Add “Hob”" is the last
 *   row, so a character the wiki has no page for can be put on an event. Up to
 *   12 people, 100 characters each — the server's limits.
 * - Characters come first, as the server sends them; each row's detail
 *   ("played by Dana", "NPC page") is faint.
 * - Asked for debounced and the earlier ask aborted, as the app bar's search is.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Icon } from "../../ui/index.js";
import { fetchEventPeople } from "../../api/sessions.js";
import { ACTORS_MAX, ACTOR_MAX_CHARS, NO_ONE } from "./events.js";

const DEBOUNCE_MS = 250;

const has = (names, name) => names.some((n) => n.toLowerCase() === name.toLowerCase());

export default function EventPeople({ sessionId, at, value, onChange, onEscape }) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [answer, setAnswer] = useState({ key: null, people: [] });
  const [cursor, setCursor] = useState({ key: "", index: null });
  const [said, setSaid] = useState("");
  const input = useRef(null);
  const listId = useId();

  const typed = query.trim();
  const full = value.length >= ACTORS_MAX;
  const key = `${sessionId}|${typed}`;

  useEffect(() => {
    if (!open || full) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      fetchEventPeople(sessionId, typed, { signal: ctrl.signal })
        .then((d) => setAnswer({ key, people: Array.isArray(d?.people) ? d.people : [] }))
        .catch((err) => {
          if (err?.name === "AbortError") return;
          setAnswer({ key, people: [] });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [open, full, sessionId, typed, key]);

  const answered = answer.key === key;
  const options = (answered ? answer.people : [])
    .filter((p) => !has(value, p.name))
    .map((p) => ({ id: `p-${p.kind}-${p.name}`, name: p.name, detail: p.detail }));
  const exact = options.some((o) => o.name.toLowerCase() === typed.toLowerCase());
  if (typed && !exact && !has(value, typed)) {
    options.push({ id: "free", name: typed, free: true, detail: null });
  }

  // The highlight belongs to the box's text: typing puts it back on the first
  // row by arithmetic. With nothing typed none is chosen until an arrow is
  // pressed, so Enter on an empty box adds nobody.
  const index =
    cursor.key === key && cursor.index != null
      ? Math.min(cursor.index, options.length - 1)
      : options.length && typed
        ? 0
        : null;
  const move = (i) => setCursor({ key, index: i });
  const shown = open && !full && options.length > 0;

  const add = (name) => {
    const clean = name.trim().slice(0, ACTOR_MAX_CHARS);
    if (!clean || has(value, clean) || value.length >= ACTORS_MAX) return;
    onChange([...value, clean]);
    setQuery("");
    setOpen(false);
    setSaid(`${clean} added`);
    input.current?.focus();
  };
  const remove = (name) => {
    onChange(value.filter((n) => n !== name));
    setSaid(`${name} removed`);
    input.current?.focus();
  };

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      if (options.length) move(index == null ? 0 : Math.min(index + 1, options.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (options.length) move(index == null ? options.length - 1 : Math.max(index - 1, 0));
    } else if (e.key === "Enter") {
      // Enter here is only for adding, never a stray submit.
      e.preventDefault();
      if (index != null && options[index]) add(options[index].name);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (shown) setOpen(false);
      else onEscape?.();
    }
  };

  const active = shown && index != null && options[index] ? `${listId}-${options[index].id}` : undefined;

  return (
    <div className="evp">
      {value.length === 0 ? (
        <p className="evp__none">{NO_ONE}</p>
      ) : (
        <ul className="evp__chips" aria-label={`People in the event at ${at}`}>
          {value.map((name) => (
            <li key={name} className="chip evp__chip">
              <span>{name}</span>
              <button type="button" className="evp__x" aria-label={`Remove ${name}`} onClick={() => remove(name)}>
                <Icon name="close" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {full ? (
        <p className="form__hint evp__full">{ACTORS_MAX} people is the most one event can have.</p>
      ) : (
        <input
          ref={input}
          role="combobox"
          type="text"
          className="field evp__input"
          value={query}
          maxLength={ACTOR_MAX_CHARS}
          placeholder="Add someone"
          aria-label={`Add someone to the event at ${at}`}
          aria-expanded={shown}
          aria-autocomplete="list"
          aria-controls={listId}
          aria-activedescendant={active}
          autoComplete="off"
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
      )}
      <ul id={listId} role="listbox" aria-label="People to add" className="evp__list" hidden={!shown}>
        {options.map((o, i) => (
          // The input carries the keyboard (aria-activedescendant); the row is
          // for the pointer, and mousedown is held back so the input keeps
          // focus long enough for the click to land.
          // eslint-disable-next-line jsx-a11y/click-events-have-key-events
          <li
            key={o.id}
            id={`${listId}-${o.id}`}
            role="option"
            tabIndex={-1}
            aria-selected={i === index}
            className={i === index ? "evp__opt is-on" : "evp__opt"}
            onMouseDown={(e) => e.preventDefault()}
            onMouseEnter={() => move(i)}
            onClick={() => add(o.name)}
          >
            {o.free ? (
              <span>Add “{o.name}”</span>
            ) : (
              <>
                <span>{o.name}</span>
                {o.detail && <span className="evp__detail">{o.detail}</span>}
              </>
            )}
          </li>
        ))}
      </ul>
      <p className="sr-only" role="status">
        {said}
      </p>
    </div>
  );
}
