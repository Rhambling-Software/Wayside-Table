/**
 * Find (TB-071 to TB-080, D53, IS-380): one search over tonight's shelf, the
 * wiki and the game's rules, with a preview beside the table rather than a
 * navigation away (TB-078). This is the dialog alone — picking a wiki or a
 * rules hit hands its id up to `onOpenEntry`, and the table draws the
 * preview in its own aside (`Preview.jsx`), because the dialog closes the
 * moment something is chosen.
 *
 * Ctrl K opens it from anywhere in Table mode (D117); the bar's Find button
 * does too. Reachable as a combobox: the box carries `role="combobox"` over
 * a `role="listbox"` of grouped options, `aria-activedescendant` says which
 * row the arrows are on, and Enter activates it — a shelf hit puts the card
 * on stage, a wiki or rules hit opens the preview (TB-078).
 *
 * Nothing is asked of the server for one letter (matches the shell's own
 * search, CA-095): a single shelf card can be found locally at once, but
 * `/search-all` refuses anything shorter than two, so there is nothing
 * honest to await from it. The request is debounced and its own keystroke's
 * predecessor aborted, the same as the app bar's search.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Icon, Modal, marked } from "../../ui/index.js";
import { searchCampaign } from "../../api/search.js";
import { displayTitle, kindOf } from "./cardKinds.js";
import { FindBrowse } from "./FindBrowse.jsx";

const DEBOUNCE_MS = 250;
const SECTION_LABEL = { shelf: "On the shelf", wiki: "In the wiki", rule: "In the rules" };
const SECTION_BADGE = { shelf: "Card", wiki: "Wiki", rule: "Rule" };

function shelfItems(cards, needle, numbers) {
  const lowered = needle.toLowerCase();
  const matches = lowered
    ? cards.filter((c) => displayTitle(c).toLowerCase().includes(lowered))
    : cards;
  return matches.map((c) => {
    const n = numbers?.get(c.id);
    return { type: "shelf", id: c.id, title: displayTitle(c), meta: n ? `${kindOf(c)} · ${n}` : kindOf(c) };
  });
}

export function Find({ cards, numbers, campaignId, systemKey = null, onPickCard, onOpenEntry, onClose }) {
  const [value, setValue] = useState("");
  // Browse the rules (#1243, D316): the same dialog, another view. The query
  // and the highlighted row live here, so Back puts the search back as it was.
  const [browsing, setBrowsing] = useState(false);
  const browseBtnRef = useRef(null);
  const cameBack = useRef(false);
  const [answer, setAnswer] = useState({ key: null, items: [], failed: false });
  const inputRef = useRef(null);
  const listboxId = useId();

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  // Back from browse: onto "Browse the rules ›", or the box when it is not drawn.
  useEffect(() => {
    if (browsing || !cameBack.current) return;
    cameBack.current = false;
    (browseBtnRef.current ?? inputRef.current)?.focus();
  }, [browsing]);

  const query = value.trim();
  const asking = Boolean(campaignId) && query.length >= 2;
  const key = asking ? `${campaignId}|${query}` : null;

  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchCampaign(campaignId, query, { kinds: ["wiki", "rule"], signal: ctrl.signal })
        .then((d) => setAnswer({ key, items: Array.isArray(d?.items) ? d.items : [], failed: false }))
        .catch((err) => {
          if (err?.name === "AbortError") return;
          setAnswer({ key, items: [], failed: true });
        });
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [asking, campaignId, query, key]);

  const answered = key != null && answer.key === key;
  const wikiAndRule = answered && !answer.failed ? answer.items : [];

  const items = [
    ...shelfItems(cards, query, numbers),
    ...wikiAndRule
      .filter((r) => r.kind === "wiki")
      .map((r) => ({ type: "wiki", id: r.id, title: r.title, meta: r.line, gm: r.gm })),
    ...wikiAndRule
      .filter((r) => r.kind === "rule")
      .map((r) => ({ type: "rule", id: r.id, title: r.title, meta: r.line, gm: r.gm })),
  ];

  // The highlight belongs to the query it was chosen under, so typing another
  // character puts it back on the first row by arithmetic rather than by an
  // effect that notices afterwards and pushes it there.
  const [cursor, setCursor] = useState({ value: "", index: 0 });
  const selected = cursor.value === value ? Math.min(cursor.index, Math.max(items.length - 1, 0)) : 0;
  const moveSelection = (index) => setCursor({ value, index });

  const optionId = (item) => `${listboxId}-${item.type}-${item.id}`;

  const activate = (item) => {
    if (!item) return;
    if (item.type === "shelf") onPickCard(item.id);
    else onOpenEntry({ kind: item.type, id: item.id, title: item.title });
    onClose();
  };

  const backToSearch = () => {
    cameBack.current = true;
    setBrowsing(false);
  };
  // Escape: out of browse first, out of the dialog second.
  const escape = () => (browsing ? backToSearch() : onClose());

  const browseButton = (
    <button
      ref={browseBtnRef}
      type="button"
      className="linkish"
      onClick={() => setBrowsing(true)}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          onClose();
        }
      }}
    >
      Browse the rules ›
    </button>
  );

  const onKeyDown = (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      moveSelection(Math.min(selected + 1, items.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      moveSelection(Math.max(selected - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      activate(items[selected]);
    } else if (e.key === "Escape") {
      e.preventDefault();
      escape();
    }
  };

  let lastType = null;

  return (
    <Modal open onClose={escape} className="modal--wide find" title={<span className="sr-only">Find</span>}>
      {browsing ? (
        <FindBrowse
          campaignId={campaignId}
          systemKey={systemKey}
          onBack={backToSearch}
          onPick={(r) => {
            onOpenEntry({ kind: "rule", id: r.id, title: r.name });
            onClose();
          }}
        />
      ) : (
        <>
      <div className="find__box">
        <Icon name="search" />
        <input
          ref={inputRef}
          role="combobox"
          type="text"
          className="field"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="A card, a wiki page or a rule…"
          aria-label="Find"
          aria-expanded="true"
          aria-autocomplete="list"
          aria-controls={listboxId}
          aria-activedescendant={items[selected] ? optionId(items[selected]) : undefined}
        />
      </div>
      <div id={listboxId} role="listbox" aria-label="Find results" className="find__results">
        {items.length === 0 && (
          <p className="find__none">
            {query
              ? `No matches for “${query}” on the shelf, in the wiki or in the rules.`
              : "Nothing on the shelf yet. Type to search the wiki and the rules."}
          </p>
        )}
        {items.map((item, idx) => {
          const heading = item.type !== lastType ? SECTION_LABEL[item.type] : null;
          lastType = item.type;
          const isSel = idx === selected;
          return (
            <div key={optionId(item)} className="find__item">
              {heading && (
                <p className="label find__group" role="presentation">
                  {heading}
                </p>
              )}
              {/* A composite widget's option: the input carries the keyboard
                  (arrows, Enter, Escape) via aria-activedescendant. tabIndex
                  -1 keeps it out of Tab's own order while satisfying that an
                  interactive role is focusable at all. */}
              {/* eslint-disable-next-line jsx-a11y/click-events-have-key-events */}
              <div
                id={optionId(item)}
                role="option"
                tabIndex={-1}
                aria-selected={isSel}
                className={isSel ? "find__row is-on" : "find__row"}
                onMouseEnter={() => moveSelection(idx)}
                onClick={() => activate(item)}
              >
                <span className="find__t">
                  {marked(item.title, value)}
                  {item.gm && <span className="tag find__gm">GMs only</span>}
                </span>
                <span className="find__badge">{SECTION_BADGE[item.type]}</span>
                {item.meta && <span className="find__meta">{marked(item.meta, value)}</span>}
              </div>
            </div>
          );
        })}
      </div>
      {/* Under the list, never in it: a listbox may hold only options, and the
          rules group's heading must read as just its name (#1320 journeys). */}
      {systemKey && <p className="find__browse-line">{browseButton}</p>}
        </>
      )}
      <p className="find__foot">
        {browsing ? "Esc to go back to the search" : "↑↓ to move · Enter to open · Esc to close"}
      </p>
    </Modal>
  );
}
