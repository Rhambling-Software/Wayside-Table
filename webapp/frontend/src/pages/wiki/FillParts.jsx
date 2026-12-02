/**
 * FillParts — Fill it in's pieces in the editor's facts (#1328, D327, D328;
 * lane 6k "editor" and "bundle"): the die on a fact, the rolled mark, the
 * choice under a link fact, Roll the rest, and the list of pages a Save would
 * also make.
 *
 * Every string is in `WORDS`, once, so the Wording Review's answer is a
 * one-line swap each.
 */

import { useId, useState } from "react";
import { Button, InlineError } from "../../ui/index.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";

export const WORDS = {
  roll: (fact) => `Roll ${fact}`,
  rollLink: (fact) => `Roll ${fact}: a new page or one you have`,
  rolled: "Rolled, not saved yet",
  again: "Roll again",
  // The visible words are "Roll again"; the name must hold them (WCAG 2.5.3).
  againFor: (fact) => `Roll again, ${fact}`,
  newPage: (title) => `New: ${title}`,
  oneYouHave: "One you have…",
  rest: "Roll the rest",
  alsoMake: "This will also make",
  rowType: (type, fact) => `${type} · for ${fact}`,
  keep: "Keep",
  drop: "Drop",
  keepNamed: (title) => `Keep ${title}`,
  dropNamed: (title) => `Drop ${title}`,
  eachGets: "Each gets its own values rolled. Their own links stay empty until you fill them in.",
  discard: "Discard",
  discardNote: "Discard leaves nothing behind.",
  clash: (title) => `${title} is already a page.`,
  clashAgain: "Roll again",
  clashUse: "Use the one you have",
  saveMake: (n) => (n === 1 ? "Save, and make 1 page" : `Save, and make ${n} pages`),
};

/** A die, drawn inline (the drawing's own; no icon set has one). */
export function DieIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" strokeWidth="1.8">
      <rect x="3.5" y="3.5" width="17" height="17" rx="3.5" />
      <circle cx="8.5" cy="8.5" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="15.5" cy="15.5" r="1.3" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.3" fill="currentColor" stroke="none" />
    </svg>
  );
}

/** What sits beside a fact's value: the die on an empty rollable fact, Roll again on a rolled value. */
export function RowDice({ row, rollable, busy, onRoll }) {
  const fill = row._fill;
  if (fill && (fill.kind === "new" || fill.kind === "have") && !fill.dropped) return null; // the choice below has its own Roll again
  if (fill?.kind === "value") {
    return (
      <Button
        type="button"
        size="sm"
        variant="ghost"
        className="fill-again"
        aria-label={WORDS.againFor(row.label)}
        data-fill={`${row.id}:again`}
        disabled={busy}
        onClick={() => onRoll(row.id)}
      >
        {WORDS.again}
      </Button>
    );
  }
  if (!rollable || String(row.value ?? "").trim()) return null;
  return (
    <button
      type="button"
      className="die"
      aria-label={isLinkFact(row.label) ? WORDS.rollLink(row.label) : WORDS.roll(row.label)}
      data-fill={`${row.id}:die`}
      disabled={busy}
      onClick={() => onRoll(row.id)}
    >
      <DieIcon />
    </button>
  );
}

/** Whether a fact is another page (its roll answers with one), as far as the editor can tell before rolling. */
const LINK_LABELS = new Set([
  "home",
  "allegiances",
  "allegiance",
  "ruler",
  "leader",
  "notable places",
  "capital",
  "religion",
  "allies",
  "rivals",
  "inhabitants",
  "headquarters",
  "owner",
  "staff",
  "place",
  "involved",
  "made by",
  "author",
  "known to",
]);
export const isLinkFact = (label) => LINK_LABELS.has(String(label ?? "").trim().toLowerCase());

/** "Rolled, not saved yet", beside the Value label. */
export function RolledMark({ row }) {
  const fill = row._fill;
  if (!fill || fill.dropped || !String(row.value ?? "").trim()) return null;
  return <span className="fill-rolled">{WORDS.rolled}</span>;
}

/** Roll the rest, above the facts. */
export function RollRest({ busy, onClick }) {
  return (
    <Button type="button" size="sm" data-fill="rest" busy={busy} onClick={onClick}>
      <DieIcon /> {WORDS.rest}
    </Button>
  );
}

