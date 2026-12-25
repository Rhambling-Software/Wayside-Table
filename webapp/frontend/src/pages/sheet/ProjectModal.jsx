/**
 * Make a block from a character (lane 11 PR 12, #737; IS-421; the drawing's
 * `projectModal`): one way, a copy. The GM's, from a character's sheet: a new
 * NPC page, the GMs' alone, whose creature block is worked out from the sheet
 * as it is now (route #18), with the title typed here (the character's name
 * to start with). The page opens once it is made.
 */

import { useState } from "react";
import { Button, Field, InlineError, Modal } from "../../ui/index.js";
import { projectSheet } from "../../api/sheets.js";
import { MAKE_THE_BLOCK } from "../../vocabulary.js";

/**
 * @param campaignId, sheetId  the character's sheet
 * @param name                 the character's name
 * @param summary              "level 6, AC 23, HP 68", what the block starts from
 * @param onMade(answer)       `{lore_entry_id, sheet_id}` of the new page
 */
export const TITLE_MAX = 200;

export function ProjectModal({ campaignId, sheetId, name, summary, onMade, onClose }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(null);
  const [title, setTitle] = useState(name ?? "");
  const blank = !title.trim();
  const make = async () => {
    if (blank) return;
    setBusy(true);
    setProblem(null);
    try {
      const answer = await projectSheet(campaignId, sheetId, title.trim());
      setBusy(false);
      onMade(answer);
    } catch (e) {
      setBusy(false);
      setProblem(e?.message || "Wayside Table couldn’t make the block. Try again.");
    }
  };
  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      title={`Make a block from ${name}`}
      actions={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} why={blank ? "Give the new page a title." : undefined} onClick={make}>
            {MAKE_THE_BLOCK}
          </Button>
        </>
      }
    >
      <p style={{ margin: 0 }}>
        A creature block in the system’s order, computed from {name}’s sheet as it is now
        {summary ? `: ${summary}` : ""}. It’s a copy: changing the sheet later doesn’t change the block.
      </p>
      <Field
        label="The new page’s title"
        required
        maxLength={TITLE_MAX}
        value={title}
        error={blank ? "A page needs a title." : undefined}
        onChange={(e) => setTitle(e.target.value)}
      />
      <p className="form__hint" style={{ marginTop: "var(--sp-2)" }}>
        Useful for a former player character who becomes the GM’s, or for a statted-out ally.
      </p>
      {problem && <InlineError>{problem}</InlineError>}
    </Modal>
  );
}
