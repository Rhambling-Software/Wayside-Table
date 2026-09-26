/**
 * The GM's table (TABLE-1; lane 5, #731; the drawing's `tableGM`).
 *
 * What a GM keeps open through the evening, ported from the old shelf page
 * (`/sessions/:id/shelf`, which now brings you here) into Table mode's own
 * frame. Top to bottom: Previously on, the stage, the shelf's head, the scene
 * bar, and the board; beside them, what is shown to the table.
 *
 * **Keys (D117, WCAG 2.1.4).** 1–9 put a card on stage, → ] and ← [ step
 * through the scene, Escape clears the stage — and they are heard **only
 * while focus is on the stage or the board**, which is the success
 * criterion's on-focus exception: typing a number into a note never puts a
 * card on stage, and nothing listens on the window for a single key. Ctrl K
 * (Find) is not a single key and stays global.
 *
 * **Nothing destroys what is on screen.** Each section sits in a
 * `SectionBoundary`; a failed action is a banner with what to do next, and
 * the board stays as it was. Taking a card off the shelf is immediate, with an
 * Undo (D12) — the server keeps the card (a soft delete) and puts it back.
 *
 * **Refreshed on focus, with a slow poll behind it (TB-068, TB-069)**, so a
 * card added from Prep in another tab turns up. A card already on screen keeps
 * its local state — a drag in flight or a note being typed is never
 * overwritten — while new cards arrive and removed ones go.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Banner, Busy, Button, Icon, SectionBoundary, cx } from "../../ui/index.js";
import ShelfPalette from "../../components/ShelfPalette.jsx";
import { statFieldLabel } from "../../components/StatBlockEditor.jsx";
import {
  addShelfCard,
  copyShelfFrom,
  deleteShelfCard,
  fetchSessionReveals,
  fetchShelf,
  pinShelfCard,
  restoreShelfCard,
  revokeSessionReveal,
  unpinShelfCard,
  updateShelfCard,
} from "../../api/shelf.js";
import { createScene, fetchScenes } from "../../api/scenes.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { fetchGameSystemSchema } from "../../api/gameSystems.js";
import { sessionLabel } from "../../vocabulary.js";
import { Board } from "./Board.jsx";
import { ColdOpen } from "./ColdOpen.jsx";
import { RevealModal } from "./RevealModal.jsx";
import { EVERYTHING, SceneBar, UNFILED, matchesScene } from "./SceneBar.jsx";
import { AddCardMenu, ShelfHead } from "./ShelfHead.jsx";
import { ShownStrip } from "./ShownStrip.jsx";
import { Stage } from "./Stage.jsx";
import { SweepPanel } from "./SweepPanel.jsx";
import { TableBar } from "./TableBar.jsx";
import { TableFrame } from "./TableFrame.jsx";
import { CopyFromModal, KeysSheet, NoteModal } from "./TableDialogs.jsx";
import { displayTitle } from "./cardKinds.js";
import { GmPhone } from "./GmPhone.jsx";
import { RecordButton } from "./RecordButton.jsx";
import { usePhone } from "./usePhone.js";
import { nextSessionAfter } from "./SweepPanel.jsx";
import { hereLine, useRecording, useRecordingActions } from "../session/recording.js";
import { RecWord } from "../session/RecWord.jsx";

const REFRESH_MS = 20_000;
const TYPING = /^(INPUT|TEXTAREA|SELECT)$/;

/** Someone is typing, or a menu has the keys: the single keys are not ours. */
function notOurs(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return true;
  const el = e.target;
  if (!el) return false;
  if (TYPING.test(el.tagName) || el.isContentEditable) return true;
  return Boolean(el.closest?.("[role='menu'], dialog"));
}