/**
 * Under a link fact that holds a rolled page: the new one, or one the campaign
 * has, and Roll again. `fill.existing` is the menu the roll answered with.
 */
export function LinkChoice({ row, busy, onNew, onAgain, onPick }) {
  const fill = row._fill;
  const [open, setOpen] = useState(false);
  const menuId = useId();
  if (!fill || (fill.kind !== "new" && fill.kind !== "have") || fill.dropped) return null;
  const existing = fill.existing ?? [];
  return (
    <li className="fill-choice" aria-label={WORDS.rollLink(row.label)}>
      <div className="fill-choice__opts">
        {fill.page && (
          <Button
            type="button"
            size="sm"
            aria-pressed={fill.kind === "new"}
            data-fill={`${row.id}:new`}
            onClick={() => onNew(row.id)}
          >
            {WORDS.newPage(fill.page.title)}
          </Button>
        )}
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-label={WORDS.againFor(row.label)}
          data-fill={`${row.id}:again`}
          disabled={busy}
          onClick={() => onAgain(row.id)}
        >
          {WORDS.again}
        </Button>
        {existing.length > 0 && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            aria-expanded={open}
            aria-controls={menuId}
            data-fill={`${row.id}:have`}
            onClick={() => setOpen((o) => !o)}
          >
            {WORDS.oneYouHave}
          </Button>
        )}
      </div>
      {open && existing.length > 0 && (
        <ul className="fill-choice__menu" id={menuId} aria-label={WORDS.oneYouHave}>
          {existing.map((p) => (
            <li key={p.id}>
              <button
                type="button"
                className="linkish"
                aria-pressed={fill.kind === "have" && row.related_entry_id === p.id}
                onClick={() => {
                  setOpen(false);
                  onPick(row.id, p);
                }}
              >
                {p.title}
              </button>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

/** "This will also make": each page a Save would make, with Keep or Drop. */
export function Bundle({ items, onKeep, onDrop, onAgain, onUse, onDiscard, busy }) {
  const head = useId();
  if (!items.length) return null;
  return (
    <div className="fill-bundle" role="group" aria-labelledby={head}>
      <h3 id={head} className="fill-bundle__h">
        {WORDS.alsoMake}
      </h3>
      <ul className="fill-bundle__list">
        {items.map((b) => {
          const title = b.page.title;
          return (
            <li key={b.rowId} className={b.dropped ? "is-dropped" : undefined}>
              <span className="fill-bundle__name">
                {title}
                {/* A rolled person's pronouns (#1376), as their page will show them. */}
                {b.page.pronouns && <span className="faint"> ({b.page.pronouns})</span>}
              </span>
              <span className="fill-bundle__type">
                {WORDS.rowType(ENTRY_TYPE_LABELS[b.page.entry_type] ?? b.page.entry_type, b.fact)}
              </span>
              <span className="fill-bundle__acts">
                <Button
                  type="button"
                  size="sm"
                  aria-pressed={!b.dropped}
                  aria-label={WORDS.keepNamed(title)}
                  data-fill={`${b.rowId}:keep`}
                  onClick={() => onKeep(b.rowId)}
                >
                  {WORDS.keep}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  aria-pressed={b.dropped}
                  aria-label={WORDS.dropNamed(title)}
                  onClick={() => onDrop(b.rowId)}
                >
                  {WORDS.drop}
                </Button>
              </span>
              {b.clash && !b.dropped && (
                <div className="fill-bundle__clash">
                  <InlineError>{WORDS.clash(b.clash.title)}</InlineError>
                  <Button
                    type="button"
                    size="sm"
                    aria-label={`${WORDS.clashAgain}, ${title}`}
                    disabled={busy}
                    onClick={() => onAgain(b.rowId)}
                  >
                    {WORDS.clashAgain}
                  </Button>
                  {b.clash.existing_id && (
                    <Button
                      type="button"
                      size="sm"
                      aria-label={`${WORDS.clashUse}, ${title}`}
                      onClick={() => onUse(b.rowId)}
                    >
                      {WORDS.clashUse}
                    </Button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <p className="fill-bundle__note">{WORDS.eachGets}</p>
      <div className="fill-bundle__discard">
        <Button type="button" size="sm" variant="ghost" onClick={onDiscard}>
          {WORDS.discard}
        </Button>
        <p className="fill-bundle__note">{WORDS.discardNote}</p>
      </div>
    </div>
  );
}
