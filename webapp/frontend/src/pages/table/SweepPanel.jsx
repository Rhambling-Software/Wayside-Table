/**
 * The end-of-session sweep (TABLE-5, TB-057 to TB-063, IS-322; the drawing's
 * `sweep`; #247).
 *
 * "What to keep from tonight": a decision for every card on the shelf — keep
 * it in the wiki (an AI clean-up draft the GM reviews later), bring it back
 * next time (a pin), or let it go. Each row settles on its own and keeps
 * showing what it became, because the rows are taken when the sweep opens: a
 * card let go or kept keeps its row.
 *
 * - **Keep in the wiki** says "Writing the draft…" while it works, then
 *   "Draft made — review it", which opens the draft.
 * - **Next time** says which session it rides to — "Carried to Session 15" —
 *   from the campaign's own list, or "the next session" when there is none yet.
 * - **Let it go** takes it off the shelf, with Undo (D12): the server keeps the
 *   card, so it can come back.
 * - **A refusal stays on its row** (TB-058) — a wiki page already by that name,
 *   an entry with a draft open — with what can still be done: open the page,
 *   or bring the card back next time instead.
 * - **Anything else is said once, at the top**, with Try again: it is the
 *   connection, not the card, and every card is still there.
 *
 * On a phone the rows stack and the buttons wrap as whole buttons (D34).
 */

import { useId, useState } from "react";
import { Banner, Button, Icon, Modal } from "../../ui/index.js";
import { deleteShelfCard, pinShelfCard, promoteShelfCard, restoreShelfCard } from "../../api/shelf.js";
import { sessionLabel } from "../../vocabulary.js";
import { focusIfLost } from "../../utils/focusSoon.js";
import { displayTitle, kindOf } from "./cardKinds.js";

const OVER = new Set(["completed", "cancelled"]);

/**
 * The session a carried card rides to: the next one by number that is still
 * to be played, or null if none has been made yet.
 */
export function nextSessionAfter(session, others) {
  if (!session || session.number == null || !Array.isArray(others)) return null;
  const later = others
    .filter((s) => s.number != null && s.number > session.number && !OVER.has(s.status))
    .sort((a, b) => a.number - b.number);
  return later[0] ?? null;
}

const FAILED = {
  promote: "Wayside Table couldn’t reach the wiki",
  carry: "Wayside Table couldn’t reach the shelf",
  discard: "Wayside Table couldn’t reach the shelf",
  undo: "Wayside Table couldn’t reach the shelf",
};

