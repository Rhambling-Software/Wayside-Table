/**
 * The block on its page (lane 11 PR 12, #737; IS-419; the drawing's "Odile
 * Marsh, the block on her page"): for a creature's or an NPC's page with a
 * sheet, the block in the system's order under the page's lead.
 *
 * The GM gets the drawing's row — **Show the table…** (by field, IS-420),
 * **Edit the block** (its sheet), **Put on the shelf**, **Export…** — what the
 * block is made with, the legend, and every line marked for who reads it. A
 * player gets the lines the party was shown and nothing else; no lines, no
 * section.
 */

import { useState } from "react";
import { Link } from "react-router";
import { Button, Menu, MenuGroup, MenuItem, Modal } from "../../ui/index.js";
import AddToShelf from "../../components/AddToShelf.jsx";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { sheetExportUrl } from "../../api/sheets.js";
import {
  EDIT_THE_BLOCK,
  EXPORT_THE_SHEET,
  PUT_ON_THE_SHELF,
  QUEST_BOARD_JSON,
  SHOW_THE_TABLE,
  THE_BLOCK,
} from "../../vocabulary.js";
import { Block, Legend, isBlock } from "./Block.jsx";
import { RevealByField } from "./RevealByField.jsx";

/** Whether a page draws its block here: a creature's sheet with a projection to draw. */
export const hasPageBlock = (entry) => entry?.sheet?.entity_kind === "creature" && isBlock(entry?.stats);

function download(url) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function BlockSection({ campaignId, entry, isGm, sessions }) {
  const [fresh, setFresh] = useState({ for: null, stats: null });
  const [dialog, setDialog] = useState(null);
  const [exportOpen, setExportOpen] = useState(false);
  const stats = fresh.for === entry.id ? fresh.stats : entry.stats;
  if (!hasPageBlock({ ...entry, stats })) return null;
  const sheetId = entry.sheet.id;
  const title = entry.title;

  // Read the page again after a showing, without reloading the page around it.
  const reread = () =>
    fetchLoreEntry(campaignId, entry.id)
      .then((a) => setFresh({ for: entry.id, stats: a?.entry?.stats ?? null }))
      .catch(() => {});

  if (!isGm) {
    return (
      <section className="blk" aria-label={THE_BLOCK}>
        <Block stats={stats} title={title} />
      </section>
    );
  }

  return (
    <section className="blk" aria-label={THE_BLOCK}>
      <div className="blk__acts">
        <Button className="blk__primary" variant="primary" size="sm" aria-haspopup="dialog" onClick={() => setDialog("reveal")}>
          {SHOW_THE_TABLE}
        </Button>
        <Link className="btn btn--ghost btn--sm" to={`/campaigns/${campaignId}/wiki/${entry.id}/sheet`}>
          {EDIT_THE_BLOCK}
        </Link>
        <Button variant="ghost" size="sm" aria-haspopup="dialog" onClick={() => setDialog("shelf")}>
          {PUT_ON_THE_SHELF}
        </Button>
        <Menu
          open={exportOpen}
          onOpen={() => setExportOpen(true)}
          onClose={() => setExportOpen(false)}
          label="Export the block"
          trigger={({ ref, props }) => (
            <button type="button" ref={ref} className="btn btn--ghost btn--sm" {...props}>
              {EXPORT_THE_SHEET}
            </button>
          )}
        >
          <MenuGroup last>
            <MenuItem onSelect={() => download(sheetExportUrl(campaignId, sheetId))}>{QUEST_BOARD_JSON}</MenuItem>
          </MenuGroup>
        </Menu>
      </div>
      {stats.definition_name && (
        <p className="rem blk__def">
          Block: {stats.definition_name}, definition v{stats.definition_version}
        </p>
      )}
      <Legend />
      <Block stats={stats} gm title={title} />
      {dialog === "reveal" && (
        <RevealByField
          campaignId={campaignId}
          sheetId={sheetId}
          title={title}
          onDone={reread}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "shelf" && (
        <Modal
          open
          title={`Add ${title} to a shelf`}
          onClose={() => setDialog(null)}
          actions={<Button onClick={() => setDialog(null)}>Close</Button>}
        >
          <AddToShelf sessions={sessions} campaignId={campaignId} card={{ card_kind: "lore", lore_entry_id: entry.id }} />
        </Modal>
      )}
    </section>
  );
}