export function GmTable({ session, routed, title, onSessionChanged }) {
  const sessionId = session.id;
  const campaignId = session.campaign_id;
  const name = sessionLabel(session);
  const [params] = useSearchParams();
  const phone = usePhone();

  // The recording, in the bar (TB-008, D35): its own stream, so the clock,
  // Stop and "4 of 5 here" (D120) are live; a start or stop under the page
  // moves the session on (D116), so it is read again.
  const rec = useRecording(sessionId, { onFlip: onSessionChanged });
  const recActions = useRecordingActions(sessionId, { onChanged: onSessionChanged });

  /* ── What the page knows ─────────────────────────────────────────────── */

  const [cards, setCards] = useState([]);
  const [shelf, setShelf] = useState("loading"); // loading | done | failed
  const [campaign, setCampaign] = useState(null);
  const [scenes, setScenes] = useState([]);
  const [others, setOthers] = useState([]);
  const [schema, setSchema] = useState(null);
  const [reveals, setReveals] = useState([]);
  const [revealsFailed, setRevealsFailed] = useState(false);

  /* ── What is on screen ───────────────────────────────────────────────── */

  const [spotlightId, setSpotlightId] = useState(null);
  const [active, setActive] = useState(EVERYTHING);
  const [dialog, setDialog] = useState(() => (params.get("sweep") === "1" ? { kind: "sweep" } : null));
  const [palette, setPalette] = useState(false);
  const [emptyMenu, setEmptyMenu] = useState(false);
  const [takingId, setTakingId] = useState(null);
  const [pinBusyId, setPinBusyId] = useState(null);
  // The one banner above the board: a card taken off (with Undo), or an
  // action that did not work (with what to do next).
  const [notice, setNotice] = useState(null);
  const [undoing, setUndoing] = useState(false);
  // A drag or a keyboard move whose position never reached the server (#377,
  // TB-023). The card is already where it was put, so the board looks saved.
  const [positionError, setPositionError] = useState(null);

  const cardsRef = useRef(cards);
  // Where each card sat in the shelf's order, for an undo to put it back.
  const cardsBefore = useRef(new Map());
  useEffect(() => {
    cardsRef.current = cards;
    cards.forEach((c, i) => cardsBefore.current.set(c.id, i));
  }, [cards]);

  /* ── Loading ─────────────────────────────────────────────────────────── */

  // The first read starts in "loading"; a retry says so itself (below), so
  // nothing here sets state before the answer comes back.
  const loadShelf = useCallback(() => {
    return fetchShelf(sessionId)
      .then((data) => {
        setCards(Array.isArray(data) ? data : []);
        setShelf("done");
      })
      .catch(() => setShelf("failed"));
  }, [sessionId]);

  useEffect(() => {
    loadShelf();
  }, [loadShelf]);

  const loadReveals = useCallback(
    () =>
      fetchSessionReveals(sessionId)
        .then((data) => {
          setReveals(Array.isArray(data) ? data : []);
          setRevealsFailed(false);
        })
        .catch(() => setRevealsFailed(true)),
    [sessionId],
  );

  useEffect(() => {
    loadReveals();
  }, [loadReveals]);

  const loadScenes = useCallback(
    () =>
      fetchScenes(campaignId, { sessionId })
        .then((list) => setScenes(Array.isArray(list) ? list : []))
        // Without the list the board still works: no bar, and every card
        // reads as Everything. The menu's scenes are missing until a retry.
        .catch(() => setScenes([])),
    [campaignId, sessionId],
  );

  useEffect(() => {
    loadScenes();
  }, [loadScenes]);

  // The campaign, for the reveal's targets (D36) and the stat block's labels;
  // the other sessions, for Copy from. Both optional: without the campaign
  // Discord is simply not offered, without the sessions Copy says why not.
  useEffect(() => {
    const ctrl = new AbortController();
    fetchCampaign(campaignId, { signal: ctrl.signal })
      .then(setCampaign)
      .catch(() => {});
    fetchSessions(campaignId)
      .then((list) => setOthers(Array.isArray(list) ? list.filter((s) => s.id !== sessionId) : []))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId, sessionId]);

  const systemId = campaign?.game_system_ref?.id ?? null;
  useEffect(() => {
    if (!systemId) return undefined;
    const ctrl = new AbortController();
    fetchGameSystemSchema(systemId, { signal: ctrl.signal })
      .then(setSchema)
      // No schema is "raw keys", which the card falls back to.
      .catch(() => {});
    return () => ctrl.abort();
  }, [systemId]);
  const statLabel = useCallback(
    (entryType, key) => (schema ? statFieldLabel(schema, entryType, key) : null),
    [schema],
  );

  // Reconcile with the server (TB-068, TB-069): on focus, on becoming visible,
  // and every 20 seconds.
  const refresh = useCallback(() => {
    fetchShelf(sessionId)
      .then((data) => {
        if (!Array.isArray(data)) return;
        setCards((prev) => {
          const byId = new Map(prev.map((c) => [c.id, c]));
          return data.map((sc) => byId.get(sc.id) ?? sc);
        });
        setShelf("done");
      })
      .catch(() => {});
    fetchSessionReveals(sessionId)
      .then((data) => {
        if (Array.isArray(data)) setReveals(data);
        setRevealsFailed(false);
      })
      .catch(() => {});
  }, [sessionId]);

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", onVisible);
    const id = setInterval(refresh, REFRESH_MS);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", onVisible);
      clearInterval(id);
    };
  }, [refresh]);

  /* ── What the board shows ────────────────────────────────────────────── */

  const liveIds = useMemo(() => new Set(scenes.map((s) => s.id)), [scenes]);
  // A scene that has gone (deleted elsewhere) is Everything again.
  const scene = active === EVERYTHING || active === UNFILED || liveIds.has(active) ? active : EVERYTHING;
  const visible = useMemo(() => cards.filter((c) => matchesScene(c, scene, liveIds)), [cards, scene, liveIds]);
  const shown = useMemo(() => new Set(visible.map((c) => c.id)), [visible]);
  const numbers = useMemo(() => new Map(visible.map((c, i) => [c.id, i + 1])), [visible]);
  const sceneName =
    scene === UNFILED ? "Unfiled" : scene ? (scenes.find((s) => s.id === scene)?.name ?? null) : null;

  const spotlight = spotlightId ? (cards.find((c) => c.id === spotlightId) ?? null) : null;
  const spotIndex = visible.findIndex((c) => c.id === spotlightId);

  const step = useCallback(
    (dir) => {
      if (!visible.length) return;
      const cur = visible.findIndex((c) => c.id === spotlightId);
      const next = ((cur < 0 ? 0 : cur) + dir + visible.length) % visible.length;
      setSpotlightId(visible[next].id);
    },
    [visible, spotlightId],
  );

  /* ── Keys ─────────────────────────────────────────────────────────────── */

  // Ctrl K is not a single key, and works anywhere (D117).
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        setPalette((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // The single keys, heard only on the stage and the board (2.1.4).
  const onPlayKey = (e) => {
    if (e.defaultPrevented || notOurs(e)) return;
    const k = e.key;
    if (/^[1-9]$/.test(k)) {
      const c = visible[Number(k) - 1];
      if (c) {
        e.preventDefault();
        setSpotlightId(c.id);
      }
    } else if (k === "Escape" && spotlightId) {
      e.preventDefault();
      setSpotlightId(null);
    } else if (spotlightId && (k === "ArrowRight" || k === "]")) {
      e.preventDefault();
      step(1);
    } else if (spotlightId && (k === "ArrowLeft" || k === "[")) {
      e.preventDefault();
      step(-1);
    }
  };

  /* ── Actions ──────────────────────────────────────────────────────────── */

  const failed = useCallback((what, retry) => {
    setNotice({
      kind: "warn",
      title: what,
      text: "Nothing else on the shelf changed.",
      retry,
    });
  }, []);

  const savePosition = useCallback(
    async (cardId) => {
      const card = cardsRef.current.find((c) => c.id === cardId);
      if (!card) {
        setPositionError(null);
        return;
      }
      try {
        await updateShelfCard(sessionId, cardId, { position: card.position });
        setPositionError((prev) => (prev?.cardId === cardId ? null : prev));
      } catch {
        setPositionError({ cardId });
      }
    },
    [sessionId],
  );

  async function saveNotes(card, notes) {
    if (notes === (card.tonight_notes || "")) return;
    try {
      const updated = await updateShelfCard(sessionId, card.id, { tonight_notes: notes });
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...updated, position: c.position } : c)));
    } catch {
      failed(`Your notes on ${displayTitle(card)} did not save`, () => saveNotes(card, notes));
    }
  }

  const togglePin = async (card) => {
    setPinBusyId(card.id);
    try {
      const updated = card.pinned ? await unpinShelfCard(sessionId, card.id) : await pinShelfCard(sessionId, card.id);
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...updated, position: c.position } : c)));
    } catch {
      failed(`${displayTitle(card)} was not ${card.pinned ? "unpinned" : "pinned"}`, () => togglePin(card));
    } finally {
      setPinBusyId(null);
    }
  };

  const file = async (card, sceneId) => {
    try {
      const updated = await updateShelfCard(sessionId, card.id, { scene_id: sceneId });
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...updated, position: c.position } : c)));
    } catch {
      failed(`${displayTitle(card)} was not filed`, () => file(card, sceneId));
    }
  };

  /** Make a scene from a card's menu and file the card in it; a string is what went wrong. */
  const newScene = async (card, sceneNameTyped) => {
    let made;
    try {
      made = await createScene(campaignId, { name: sceneNameTyped });
    } catch (e) {
      // The name is taken: file into the scene that has it (PR 1's 409).
      if (e?.status === 409 && e.body?.scene) made = e.body.scene;
      else if (e?.status === 422) return e.message;
      else return "The scene was not made. Try again.";
    }
    setScenes((prev) => (prev.some((s) => s.id === made.id) ? prev : [...prev, made]));
    await file(card, made.id);
    return null;
  };

  const remove = async (card) => {
    if (spotlightId === card.id) setSpotlightId(null);
    try {
      await deleteShelfCard(sessionId, card.id);
    } catch {
      failed(`${displayTitle(card)} is still on the shelf`, () => remove(card));
      return;
    }
    setCards((prev) => prev.filter((c) => c.id !== card.id));
    setNotice({ kind: "quiet", title: `${displayTitle(card)} is off the shelf`, undo: card });
  };

  const undo = async (card) => {
    setUndoing(true);
    try {
      const back = await restoreShelfCard(sessionId, card.id);
      setCards((prev) => {
        if (prev.some((c) => c.id === back.id)) return prev;
        // Back where it was in the shelf's order, so its cascade spot and its
        // number are its own again.
        const at = cardsBefore.current.get(card.id) ?? prev.length;
        const next = [...prev];
        next.splice(Math.min(at, next.length), 0, back);
        return next;
      });
      setNotice(null);
    } catch {
      setNotice({
        kind: "warn",
        title: `${displayTitle(card)} did not come back`,
        text: "It is still off the shelf.",
        retry: () => undo(card),
      });
    } finally {
      setUndoing(false);
    }
  };
  const onRevealed = useCallback((card, reveal) => {
    setCards((prev) =>
      prev.map((c) => (c.id === card.id ? { ...c, player_text: reveal.player_text, revealed: true } : c)),
    );
    setReveals((prev) => [reveal, ...prev.filter((r) => r.id !== reveal.id)]);
  }, []);

  const takeBack = async (reveal) => {
    setTakingId(reveal.id);
    try {
      await revokeSessionReveal(sessionId, reveal.id);
      setReveals((prev) => {
        const left = prev.filter((r) => r.id !== reveal.id);
        // A card can have been shown more than once; it is hidden again only
        // when none of its reveals is still up.
        if (reveal.shelf_card_id && !left.some((r) => r.shelf_card_id === reveal.shelf_card_id)) {
          setCards((cs) => cs.map((c) => (c.id === reveal.shelf_card_id ? { ...c, revealed: false } : c)));
        }
        return left;
      });
    } catch {
      failed(`${reveal.title} is still up on the table`, () => takeBack(reveal));
    } finally {
      setTakingId(null);
    }
  };

  const addNote = async ({ title: noteTitle, text }) => {
    try {
      const card = await addShelfCard(sessionId, {
        card_kind: "note",
        ...(noteTitle ? { title: noteTitle } : {}),
        ...(text ? { text } : {}),
        ...(scene && scene !== UNFILED ? { scene_id: scene } : {}),
      });
      setCards((prev) => [...prev, card]);
      return null;
    } catch (e) {
      return e?.status === 422 ? e.message : "The note was not added. What you wrote is still here — try again.";
    }
  };

  const copyFrom = async (sourceId) => {
    try {
      const merged = await copyShelfFrom(sessionId, sourceId);
      setCards(Array.isArray(merged) ? merged : []);
      return null;
    } catch (e) {
      return e?.status === 422 ? e.message : "Nothing was copied. Try again.";
    }
  };

  /* ── Drawing it ───────────────────────────────────────────────────────── */

  const onTable = cards.filter((c) => c.revealed).length;
  const cardIds = useMemo(() => new Set(cards.map((c) => c.id)), [cards]);
  const aside = revealsFailed || reveals.length > 0;
  const positionCard = positionError ? cards.find((c) => c.id === positionError.cardId) : null;
  const writeNote = () => setDialog({ kind: "note" });
  const find = () => setPalette(true);

  let body;
  if (shelf === "loading" && !cards.length) {
    body = (
      <div className="fb fb--state">
        <Busy>Loading the shelf…</Busy>
      </div>
    );
  } else if (shelf === "failed" && !cards.length) {
    body = (
      <div className="fb fb--state">
        <Banner
          kind="warn"
          title="The shelf would not load"
          actions={
            <Button
              size="sm"
              onClick={() => {
                setShelf("loading");
                loadShelf();
              }}
            >
              Try again
            </Button>
          }
        >
          Nothing on it has been lost.
        </Banner>
      </div>
    );
  } else if (!cards.length) {
    body = (
      <div className="fb fb--state">
        <div className="fb__empty">
          <b>Nothing on the shelf for {name}.</b>
          <span>Cards come from Prep and the wiki (“Add to the shelf”), or from Find.</span>
          <div className="row-wrap">
            <Button
              size="sm"
              onClick={() => setDialog({ kind: "copy" })}
              why={others.length ? undefined : "There is no other session in this campaign to copy from."}
            >
              Copy from another session…
            </Button>
            <AddCardMenu
              variant="ghost"
              open={emptyMenu}
              onOpen={() => setEmptyMenu(true)}
              onClose={() => setEmptyMenu(false)}
              onFind={find}
              onWrite={writeNote}
            />
          </div>
        </div>
      </div>
    );
  } else if (!visible.length) {
    body = (
      <div className="fb fb--state">
        <div className="fb__empty">
          <b>Nothing in {sceneName} yet.</b>
          <div className="row-wrap">
            <AddCardMenu
              label="Add a card to it"
              open={emptyMenu}
              onOpen={() => setEmptyMenu(true)}
              onClose={() => setEmptyMenu(false)}
              onFind={find}
              onWrite={writeNote}
            />
          </div>
        </div>
      </div>
    );
  } else {
    body = (
      // The single keys, heard from whatever on the board has focus (D117).
      // eslint-disable-next-line jsx-a11y/no-static-element-interactions
      <div className="tm__play" onKeyDown={onPlayKey}>
        <Board
          cards={cards}
          shown={shown}
          numbers={numbers}
          spotlightId={spotlightId}
          sessionId={sessionId}
          scenes={scenes}
          statLabel={statLabel}
          pinBusyId={pinBusyId}
          setCards={setCards}
          onSavePosition={savePosition}
          onSpotlight={setSpotlightId}
          onReveal={(card) => setDialog({ kind: "reveal", card })}
          onTogglePin={togglePin}
          onFile={file}
          onNewScene={newScene}
          onRemove={remove}
          onSaveNotes={saveNotes}
        />
      </div>
    );
  }

  const recordButton = (props) => (
    <RecordButton rec={rec} session={session} campaign={campaign} actions={recActions} {...props} />
  );

  const bar = (
    <TableBar
      gm
      sessionId={sessionId}
      name={name}
      sub={hereLine(rec.here)}
      status={<RecWord rec={rec} />}
      record={recordButton()}
      routed={routed}
      onFind={find}
      onSweep={() => setDialog({ kind: "sweep" })}
      onKeys={() => setDialog({ kind: "keys" })}
    />
  );

  // A start or stop that did not work, above whatever the face is (SE-039).
  const recProblem = recActions.problem && (
    <Banner
      kind="warn"
      className="tm__recproblem"
      title={recActions.problem.title}
      actions={
        <>
          {recActions.problem.retry && (
            <Button size="sm" onClick={recActions.retry}>
              Try again
            </Button>
          )}
          <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={recActions.dismiss}>
            <Icon name="close" />
          </Button>
        </>
      }
    >
      {recActions.problem.text}
    </Banner>
  );

  const dialogs = (
    <>
      {dialog?.kind === "reveal" && (
        <RevealModal
          key={dialog.card.id}
          card={dialog.card}
          sessionId={sessionId}
          campaign={campaign}
          onRevealed={onRevealed}
          onFailed={(message) => setNotice({ kind: "warn", title: message, text: "Nothing was shown." })}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "sweep" && shelf === "done" && (
        <SweepPanel
          cards={cards}
          sessionId={sessionId}
          campaignId={campaignId}
          next={nextSessionAfter(session, others)}
          routed={routed}
          setCards={setCards}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  );

  // D34: on a phone, the four things a GM does without a desk.
  if (phone) {
    return (
      <TableFrame bar={bar} title={title}>
        {recProblem}
        {notice && !notice.undo && (
          <Banner kind={notice.kind} title={notice.title}>
            {notice.text}
          </Banner>
        )}
        <GmPhone
          name={name}
          cards={cards}
          shelf={shelf}
          onRetry={() => {
            setShelf("loading");
            loadShelf();
          }}
          spotlightId={spotlightId}
          onSpotlight={setSpotlightId}
          statLabel={statLabel}
          onReveal={(card) => setDialog({ kind: "reveal", card })}
          record={recordButton({ size: undefined, block: true })}
          onSweep={() => setDialog({ kind: "sweep" })}
        />
        {dialogs}
      </TableFrame>
    );
  }

  return (
    <TableFrame bar={bar} title={title}>
      {recProblem}
      <div className={cx("tm__grid", aside && "tm__grid--aside")}>
        <div>
          <SectionBoundary name="Previously on">
            <ColdOpen sessionId={sessionId} routed={routed} />
          </SectionBoundary>

          {positionError && (
            <Banner
              kind="warn"
              title={`Where you put ${positionCard ? displayTitle(positionCard) : "that card"} did not save`}
              actions={
                <Button size="sm" onClick={() => savePosition(positionError.cardId)}>
                  Try again
                </Button>
              }
            >
              It stays where you left it on this screen. Reloading before this saves would put it back.
            </Banner>
          )}

          <SectionBoundary name="The stage">
            {/* The single keys, heard from whatever inside has focus (D117). */}
            {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions */}
            <div className="tm__play" onKeyDown={onPlayKey}>
              <Stage
                card={spotlight}
                position={spotIndex + 1}
                total={visible.length}
                sceneName={sceneName}
                statLabel={statLabel}
                onPrev={() => step(-1)}
                onNext={() => step(1)}
                onClear={() => setSpotlightId(null)}
                onReveal={(card) => setDialog({ kind: "reveal", card })}
                onSaveNotes={saveNotes}
              />
            </div>
          </SectionBoundary>

          <SectionBoundary name="The shelf">
            <ShelfHead
              count={cards.length}
              shown={onTable}
              onFind={find}
              onWrite={writeNote}
              onCopy={() => setDialog({ kind: "copy" })}
              canCopy={others.length > 0}
            />
            {shelf !== "loading" && cards.length > 0 && (
              <SceneBar scenes={scenes} cards={cards} active={scene} onPick={setActive} />
            )}
            {notice && (
              <Banner
                kind={notice.kind}
                title={notice.title}
                actions={
                  notice.undo ? (
                    <Button size="sm" busy={undoing} onClick={() => undo(notice.undo)}>
                      Undo
                    </Button>
                  ) : (
                    <>
                      {notice.retry && (
                        <Button
                          size="sm"
                          onClick={() => {
                            const again = notice.retry;
                            setNotice(null);
                            again();
                          }}
                        >
                          Try again
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={() => setNotice(null)}>
                        <Icon name="close" />
                      </Button>
                    </>
                  )
                }
              >
                {notice.text}
              </Banner>
            )}
            {body}
          </SectionBoundary>
        </div>

        {aside && (
          <aside className="tm__aside" aria-label="Beside the table">
            <SectionBoundary name="What is shown">
              <ShownStrip
                reveals={reveals}
                cardIds={cardIds}
                takingId={takingId}
                failed={revealsFailed}
                onTakeBack={takeBack}
                onRetry={loadReveals}
              />
            </SectionBoundary>
          </aside>
        )}
      </div>

      {palette && (
        <ShelfPalette
          cards={cards}
          campaignId={campaignId}
          onPickCard={(id) => {
            // Find searches the whole shelf, so a hit can be in a scene that
            // is not on screen: show its scene, so the stage has its card.
            const picked = cards.find((c) => c.id === id);
            if (picked && !matchesScene(picked, scene, liveIds)) setActive(EVERYTHING);
            setSpotlightId(id);
          }}
          onClose={() => setPalette(false)}
        />
      )}

      {dialogs}
      {dialog?.kind === "note" && (
        <NoteModal sceneName={scene && scene !== UNFILED ? sceneName : null} onAdd={addNote} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "copy" && others.length > 0 && (
        <CopyFromModal sessions={others} onCopy={copyFrom} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "keys" && <KeysSheet onClose={() => setDialog(null)} />}
    </TableFrame>
  );
}
