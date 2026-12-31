/**
 * The GM's table (TABLE-1; lane 5, #731; the drawing's `tableGM`).
 *
 * What a GM keeps open through the evening, ported from the old shelf page
 * (`/sessions/:id/shelf`, which now brings you here) into Table mode's own
 * frame. Top to bottom: Previously on, the stage, the shelf's head, the scene
 * bar (with Scenes…, the campaign's scenes: make, rename, reorder, delete with
 * Undo), and the board — a canvas that scrolls within itself (D37), so on a
 * desktop the page never does; beside them, a wiki or rules entry opened from
 * Find (D53), what is shown to the table, and the quick note (IS-381, D112).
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
import { Banner, Busy, Button, Icon, SectionBoundary } from "../../ui/index.js";
import { statFieldLabel } from "../../wiki/statSchema.js";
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
import { createScene, deleteScene, fetchScenes, restoreScene } from "../../api/scenes.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { endBreak, fetchSessionScreens, showLinesOnScreen, startBreak, takeLinesDown } from "../../api/screens.js";
import { fetchGameSystemSchema } from "../../api/gameSystems.js";
import { sessionLabel } from "../../vocabulary.js";
import { Board } from "./Board.jsx";
import { ColdOpen } from "./ColdOpen.jsx";
import { Find } from "./Find.jsx";
import { Preview } from "./Preview.jsx";
import { RevealModal } from "./RevealModal.jsx";
import { ScreenModal } from "./ScreenModal.jsx";
import { TurnsPanel } from "./TurnsPanel.jsx";
import { QuickNote } from "./QuickNote.jsx";
import { EVERYTHING, SceneBar, UNFILED, matchesScene, sceneCounts, sceneToAddInto } from "./SceneBar.jsx";
import { ScenesPanel } from "./ScenesPanel.jsx";
import { SceneMapOffer, useSceneMapOffer } from "./SceneMapOffer.jsx";
import { viewSceneInFoundry } from "../../api/sceneMaps.js";
import { AddCardMenu, ShelfHead } from "./ShelfHead.jsx";
import { ShownStrip } from "./ShownStrip.jsx";
import { Stage } from "./Stage.jsx";
import { SweepPanel, nextSessionAfter } from "./SweepPanel.jsx";
import { TableBar } from "./TableBar.jsx";
import { TableFrame } from "./TableFrame.jsx";
import { CopyFromModal, KeysSheet, NoteModal } from "./TableDialogs.jsx";
import { displayTitle } from "./cardKinds.js";
import { GmPhone } from "./GmPhone.jsx";
import { TableHotContext } from "./CardHot.jsx";
import { RevealByField } from "../sheet/RevealByField.jsx";
import { isBlock } from "../sheet/Block.jsx";
import { RecordButton, STOP_WORDS } from "./RecordButton.jsx";
import { usePhone } from "./usePhone.js";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { RECORDABLE, hereLine, useRecording, useRecordingActions } from "../session/recording.js";
import { RecWord } from "../session/RecWord.jsx";
import { useMicRecording } from "../session/useMicRecording.js";
import { useRecorderStatus } from "../session/recorderContext.js";
import { WaitingCount, useWaitingCount } from "../safety/WaitingCount.jsx";

const REFRESH_MS = 20_000;

/** The live showings that make a card read as shown: of the card itself, or of
 * the page it is of, shown by its block from the page (D206). */
