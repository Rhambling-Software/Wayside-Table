/**
 * The party ledger and Foundry (#1464, D373, D374).
 *
 * `SuggestedUpdates`: what Foundry shows that the party ledger doesn't, for
 * the GM to decide. On the campaign's Foundry page (every character) and on a
 * character's sheet (`entryId`, that character only). GM only: the server
 * refuses anyone else, and the callers render it only for a GM. Nothing shows
 * when there is nothing to decide.
 *
 * `LedgerItems`: the party ledger's lines a character holds, on their sheet.
 * Read from the ledger every time; they are edited there, never here.
 *
 * Proposed wording (Wording Review): one place, so a change is a one-line swap.
 */

import { useEffect, useRef, useState } from "react";
import { Button, InlineError, List, ListRow, Section, useAsync } from "../ui/index.js";
import { focusSoon } from "../utils/focusSoon.js";
import { plainError } from "../utils/plainError.js";
import {
  acceptFoundrySuggestion,
  dismissFoundrySuggestion,
  fetchFoundrySuggestions,
  fetchPageFoundrySuggestions,
  fetchPageLedgerItems,
} from "../api/foundry.js";

export const SAYS = {
  title: "Suggested updates",
  count: (qty) => (qty > 1 ? ` ×${qty}` : ""),
  gained: (s) => `${s.character_name ?? "A character"} picked up ${s.name}${SAYS.count(s.qty)} in Foundry.`,
  removed: (s) => `Foundry no longer has the ledger’s ${s.name}${s.character_name ? ` (${s.character_name})` : ""}.`,
  moved: (s) =>
    `${s.name} moved ${s.from_character_name ? `from ${s.from_character_name} ` : ""}to ${s.character_name ?? "another character"} in Foundry.`,
  add: "Add to the ledger",
  notTreasure: "Mark as not treasure",
  remove: "Remove from the ledger",
  pool: "Give to the party",
  move: "Move on the ledger",
  leave: "Leave it",
  left: (n) => (n > 0 ? `Done. ${n} left to decide.` : "Done. Nothing left to decide."),
  problem: (text) => `Foundry didn’t take the last ledger change: ${text}`,
  failed: "Wayside Table couldn’t do that. Try again in a moment.",
  ledgerTitle: "From the party ledger",
  ledgerNote: "Edited on the party ledger",
};

function actionsFor(kind) {
  if (kind === "gained") return [["add", SAYS.add, "primary"], ["dismiss", SAYS.notTreasure, "ghost"]];
  if (kind === "removed") return [["remove", SAYS.remove, "primary"], ["pool", SAYS.pool, "default"], ["dismiss", SAYS.leave, "ghost"]];
  return [["move", SAYS.move, "primary"], ["dismiss", SAYS.leave, "ghost"]];
}

export function SuggestedUpdates({ campaignId, entryId = null, onChanged }) {
  const [rows, setRows] = useState([]);
  const [problem, setProblem] = useState(null);
  const [said, setSaid] = useState("");
  // The read failed, and how many times it has been asked for again.
  const [unread, setUnread] = useState(false);
  const [asked, setAsked] = useState(0);
  const box = useRef(null);

  useEffect(() => {
    let gone = false;
    Promise.resolve()
      .then(async () =>
        entryId
          ? fetchPageFoundrySuggestions(campaignId, entryId)
          : { suggestions: await fetchFoundrySuggestions(campaignId), problem: null },
      )
      .then((out) => {
        if (gone) return;
        setRows(out?.suggestions ?? []);
        setSaid("");
        setProblem(out?.problem ?? null);
        setUnread(false);
      })
      .catch((e) => {
        if (gone) return;
        setRows([]);
        // A refusal is a page or a reader with none; anything else is a fault.
        setUnread(!(e?.status >= 400 && e.status < 500));
      });
    return () => {
      gone = true;
    };
  }, [campaignId, entryId, asked]);

  const decide = useAsync(async (id, action) => {
    if (action === "dismiss") await dismissFoundrySuggestion(campaignId, id);
    else await acceptFoundrySuggestion(campaignId, id, action === "add" || action === "move" ? null : action);
    // The row goes with the button that was pressed, so the next row's first
    // button takes the focus, or the section after the last one (#1686).
    const at = rows.findIndex((r) => r.id === id);
    const left = rows.filter((r) => r.id !== id);
    setRows(left);
    setSaid(SAYS.left(left.length));
    focusSoon(() => {
      const items = box.current?.querySelectorAll(".sugg__list > li") ?? [];
      return items[Math.min(at, items.length - 1)]?.querySelector("button") ?? box.current;
    });
    onChanged?.();
  });

  if (rows.length === 0 && !problem && !said && !unread) return null;
  return (
    <Section title={SAYS.title} className="sugg" ref={box} tabIndex={-1}>
      {unread && (
        <InlineError onRetry={() => setAsked((n) => n + 1)}>Wayside Table couldn’t load the suggested updates.</InlineError>
      )}
      {problem && <p className="muted sugg__problem">{SAYS.problem(problem)}</p>}
      {rows.length > 0 && (
        <List className="sugg__list">
          {rows.map((s) => (
            <ListRow
              key={s.id}
              title={SAYS[s.kind]?.(s) ?? s.name}
              end={
                <span className="row-wrap">
                  {actionsFor(s.kind).map(([action, label, variant]) => (
                    <Button
                      key={action}
                      size="sm"
                      variant={variant}
                      aria-disabled={decide.busy || undefined}
                      onClick={() => !decide.busy && decide.run(s.id, action)}
                    >
                      {label}
                    </Button>
                  ))}
                </span>
              }
            />
          ))}
        </List>
      )}
      <p role="status" className={said && rows.length === 0 ? "muted" : "sr-only"}>
        {said}
      </p>
      {decide.failed && <InlineError>{plainError(decide.error, SAYS.failed)}</InlineError>}
    </Section>
  );
}

export function LedgerItems({ campaignId, entryId }) {
  const [items, setItems] = useState([]);
  useEffect(() => {
    let gone = false;
    fetchPageLedgerItems(campaignId, entryId)
      .then((list) => !gone && setItems(Array.isArray(list) ? list : []))
      .catch(() => !gone && setItems([]));
    return () => {
      gone = true;
    };
  }, [campaignId, entryId]);
  if (items.length === 0) return null;
  return (
    <Section title={SAYS.ledgerTitle} className="ledger-items">
      <List>
        {items.map((it) => (
          <ListRow key={it.id} title={`${it.name}${SAYS.count(it.qty)}`} />
        ))}
      </List>
      <p className="faint">{SAYS.ledgerNote}</p>
    </Section>
  );
}
