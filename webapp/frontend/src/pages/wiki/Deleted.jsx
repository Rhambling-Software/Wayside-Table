/**
 * Deleted — trashed pages, when each goes for good, and putting one back
 * (WIKI-18, lane 8 PR P2, #734, API-005/API-006). GM only, and not in the
 * Contents (§2.1 of the survey) — reached from a delete's Undo banner, from
 * Recent changes' Deleted rows, and (once Wiki health exists, P4) its foot.
 *
 * The countdown is the server's own (`retention.trash_purge_at`), the same
 * one the purge job reads, so what a GM is shown and what actually happens
 * cannot drift apart.
 */

import { useEffect, useState } from "react";
import { useParams } from "react-router";
import { Banner, Busy, Button, Doc, List, useAsync } from "../../ui/index.js";
import { fetchLoreTrash, undeleteLoreEntry } from "../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { rowPlace } from "../../utils/focusSoon.js";

const NOTHING_LEFT = "deleted-none";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

// A fixed "<day> <month>" rather than `toLocaleDateString`, whose day/month
// order follows the reader's locale and would make this text environment-
// dependent for no reason — the drawing's own wording is "19 October".
function purgeText(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

export default function Deleted() {
  const { id: campaignId } = useParams();
  const [restoring, setRestoring] = useState(null);
  const [restoreError, setRestoreError] = useState(null);

  // Pages put back since the list last arrived, so a list that could not be
  // read again doesn't offer them a second time.
  const [back, setBack] = useState([]);

  // The list stays while it is read again, so the reader's place does too.
  const load = useAsync(() => fetchLoreTrash(campaignId), { keep: true });
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const waiting = (load.result ?? []).filter((e) => load.status === "done" || !back.includes(e.id));

  const handleRestore = async (entry, button) => {
    const moveOn = rowPlace(button, NOTHING_LEFT);
    setRestoring(entry.id);
    setRestoreError(null);
    try {
      await undeleteLoreEntry(campaignId, entry.id);
      setBack((ids) => [...ids, entry.id]);
      await run();
      moveOn();
    } catch (e) {
      setRestoreError(e.message);
    } finally {
      setRestoring(null);
    }
  };

  return (
    <Doc className="qb qb-wiki" label={WIKI} title="Deleted articles">
      {restoreError && (
        <Banner kind="warn" title="Wayside Table couldn’t put that page back">
          {restoreError}
        </Banner>
      )}
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load deleted articles" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing has been lost.
        </Banner>
      )}
      {!load.result ? (
        !load.failed && <Busy>Loading…</Busy>
      ) : waiting.length === 0 ? (
        <p className="muted" id={NOTHING_LEFT} tabIndex={-1}>Nothing is waiting to be purged.</p>
      ) : (
        <List>
          {waiting.map((entry) => (
            <li key={entry.id}>
              <div className="list__main">
                <div className="list__title">{entry.title}</div>
                <div className="list__sub">
                  {ENTRY_TYPE_LABELS[entry.entry_type] ?? entry.entry_type}
                  {entry.purge_at && (
                    <>
                      {" · gone for good on "}
                      <b>{purgeText(entry.purge_at)}</b>
                    </>
                  )}
                </div>
              </div>
              <span className="list__end">
                <Button
                  size="sm"
                  data-rowact="restore"
                  onClick={(e) => handleRestore(entry, e.currentTarget)}
                  busy={restoring === entry.id}
                >
                  Put it back
                </Button>
              </span>
            </li>
          ))}
        </List>
      )}
    </Doc>
  );
}