const showingsOf = (card, reveals) =>
  reveals.filter(
    (r) =>
      r.shelf_card_id === card.id ||
      (r.kind === "stat_block" && r.lore_entry_id && r.lore_entry_id === card.lore_entry_id),
  );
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
  const [params, setParams] = useSearchParams();
  const phone = usePhone();

  // The recording, in the bar (TB-008, D35): its own stream, so the clock,
  // Stop and "4 of 5 here" (D120) are live; a start or stop under the page
  // moves the session on (D116), so it is read again.
  const rec = useRecording(sessionId, { onFlip: onSessionChanged });
  const ai = useCampaignAi(session.campaign_id);
  const micOpen = useMicRecording(sessionId, !rec.isLive);
  // This device's own microphone keeps recording from here (#1726), and knows
  // before the server does.
  const recorder = useRecorderStatus();
  const micHere = recorder.sessionId === sessionId;
  const micOn = micOpen || (micHere && recorder.status === "recording");
  const [onBreak, setOnBreak] = useState(Boolean(session.break_started_at));
  const [breakBusy, setBreakBusy] = useState(false);
  // Recording again ends the break: the server says so to the screen (#1555).
  const [wasLive, setWasLive] = useState(rec.isLive);
  if (rec.isLive !== wasLive) {
    setWasLive(rec.isLive);
    if (rec.isLive) setOnBreak(false);
  }
  const recActions = useRecordingActions(sessionId, {
    onChanged: onSessionChanged,
    onPaused: () => setOnBreak(true),
  });

  /* ── What the page knows ─────────────────────────────────────────────── */

  const [shelfCards, setShelfCards] = useState([]);
  // Counts what this page itself does to the cards. A refresh asked for before
  // such a change would bring back the shelf from before it (#1659).
  const changes = useRef(0);
  const setCards = useCallback((next) => {
    changes.current += 1;
    setShelfCards(next);
  }, []);
  const [shelf, setShelf] = useState("loading"); // loading | done | failed
  const [campaign, setCampaign] = useState(null);
  const [scenes, setScenes] = useState([]);
  const [others, setOthers] = useState([]);
  const [schema, setSchema] = useState(null);
  const [reveals, setReveals] = useState([]);
  const [revealsFailed, setRevealsFailed] = useState(false);
  // A card reads as shown when any live showing names it: the card itself, or
  // the page it is of, shown by its block from the page (Show the table, D206)
  // — one answer for the card, the stage, the shelf's count and the Shown panel,
  // wherever the showing was made.
  const cards = useMemo(
    () =>
      shelfCards.map((c) => {
        const up = c.revealed || showingsOf(c, reveals).length > 0;
        return up === c.revealed ? c : { ...c, revealed: up };
      }),
    [shelfCards, reveals],
  );
  // How many wait in Table rules & safety (T4(a), lane 7): a number, polled.
  const waiting = useWaitingCount(campaignId);

  /* ── What is on screen ───────────────────────────────────────────────── */

  const [spotlightId, setSpotlightId] = useState(null);
  const [active, setActive] = useState(EVERYTHING);
  const [dialog, setDialog] = useState(() => (params.get("sweep") === "1" ? { kind: "sweep" } : null));
  const [palette, setPalette] = useState(false);
  // A wiki or rules hit from Find, opened beside the table (TB-078, D53):
  // { kind: "wiki" | "rule", id }.
  const [preview, setPreview] = useState(null);
  const [emptyMenu, setEmptyMenu] = useState(false);
  const [takingId, setTakingId] = useState(null);
  // A take-back on the phone's stage that did not work, for the card it was for.
  const [takeBackFailed, setTakeBackFailed] = useState(null);
  const [pinBusyId, setPinBusyId] = useState(null);
  // The one banner above the board: a card taken off (with Undo), or an
  // action that did not work (with what to do next).
  const [notice, setNotice] = useState(null);
  const [undoing, setUndoing] = useState(false);
  const [deletingSceneId, setDeletingSceneId] = useState(null);
  // The whole board (IS-327) is the board's own state; the shelf's head,
  // where its button is, is told whether it is showing.
  const [overview, setOverview] = useState(false);
  const boardApi = useRef(null);
  // Bumped by each refresh, so what reads on its own (the quick note's log)
  // refreshes with the shelf.
  const [refreshes, setRefreshes] = useState(0);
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

  // Turning the phone one way or the other swaps the face and nothing else:
  // the stage, the shelf and an open reveal or sweep are this component's
  // state and stay. What only the board's face has (Find, a note, Copy from,
  // Scenes, Keys) closes with it rather than waiting to reappear later (D272).
  const [wasPhone, setWasPhone] = useState(phone);
  if (phone !== wasPhone) {
    setWasPhone(phone);
    if (phone) {
      setPalette(false);
      setPreview(null);
      if (dialog && !["reveal", "revealBlock", "sweep", "screen", "turns"].includes(dialog.kind)) setDialog(null);
    }
  }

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
  }, [sessionId, setCards]);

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

  // The shared screens paired to this session (#1552). The reveal dialog
  // offers one only while there is one (D36). Without the list, none is
  // offered.
  const [screens, setScreens] = useState([]);
  // Lines and veils up on the paired screens (#1555). The session says when it
  // was last put up; after that this page knows what it did.
  const [linesUp, setLinesUp] = useState(Boolean(session.screen_lines_shown_at));
  const [linesBusy, setLinesBusy] = useState(false);
  const loadScreens = useCallback(
    () =>
      fetchSessionScreens(sessionId)
        .then((r) => setScreens(Array.isArray(r?.screens) ? r.screens : []))
        .catch(() => {}),
    [sessionId],
  );
  useEffect(() => {
    loadScreens();
  }, [loadScreens]);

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
  // Show the table: a card whose page has a block is shown by field (IS-420,
  // D206); any other card by the text the players see (TB-047).
  const openReveal = useCallback((card) => {
    const stats = card?.snapshot?.stats;
    if (card?.snapshot?.kind === "lore" && isBlock(stats) && stats.sheet_id) {
      setDialog({ kind: "revealBlock", sheetId: stats.sheet_id, title: displayTitle(card) });
    } else {
      setDialog({ kind: "reveal", card });
    }
  }, []);

  // The cards' hit points and conditions (IS-414, D207): the hand CardHot writes with.
  const hotHand = useMemo(
    () => ({
      campaignId,
      sessionId,
      onCardResources: (cardId, resources) =>
        setCards((prev) => prev.map((c) => (c.id === cardId ? { ...c, resources } : c))),
    }),
    [campaignId, sessionId, setCards],
  );

  const refresh = useCallback(() => {
    setRefreshes((n) => n + 1);
    const changesThen = changes.current;
    fetchShelf(sessionId)
      .then((data) => {
        if (!Array.isArray(data)) return;
        // Something here changed while it was on its way: the next refresh has both.
        if (changes.current !== changesThen) return;
        setShelfCards((prev) => {
          const byId = new Map(prev.map((c) => [c.id, c]));
          // Each card as the server has it (#1659), where this board has it: a
          // card must not move under the hand that is arranging it.
          return data.map((sc) => ({ ...sc, position: byId.get(sc.id)?.position ?? sc.position }));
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
    // A scene made, renamed or deleted in another tab (or by a co-GM). A
    // failed read keeps the bar as it is.
    fetchScenes(campaignId, { sessionId })
      .then((list) => {
        if (Array.isArray(list)) setScenes(list);
      })
      .catch(() => {});
  }, [sessionId, campaignId]);

  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", onVisible);
    const id = setInterval(() => document.visibilityState !== "hidden" && refresh(), REFRESH_MS);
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

  // Picking a scene in the bar. A paired scene also shows its map to the GM in
  // Foundry (#689, D383): a view on the GM's own client, never an activation, so
  // no player moves. Said once, quietly: with no world open it does nothing, and
  // a failure is not worth a banner (D20).
  const pickScene = useCallback(
    (key) => {
      setActive(key);
      if (scenes.some((s) => s.id === key && s.foundry_scene_id)) {
        viewSceneInFoundry(sessionId, key).catch(() => {});
      }
    },
    [scenes, sessionId],
  );
  // Foundry moved the players to a paired map: offered, never switched to.
  const mapOffer = useSceneMapOffer(sessionId);
  const offered =
    mapOffer.offer && mapOffer.offer.scene_id !== scene && liveIds.has(mapOffer.offer.scene_id)
      ? mapOffer.offer
      : null;
  // Where a card added now is filed (D130), whether a note written or a Find
  // result added from the preview: the scene being shown, else none.
  const addInto = sceneToAddInto(scene);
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

  // Ctrl K is not a single key, and works anywhere (D117) — on the desktop
  // face: the phone has no Find (D34), so it is not listened for there, and a
  // Find cannot sit waiting to appear when the window is widened.
  useEffect(() => {
    if (phone) return undefined;
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        setPalette((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [phone]);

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

  // What a write changed, and only that: two answers can arrive the other way
  // round, and the rest of the older one is out of date (#1733).
  const took = (updated, keys) =>
    setCards((prev) =>
      prev.map((c) => (c.id === updated.id ? { ...c, ...Object.fromEntries(keys.map((k) => [k, updated[k]])) } : c)),
    );

  // Each card's own notes, in the order this page saved them, and the save
  // still on its way. Typing can start again before a save lands, from text the
  // page then replaces itself, and that is not somebody else's change.
  const notesSaved = useRef(new Map());
  const notesSaving = useRef(new Map());

  /**
   * Save a card's notes. `card` is the card as it was when the typing began.
   * Resolves to the notes another GM has saved since, when theirs are kept.
   */
  function saveNotes(card, notes) {
    const before = notesSaving.current.get(card.id) ?? Promise.resolve();
    const saving = before.then(() => sendNotes(card, notes));
    notesSaving.current.set(card.id, saving);
    return saving;
  }

  async function sendNotes(card, notes) {
    const from = card.tonight_notes || "";
    let saved = notesSaved.current.get(card.id) ?? [];
    if (!saved.includes(from)) saved = [from];
    try {
      const updated = await updateShelfCard(sessionId, card.id, {
        tonight_notes: notes,
        tonight_notes_was: saved.at(-1),
      });
      notesSaved.current.set(card.id, [...saved, notes]);
      took(updated, ["tonight_notes"]);
    } catch (e) {
      const theirs = e?.status === 409 ? e.body?.card : null;
      if (!theirs) {
        failed(`Wayside Table couldn’t save your notes on ${displayTitle(card)}`, () => saveNotes(card, notes));
        return undefined;
      }
      setCards((prev) => prev.map((c) => (c.id === card.id ? { ...theirs, position: c.position } : c)));
      setNotice({
        kind: "warn",
        title: `Somebody else changed the notes on ${displayTitle(card)} while you were writing`,
        text: notes ? `The card shows theirs. You wrote: “${notes}”` : "The card shows theirs. You had cleared them.",
        retry: () => saveNotes(theirs, notes),
        retryLabel: "Save mine instead",
      });
      return theirs.tonight_notes || "";
    }
    return undefined;
  }

  const togglePin = async (card) => {
    setPinBusyId(card.id);
    try {
      const updated = card.pinned ? await unpinShelfCard(sessionId, card.id) : await pinShelfCard(sessionId, card.id);
      took(updated, ["pinned", "pin_origin_session_id"]);
    } catch {
      failed(`Wayside Table couldn’t ${card.pinned ? "unpin" : "pin"} ${displayTitle(card)}`, () => togglePin(card));
    } finally {
      setPinBusyId(null);
    }
  };

  const file = async (card, sceneId) => {
    try {
      const updated = await updateShelfCard(sessionId, card.id, { scene_id: sceneId });
      took(updated, ["scene_id"]);
    } catch {
      failed(`Wayside Table couldn’t file ${displayTitle(card)}`, () => file(card, sceneId));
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
      else return "Wayside Table couldn’t make the scene. Try again.";
    }
    setScenes((prev) => (prev.some((s) => s.id === made.id) ? prev : [...prev, made]));
    await file(card, made.id);
    return null;
  };

  /**
   * Delete a scene (IS-318): at once, with an Undo (D12). Its cards keep their
   * places and read as Unfiled — the server keeps what they were filed in, so
   * the undo files them back.
   */
  const removeScene = async (s) => {
    setDeletingSceneId(s.id);
    try {
      await deleteScene(campaignId, s.id);
    } catch {
      setNotice({
        kind: "warn",
        title: `Wayside Table couldn’t delete ${s.name}`,
        text: "It’s still there, with its cards in it.",
        retry: () => removeScene(s),
        scenes: true,
      });
      return;
    } finally {
      setDeletingSceneId(null);
    }
    const n = cardsRef.current.filter((c) => c.scene_id === s.id).length;
    setScenes((prev) => prev.filter((x) => x.id !== s.id));
    // The scene on show has gone: show where its cards went.
    if (scene === s.id) setActive(n ? UNFILED : EVERYTHING);
    setNotice({
      kind: "quiet",
      title: `${s.name} is deleted`,
      text: n === 1 ? "Its 1 card is in Unfiled." : n ? `Its ${n} cards are in Unfiled.` : null,
      undoScene: s,
      scenes: true,
    });
  };

  const undoRemoveScene = async (s) => {
    setUndoing(true);
    try {
      const back = await restoreScene(campaignId, s.id);
      setScenes((prev) => {
        if (prev.some((x) => x.id === back.id)) return prev;
        return [...prev, back].sort((a, b) => (a.sort ?? 0) - (b.sort ?? 0));
      });
      setNotice(null);
    } catch (e) {
      setNotice({
        kind: "warn",
        title: `Wayside Table couldn’t undo deleting ${s.name}`,
        text:
          e?.status === 409 && e.message
            ? `${e.message} Rename that one in Scenes…, then try again.`
            : "It’s still deleted, and its cards are still in Unfiled.",
        retry: () => undoRemoveScene(s),
        scenes: true,
      });
    } finally {
      setUndoing(false);
    }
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
        title: `Wayside Table couldn’t put ${displayTitle(card)} back on the shelf`,
        text: "It’s still off the shelf.",
        retry: () => undo(card),
      });
    } finally {
      setUndoing(false);
    }
  };
  const onRevealed = useCallback((card, reveal) => {
    setCards((prev) =>
      prev.map((c) => {
        if (c.id !== card.id) return c;
        // The card's default isn't the GM's own text, so it isn't kept as it.
        const wrote = reveal.player_text !== c.default_player_text;
        return { ...c, player_text: wrote ? reveal.player_text : null, revealed: true };
      }),
    );
    setReveals((prev) => [reveal, ...prev.filter((r) => r.id !== reveal.id)]);
  }, [setCards]);

  /** Takes one showing down; whether it went. The one call both faces use. */
  const revoke = async (reveal) => {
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
      return true;
    } catch {
      return false;
    } finally {
      setTakingId(null);
    }
  };

  const takeBack = async (reveal) => {
    if (!(await revoke(reveal))) {
      failed(`${reveal.title} is still shown to the table`, () => takeBack(reveal));
    }
  };

  // The phone's Take it back (D271): everything up for the card on stage —
  // its own showing and a stat block shown by field alike, as each row of the
  // desktop's list would — one after another, stopping at the first that fails.
  const takeCardBack = async (card, showings) => {
    setTakeBackFailed(null);
    for (const reveal of showings) {
      if (!(await revoke(reveal))) {
        setTakeBackFailed({ cardId: card.id });
        return;
      }
    }
  };

  // Where a card added now lands (#980): beside the last card on screen, never
  // on another. Null with no board to judge by (the phone), and the card is
  // then packed with the others nobody placed.
  const spotForNew = useCallback(() => boardApi.current?.spotForNew?.() ?? null, []);

  const addNote = async ({ title: noteTitle, text }) => {
    try {
      const position = spotForNew();
      const card = await addShelfCard(sessionId, {
        card_kind: "note",
        ...(noteTitle ? { title: noteTitle } : {}),
        ...(text ? { text } : {}),
        ...(addInto ? { scene_id: addInto } : {}),
        ...(position ? { position } : {}),
      });
      setCards((prev) => [...prev, card]);
      return null;
    } catch (e) {
      return e?.status === 422 ? e.message : "Wayside Table couldn’t add the note. What you wrote is still here. Try again.";
    }
  };

  const copyFrom = async (sourceId) => {
    try {
      const merged = await copyShelfFrom(sessionId, sourceId);
      setCards(Array.isArray(merged) ? merged : []);
      return null;
    } catch (e) {
      return e?.status === 422 ? e.message : "Wayside Table couldn’t copy the cards. Try again.";
    }
  };

  /* ── Drawing it ───────────────────────────────────────────────────────── */

  const onTable = cards.filter((c) => c.revealed).length;
  const cardIds = useMemo(() => new Set(cards.map((c) => c.id)), [cards]);
  // A shown card is named as the shelf names it ("Goblin 2", D318).
  const cardTitles = useMemo(() => new Map(cards.map((c) => [c.id, displayTitle(c)])), [cards]);
  // The quick note says whether its lines will be stamped: from the bar's
  // own recording stream, the one reading on the page.
  const recording = rec.isLive;
  const counts = useMemo(() => sceneCounts(scenes, cards), [scenes, cards]);
  const positionCard = positionError ? cards.find((c) => c.id === positionError.cardId) : null;
  const writeNote = () => setDialog({ kind: "note" });
  const find = () => setPalette(true);

  // A Find hit, on stage: it can be in a scene that is not on screen, so its
  // scene is shown too (Find and Preview's Spotlight both search or add
  // beyond the current filter).
  const pickOnStage = (id) => {
    const picked = cards.find((c) => c.id === id);
    if (picked && !matchesScene(picked, scene, liveIds)) setActive(EVERYTHING);
    setSpotlightId(id);
  };

  const onCardAdded = (added) => {
    setCards((prev) => (prev.some((c) => c.id === added.id) ? prev : [...prev, added]));
  };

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
          title="The shelf wouldn’t load"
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
          <span>Add cards from Prep, the wiki or Find.</span>
          <div className="row-wrap">
            <Button
              size="sm"
              onClick={() => setDialog({ kind: "copy" })}
              why={others.length ? undefined : "There’s no other session in this campaign to copy from."}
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
      <div className="tm__play tm__board" onKeyDown={onPlayKey}>
        <Board
          api={boardApi}
          onOverview={setOverview}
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
          onReveal={(card) => openReveal(card)}
          onTogglePin={togglePin}
          onFile={file}
          onNewScene={newScene}
          onRemove={remove}
          onSaveNotes={saveNotes}
        />
      </div>
    );
  }

  const toggleLines = async () => {
    setLinesBusy(true);
    try {
      if (linesUp) await takeLinesDown(sessionId);
      else await showLinesOnScreen(sessionId);
      setLinesUp(!linesUp);
    } catch (e) {
      setNotice({
        kind: "warn",
        title: linesUp ? "Wayside Table couldn’t take the lines and veils down" : "Wayside Table couldn’t show the lines and veils",
        text: e?.status === 409 ? "No screen is paired." : "Try again.",
      });
    }
    setLinesBusy(false);
  };
  const paired = screens.length > 0;

  // A break with nothing recording (#1555): only the paired screen says it.
  const toggleBreak = async () => {
    setBreakBusy(true);
    try {
      if (onBreak) await endBreak(sessionId);
      else await startBreak(sessionId);
      setOnBreak(!onBreak);
    } catch {
      setNotice({
        kind: "warn",
        title: onBreak ? "Wayside Table couldn’t end the break" : "Wayside Table couldn’t pause the table",
        text: "The shared screen hasn’t changed. Try again.",
      });
    }
    setBreakBusy(false);
  };
  const breakOffered = paired && !rec.isLive && RECORDABLE.has(session.status);

  const recordButton = ({ size = "sm", block = false } = {}) => (
    <>
      {!(micOn && !rec.isLive) && (
        <RecordButton rec={rec} session={session} campaign={campaign} ai={ai} actions={recActions} size={size} block={block} />
      )}
      {breakOffered && (
        <Button size={size} block={block} busy={breakBusy} onClick={toggleBreak}>
          {onBreak ? STOP_WORDS.resume : STOP_WORDS.pause}
        </Button>
      )}
    </>
  );

  const bar = (
    <TableBar
      gm
      sessionId={sessionId}
      name={name}
      sub={hereLine(rec.here)}
      status={ai.on || rec.isLive || micOn ? <RecWord rec={rec} mic={micOn} /> : null}
      record={recordButton()}
      routed={routed}
      onFind={find}
      onSweep={() => setDialog({ kind: "sweep" })}
      onKeys={() => setDialog({ kind: "keys" })}
      onScreen={() => setDialog({ kind: "screen" })}
      onTurns={() => setDialog({ kind: "turns" })}
      onLines={paired ? toggleLines : undefined}
      linesUp={linesUp}
      linesBusy={linesBusy}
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

  // The microphone's own trouble, which its panel would say if it were on screen.
  const recMic = micHere && (recorder.stopped || recorder.problem || recorder.muted) && (
    <Banner
      kind="warn"
      className="tm__recproblem"
      title={
        recorder.stopped
          ? "The recording on this device stopped"
          : !recorder.problem
            ? "The microphone is muted"
            : recorder.status === "recording"
              ? "The recording isn’t being saved"
              : "The end of the recording isn’t sent"
      }
      actions={
        <Button size="sm" {...routed(`/sessions/${sessionId}#recording`)}>
          Open the recording
        </Button>
      }
    >
      {recorder.problem
        ? "See what happened on the session page."
        : recorder.stopped
          ? "Record the rest from the session page."
          : "A phone call or another app may be using it. Nothing is heard until it’s free."}
    </Banner>
  );

  // Recording, but nobody at the table has been told (D171): the announcement
  // couldn't be posted anywhere, and the bot recorded anyway rather than refuse.
  const recUnannounced = rec.isLive && rec.unannounced && (
    <Banner kind="warn" className="tm__recproblem" title="Recording, but the bot couldn’t post the announcement">
      Tell the table it’s being recorded.
    </Banner>
  );

  // Closing the sweep (Done, or Escape) takes `?sweep=1` off the address, in
  // place: a reload would open it again otherwise, and so would Back (#1020).
  const closeSweep = () => {
    setDialog(null);
    if (!params.has("sweep")) return;
    const next = new URLSearchParams(params);
    next.delete("sweep");
    setParams(next, { replace: true });
  };

  const dialogs = (
    <>
      {dialog?.kind === "revealBlock" && (
        <RevealByField
          key={dialog.sheetId}
          campaignId={campaignId}
          sheetId={dialog.sheetId}
          title={dialog.title}
          onDone={() => {
            loadReveals();
            refresh();
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "reveal" && (
        <RevealModal
          key={dialog.card.id}
          card={dialog.card}
          sessionId={sessionId}
          campaign={campaign}
          screenPaired={screens.length > 0}
          onRevealed={onRevealed}
          onFailed={(message) => setNotice({ kind: "warn", title: message, text: "Nothing was shown." })}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "screen" && (
        <ScreenModal
          sessionId={sessionId}
          screens={screens}
          timeZone={session.campaign_timezone}
          onChanged={loadScreens}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "turns" && (
        <TurnsPanel sessionId={sessionId} cards={cards} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "sweep" && shelf === "done" && (
        <SweepPanel
          cards={cards}
          sessionId={sessionId}
          campaignId={campaignId}
          next={nextSessionAfter(session, others)}
          routed={routed}
          setCards={setCards}
          onClose={closeSweep}
        />
      )}
    </>
  );

  // D34: on a phone, the four things a GM does without a desk.
  if (phone) {
    return (
      <TableHotContext.Provider value={hotHand}>
      <TableFrame bar={bar} title={title}>
        {recProblem}
        {recUnannounced}
        {recMic}
        {notice && !notice.undo && !notice.undoScene && (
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
          onReveal={(card) => openReveal(card)}
          shownOf={(card) => showingsOf(card, reveals)}
          takingId={takingId}
          takeBackFailed={takeBackFailed}
          onTakeBack={takeCardBack}
          record={recordButton({ size: null, block: true })}
          onSweep={() => setDialog({ kind: "sweep" })}
          onScreen={() => setDialog({ kind: "screen" })}
          onTurns={() => setDialog({ kind: "turns" })}
          onLines={paired ? toggleLines : undefined}
          linesUp={linesUp}
          linesBusy={linesBusy}
          campaignId={campaignId}
          waitingCount={waiting}
        />
        {dialogs}
      </TableFrame>
      </TableHotContext.Provider>
    );
  }

  return (
    <TableHotContext.Provider value={hotHand}>
    <TableFrame bar={bar} title={title}>
      {recProblem}
      {recUnannounced}
      {recMic}
      <div className="tm__grid tm__grid--aside">
        <div className="tm__main">
          <SectionBoundary name="Previously on">
            <ColdOpen sessionId={sessionId} routed={routed} />
          </SectionBoundary>

          {positionError && (
            <Banner
              kind="warn"
              title={`Wayside Table couldn’t save where you put ${positionCard ? displayTitle(positionCard) : "that card"}`}
              actions={
                <Button size="sm" onClick={() => savePosition(positionError.cardId)}>
                  Try again
                </Button>
              }
            >
              It stays here for now. Reloading before it saves puts it back.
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
                onReveal={(card) => openReveal(card)}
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
              overview={overview}
              onWholeBoard={() => boardApi.current?.toggleOverview()}
            />
            {offered && (
              <SceneMapOffer
                offer={offered}
                onShow={() => {
                  setActive(offered.scene_id);
                  mapOffer.dismiss();
                }}
                onDismiss={mapOffer.dismiss}
              />
            )}
            {shelf !== "loading" && cards.length > 0 && (
              <SceneBar
                scenes={scenes}
                cards={cards}
                active={scene}
                onPick={pickScene}
                onManage={() => setDialog({ kind: "scenes" })}
              />
            )}
            {notice && (
              <Banner
                kind={notice.kind}
                title={notice.title}
                actions={
                  notice.undo || notice.undoScene ? (
                    <Button
                      size="sm"
                      busy={undoing}
                      onClick={() => (notice.undo ? undo(notice.undo) : undoRemoveScene(notice.undoScene))}
                    >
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
                          {notice.retryLabel ?? "Try again"}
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

        {/* The drawing's order (TABLE-1): the preview when one is open, what
            is shown to the table, then the quick note. */}
        <aside className="tm__aside" aria-label="Beside the table">
          {preview && (
            <SectionBoundary name="The preview">
              <Preview
                target={preview}
                cards={cards}
                campaignId={campaignId}
                sessionId={sessionId}
                sceneId={addInto}
                spotForNew={spotForNew}
                statLabel={statLabel}
                onAdded={onCardAdded}
                onStage={pickOnStage}
                onShowTable={(card) => openReveal(card)}
                onClose={() => setPreview(null)}
              />
            </SectionBoundary>
          )}
          {(revealsFailed || reveals.length > 0) && (
            <SectionBoundary name="Shown to the table">
              <ShownStrip
                reveals={reveals}
                cardIds={cardIds}
                cardTitles={cardTitles}
                takingId={takingId}
                failed={revealsFailed}
                onTakeBack={takeBack}
                onRetry={loadReveals}
              />
            </SectionBoundary>
          )}
          <SectionBoundary name="The quick note">
            <QuickNote session={session} recording={recording} canRecord={ai.on} refreshKey={refreshes} />
          </SectionBoundary>
          {/* T4(a), lane 7: where the drawing had "Flag something quietly",
              at the aside's foot. Nothing at all when none wait. */}
          <WaitingCount campaignId={campaignId} count={waiting} />
        </aside>
      </div>

      {palette && (
        <Find
          cards={cards}
          numbers={numbers}
          campaignId={campaignId}
          systemKey={campaign?.game_system_ref?.key ?? null}
          onPickCard={pickOnStage}
          onOpenEntry={(entry) => setPreview(entry)}
          onClose={() => setPalette(false)}
        />
      )}

      {dialogs}
      {dialog?.kind === "note" && (
        <NoteModal sceneName={addInto ? sceneName : null} onAdd={addNote} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "copy" && others.length > 0 && (
        <CopyFromModal sessions={others} onCopy={copyFrom} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "keys" && <KeysSheet onClose={() => setDialog(null)} />}
      {dialog?.kind === "scenes" && (
        <ScenesPanel
          campaignId={campaignId}
          sessionId={sessionId}
          scenes={scenes}
          counts={counts}
          setScenes={setScenes}
          notice={notice?.scenes ? notice : null}
          deletingId={deletingSceneId}
          undoing={undoing}
          onDelete={removeScene}
          onUndo={() => undoRemoveScene(notice.undoScene)}
          onRetry={() => {
            const again = notice.retry;
            setNotice(null);
            again();
          }}
          onClose={() => setDialog(null)}
        />
      )}
    </TableFrame>
    </TableHotContext.Provider>
  );
}
