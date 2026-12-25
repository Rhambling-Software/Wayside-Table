/**
 * "Make a sheet" (lane 11 PR 10, #737; contract §3.8 route #4, IS-426): on a
 * person's or a creature's page that has none. A GM may on any of them; a
 * player may on the page of the character they play. The server decides; this
 * only offers it to those it will not refuse, and says what it did when it
 * does.
 */

import { Button, InlineError, useAsync } from "../../ui/index.js";
import { createSheet } from "../../api/sheets.js";
import { MAKE_A_SHEET } from "../../vocabulary.js";

/** The page kinds that carry a sheet: a person is a character, the rest of the cast a creature. */
export const SHEET_KINDS = new Set(["player_character", "npc", "creature"]);

/** Whether this reader can make this page's sheet: a GM, or the one who plays the character. */
export function mayMakeSheet(entry, { isGm, members, userId }) {
  if (!entry || entry.sheet || !SHEET_KINDS.has(entry.entry_type)) return false;
  if (isGm) return true;
  if (entry.entry_type !== "player_character") return false;
  return (members ?? []).some(
    (m) =>
      m.user_id === userId &&
      ((m.characters ?? []).some((c) => c.lore_entry_id === entry.id) || m.character_lore_entry_id === entry.id),
  );
}

export function MakeSheetButton({ campaignId, entryId, onMade, size, variant = "default" }) {
  const make = useAsync(async () => {
    try {
      return await createSheet(campaignId, entryId, {});
    } catch (error) {
      // Somebody made it a moment ago: it is there to open, which is what was asked for.
      if (error?.status === 409) return null;
      throw error;
    }
  });
  const { run } = make;
  return (
    <span className="row-wrap cs__make">
      <Button
        variant={variant}
        size={size}
        busy={make.busy}
        onClick={async () => {
          const found = await run();
          if (found !== undefined) onMade?.(found);
        }}
      >
        {MAKE_A_SHEET}
      </Button>
      {make.failed && (
        <InlineError onRetry={make.retry}>{make.error?.message || "Wayside Table couldn’t make the sheet."}</InlineError>
      )}
    </span>
  );
}
