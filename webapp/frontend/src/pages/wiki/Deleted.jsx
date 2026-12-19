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

  const load = useAsync(() => fetchLoreTrash(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const handleRestore = async (entry) => {
    setRestoring(entry.id);
    setRestoreError(null);
    try {
      await undeleteLoreEntry(campaignId, entry.id);
      run();
    } catch (e) {
      setRestoreError(e.message);
    } finally {
      setRestoring(null);
    }
  };

  return (
    <Doc className="qb qb-wiki" label={WIKI} title="Deleted articles">
      {restoreError && (
        <Banner kind="warn" title="Quest Board couldn’t put that page back">
          {restoreError}
        </Banner>
      )}
      {load.status === "idle" || load.busy ? (
        <Busy>Loading…</Busy>
      ) : load.failed ? (
        <Banner kind="warn" title="Quest Board couldn’t load deleted articles" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing has been lost.
        </Banner>
      ) : (load.result ?? []).length === 0 ? (
        <p className="muted">Nothing is waiting to be purged.</p>
      ) : (
        <List>
          {load.result.map((entry) => (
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
                <Button size="sm" onClick={() => handleRestore(entry)} busy={restoring === entry.id}>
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
