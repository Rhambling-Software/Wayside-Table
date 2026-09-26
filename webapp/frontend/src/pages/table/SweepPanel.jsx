/**
 * The end-of-session sweep (#247), carried over from the old shelf page so
 * "End of session…" keeps working in Table mode. TABLE-5's redraw — its
 * words, outcomes and phone layout — is lane 5's PR 6; this is today's
 * behaviour on the kit's dialog.
 *
 * A triage pass over tonight's cards: promote one to the wiki (an AI clean-up
 * draft the GM reviews later), carry it forward (pin), or discard it. The
 * rows are taken when it opens, so a discarded or promoted card keeps its row
 * and shows what happened to it. A promote refused because the entry already
 * has an open draft now says which entry (lane 5), so the row can open it.
 */

import { useState } from "react";
import { Button, Modal } from "../../ui/index.js";
import { deleteShelfCard, pinShelfCard, promoteShelfCard } from "../../api/shelf.js";
import { displayTitle, kindOf } from "./cardKinds.js";

export function SweepPanel({ cards, sessionId, campaignId, routed, setCards, onFailed, onClose }) {
  const [rows] = useState(() => cards);
  const [status, setStatus] = useState({});

  const patch = (id, next) => setStatus((prev) => ({ ...prev, [id]: { ...prev[id], ...next } }));

  const run = (card, what) => async () => {
    patch(card.id, { busy: true, error: null, entryId: null });
    try {
      if (what === "promote") {
        const { entry_id } = await promoteShelfCard(sessionId, card.id);
        patch(card.id, { busy: false, done: "promoted", entryId: entry_id });
      } else if (what === "carry") {
        const updated = await pinShelfCard(sessionId, card.id);
        setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
        patch(card.id, { busy: false, done: "carried" });
      } else {
        await deleteShelfCard(sessionId, card.id);
        setCards((prev) => prev.filter((c) => c.id !== card.id));
        patch(card.id, { busy: false, done: "discarded" });
      }
    } catch (e) {
      if (e?.status === 422) {
        patch(card.id, { busy: false, error: e.message, entryId: e.body?.entry_id ?? null });
      } else {
        patch(card.id, { busy: false, error: "That did not work. Nothing about the card changed — try again." });
        onFailed?.(e);
      }
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      className="modal--wide"
      title="End-of-session sweep"
      actions={
        <Button variant="primary" onClick={onClose}>
          Done
        </Button>
      }
    >
      <p className="faint">Tonight’s cards: keep one in the wiki, carry it to the next session, or let it go.</p>
      <ul className="shown__list">
        {rows.length === 0 && <li>Nothing on the shelf.</li>}
        {rows.map((card) => {
          const st = status[card.id] || {};
          const title = displayTitle(card);
          return (
            <li key={card.id}>
              <span>
                <b>{title}</b> <span className="faint">· {kindOf(card)}</span>
              </span>
              <span className="shown__act">
                {st.done === "promoted" ? (
                  <a className="linkish" {...routed(`/campaigns/${campaignId}/wiki/${st.entryId}/draft`)}>
                    Draft made — review it
                  </a>
                ) : st.done === "carried" ? (
                  <span className="faint">Carried ✓</span>
                ) : st.done === "discarded" ? (
                  <span className="faint">Let go ✓</span>
                ) : (
                  <span className="row-wrap">
                    <Button size="sm" busy={st.busy} onClick={run(card, "promote")}>
                      Promote to wiki
                    </Button>
                    <Button size="sm" disabled={st.busy} onClick={run(card, "carry")}>
                      Carry forward
                    </Button>
                    <Button size="sm" disabled={st.busy} onClick={run(card, "discard")}>
                      Discard
                    </Button>
                  </span>
                )}
              </span>
              {st.error && (
                <span className="faint" role="alert">
                  {st.error}{" "}
                  {st.entryId && (
                    <a className="linkish" {...routed(`/campaigns/${campaignId}/wiki/${st.entryId}/draft`)}>
                      Open it
                    </a>
                  )}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </Modal>
  );
}