export function SweepPanel({ cards, sessionId, campaignId, next, routed, setCards, onClose }) {
  const [rows] = useState(() => cards);
  const [status, setStatus] = useState({});
  // The one failure that is not a card's: said once, at the top.
  const [pageError, setPageError] = useState(null);

  const patch = (id, change) => setStatus((prev) => ({ ...prev, [id]: { ...prev[id], ...change } }));
  const carriedTo = next ? sessionLabel(next) : "the next session";

  // A card's buttons go once it is dealt with: the keyboard stays on its row,
  // on the first thing there is to press, or on the row and what it now says.
  const uid = useId();
  const rowId = (id) => `${uid}-${id}`;
  const stay = (id) =>
    focusIfLost(() => {
      const row = document.getElementById(rowId(id));
      return row?.querySelector("a[href], button:not([disabled])") ?? row;
    });

  const run = async (card, what) => {
    await act(card, what);
    stay(card.id);
  };

  const act = async (card, what) => {
    patch(card.id, { busy: what, error: null, entryId: null });
    setPageError(null);
    try {
      if (what === "promote") {
        const { entry_id } = await promoteShelfCard(sessionId, card.id);
        patch(card.id, { busy: null, done: "promoted", entryId: entry_id });
      } else if (what === "carry") {
        const updated = await pinShelfCard(sessionId, card.id);
        setCards((prev) => prev.map((c) => (c.id === card.id ? { ...updated, position: c.position } : c)));
        patch(card.id, { busy: null, done: "carried" });
      } else if (what === "discard") {
        await deleteShelfCard(sessionId, card.id);
        setCards((prev) => prev.filter((c) => c.id !== card.id));
        patch(card.id, { busy: null, done: "discarded" });
      } else if (what === "undo") {
        const back = await restoreShelfCard(sessionId, card.id);
        setCards((prev) => (prev.some((c) => c.id === back.id) ? prev : [...prev, back]));
        patch(card.id, { busy: null, done: null });
      }
    } catch (e) {
      if (e?.status === 422) {
        patch(card.id, { busy: null, error: e.message, entryId: e.body?.entry_id ?? null });
      } else {
        patch(card.id, { busy: null });
        setPageError({ title: FAILED[what], retry: () => run(card, what) });
      }
    }
  };

  const draftLink = (entryId, label) => (
    <a className="linkish" {...routed(`/campaigns/${campaignId}/wiki/${entryId}/draft`)}>
      {label}
    </a>
  );

  return (
    <Modal open onClose={onClose} className="modal--wide sw" title={<><Icon name="prep" /> Sweep the shelf</>}>
      {/* The drawing's Done sits beside the heading: the first thing focus
          meets, and the way out that never changes anything. */}
      <Button variant="primary" size="sm" className="sw__done-btn" onClick={onClose}>
        Close
      </Button>

      {pageError && (
        <Banner
          kind="warn"
          title={pageError.title}
          actions={
            <Button size="sm" onClick={pageError.retry}>
              Try again
            </Button>
          }
        >
          Nothing was changed. The cards are all still here.
        </Banner>
      )}

      {rows.length === 0 ? (
        <p className="faint sw__lead">Nothing on the shelf tonight.</p>
      ) : (
        <>
          <p className="faint sw__lead">
            Every card you touched. Keep it in the wiki, carry it to the next session, or discard it.
          </p>
          <ul className="sw__list">
            {rows.map((card) => {
              const st = status[card.id] || {};
              const title = displayTitle(card);
              let acts;
              if (st.busy === "promote") {
                acts = (
                  <span className="sw__done faint" role="status">
                    <span className="spin" aria-hidden="true" /> Writing the draft…
                  </span>
                );
              } else if (st.done === "promoted") {
                acts = (
                  <span className="sw__done">
                    <Icon name="good" /> Wayside Table made a draft. {draftLink(st.entryId, "Review it")}
                  </span>
                );
              } else if (st.done === "carried") {
                acts = (
                  <span className="sw__done">
                    <Icon name="good" /> Carried to {carriedTo}
                  </span>
                );
              } else if (st.done === "discarded") {
                acts = (
                  <span className="sw__done">
                    <span className="faint">Discarded</span>
                    <Button size="sm" variant="ghost" busy={st.busy === "undo"} onClick={() => run(card, "undo")}>
                      Undo
                    </Button>
                  </span>
                );
              } else if (st.error) {
                acts = (
                  <>
                    <span className="sw__done sw__err" role="alert">
                      <Icon name="warning" />
                      <span>
                        {st.error}
                        {st.entryId && <> {draftLink(st.entryId, "Open it")}</>}
                      </span>
                    </span>
                    <Button size="sm" variant="ghost" busy={st.busy === "carry"} onClick={() => run(card, "carry")}>
                      Carry to the next session
                    </Button>
                  </>
                );
              } else {
                acts = (
                  <>
                    <Button size="sm" disabled={Boolean(st.busy)} onClick={() => run(card, "promote")}>
                      Keep in the wiki
                    </Button>
                    <Button size="sm" busy={st.busy === "carry"} disabled={Boolean(st.busy)} onClick={() => run(card, "carry")}>
                      Carry to the next session
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      busy={st.busy === "discard"}
                      disabled={Boolean(st.busy)}
                      onClick={() => run(card, "discard")}
                    >
                      Discard it
                    </Button>
                  </>
                );
              }
              return (
                <li key={card.id} id={rowId(card.id)} tabIndex={-1} className="sw__row">
                  <div className="sw__main">
                    <b>{title}</b>
                    <span className="faint">{kindOf(card)}</span>
                  </div>
                  <div className="sw__acts">{acts}</div>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Modal>
  );
}
