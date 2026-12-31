/**
 * The prep sheet (PREP-1, lane 6, #732): `/sessions/:id/prep`, one per
 * session, the campaign's GMs'.
 *
 * A document, not a form (D38–D40): in the order a GM thinks — where we left
 * it, what is still riding along, what I want, the beats, the plan they add
 * up to, and what was kept from the tools (Generated, Rules & bestiary, Wiki)
 * — then the session's shelf by scene, and what was made for this sheet and
 * not kept. There is no Save button anywhere on it (D40), and nothing on it
 * expires (D39). The tools that fill it are the margin beside it (PREP-2,
 * `tools/`): seven drawers, or on a narrow screen the Tools sheet (D42).
 *
 * Its address is the session's (P1): old `/planning` links that named a
 * session land here (`LegacyPlanning.jsx`), and the Contents' "Prep ·
 * Session 14" is the next session's sheet (`NextSheet.jsx` when there is
 * none).
 *
 * The header's chip says **GMs only** (P7): every GM of the campaign can open
 * and edit the sheet, and two GMs' saves meet the same "changed in another
 * window" protection two windows do.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Icon,
  SaveState,
  Section,
  Stop,
  jumpTo,
} from "../../ui/index.js";
import { useDeclareCampaign } from "../../components/CampaignContext.jsx";
import { closingOf } from "../../components/session/PreviouslyOn.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { rsvpOpen } from "../../components/session/roster.js";
import { fetchRsvps, fetchSession } from "../../api/sessions.js";
import { addShelfCard, fetchShelf, updateShelfCard } from "../../api/shelf.js";
import { createScene, deleteScene, fetchScenes, restoreScene, updateScene } from "../../api/scenes.js";
import { countWord } from "../../components/session/words.js";
import {
  adoptPlanDraft,
  draftPlan,
  insertPrepItem,
  pinCarriedAgain,
  pinPrepItem,
  planPartToShelf,
  removePrepItem,
  restorePrepItem,
  shelveCarried,
  shelvePrepItem,
  unpinCarried,
  unpinPrepItem,
} from "../../api/prep.js";
import { usePoll, useSeconds } from "../../shell/usePoll.js";
import { fetchWorkbenchResult } from "../../api/workbench.js";
import { plainError, whyNot } from "../../utils/plainError.js";
import { SECTION_ALIASES } from "../../shell/useContents.js";
import { useMinute } from "../../utils/when.js";
import { BEATS, RULES_AND_BESTIARY, SESSIONS, THE_PLAN, WIKI, YOUR_CAMPAIGNS } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import { Beats } from "./Beats.jsx";
import { CarriedBlock, ItemBlock } from "./Blocks.jsx";
import { PlanSection, LATE_AFTER } from "./PlanSection.jsx";
import { ShelfSection } from "./ShelfSection.jsx";
import {
  clearsIn,
  clock,
  dayClock,
  nextOf,
  numbered,
  sheetName,
  tallyLine,
  toolName,
  unpinWords,
  whenLine,
} from "./prepText.js";
import { useSheet } from "./useSheet.js";
import { useScrollerHeight } from "./useScrollerHeight.js";
import { PrepToolsContext } from "./tools/PrepTools.jsx";
import AiNeeds from "../../components/AiNeeds.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { Margin, TOOL_HOME, canReopen } from "./tools/Margin.jsx";
import { ToolsSheet } from "./tools/ToolsSheet.jsx";
import { NextBeat } from "./tools/NextBeat.jsx";
import { TitleSuggestions } from "./tools/TitleSuggest.jsx";
import "../../components/session/session.css";
import "./PrepSheet.css";

/**
 * The sheet's headings, in its order: the Contents hangs them under "Prep ·
 * Session 14" (D21's sub-list) and follows the scroll through them. Wiki is
 * its own section after Rules & bestiary (P10).
 */
export const PREP_SECTIONS = [
  { id: "p-where", label: "Where we left it" },
  { id: "p-carry", label: "Carried forward" },
  { id: "p-want", label: "What I want" },
  { id: "p-beats", label: BEATS },
  { id: "p-plan", label: THE_PLAN },
  { id: "p-gen", label: "Generated" },
  { id: "p-rules", label: RULES_AND_BESTIARY },
  { id: "p-wiki", label: WIKI },
  { id: "p-shelf", label: "Shelf" },
  { id: "p-history", label: "History" },
];

const PREP_LABEL = "Prep";

/* ── The pieces the page reads besides the sheet ──────────────────────────── */

/** This session's shelf and the campaign's scenes (D43), read together. */
function useShelf(sessionId, campaignId) {
  const [data, setData] = useState({ cards: null, scenes: null, failed: false });
  const reload = useCallback(() => {
    if (!sessionId || !campaignId) return Promise.resolve();
    return Promise.all([fetchShelf(sessionId), fetchScenes(campaignId, { sessionId })])
      .then(([cards, scenes]) =>
        setData({
          cards: Array.isArray(cards) ? cards : [],
          scenes: Array.isArray(scenes) ? scenes : [],
          failed: false,
        }),
      )
      .catch(() => setData((d) => ({ ...d, failed: true })));
  }, [sessionId, campaignId]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { ...data, reload };
}

/** Who is coming, for the header's tally — only where answering means anything. */
function useRoster(session) {
  const [roster, setRoster] = useState(null);
  const id = session?.id;
  const open = Boolean(session) && (rsvpOpen(session) || session.status === "in_progress");
  useEffect(() => {
    if (!id || !open) return;
    fetchRsvps(id, { cache: false })
      .then((r) => setRoster(Array.isArray(r) ? r : null))
      .catch(() => setRoster(null));
  }, [id, open]);
  return open ? roster : null;
}

/**
 * While the plan drafts, ask again: every two seconds for the first minute,
 * then every ten. The worker writes the plan into the sheet, so this only
 * has to notice it landing.
 */
function PlanPoll({ since, refresh }) {
  const now = useSeconds() * 1000;
  const late = now - Date.parse(since) > LATE_AFTER;
  usePoll(refresh, late ? 10_000 : 2_000);
  return null;
}

/* ── The header ───────────────────────────────────────────────────────────── */

/**
 * Which of four states the sheet is in (D40). Saved and saving are the kit's
 * `SaveState`; the two that mean "not saved" say it in the drawing's words
 * and leave the detail, and the choice, to the banner under the header.
 */
function SheetSave({ state, dirty }) {
  if (state.save === "conflict") {
    return (
      <p className="save save--warn">
        <Icon name="warning" />
        <span>Changed in another window</span>
      </p>
    );
  }
  if (state.save === "failed") {
    return (
      <p className="save save--warn">
        <Icon name="warning" />
        <span>Not saved yet</span>
      </p>
    );
  }
  if (state.save === "saving" || dirty) return <SaveState state="saving" />;
  const at = state.server?.updated_at;
  if (!at) return null;
  return <SaveState state="saved" at={Date.parse(at)} />;
}

function SaveBanners({ state, onRetry, onKeepMine, onTheirs }) {
  if (state.save === "failed") {
    return (
      <Banner
        kind="warn"
        className="prep__banner"
        title="Not saved yet"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        {state.retryable
          ? "Wayside Table can’t be reached. What you’ve written is still here and saves when the connection is back."
          : `${state.failure ?? "It was refused."} What you have written is still here.`}
      </Banner>
    );
  }
  if (state.save === "conflict" && state.conflict) {
    const plan = /draft of the plan/i.test(state.conflict.detail ?? "");
    const at = state.conflict.current?.updated_at;
    return (
      <Banner
        kind="warn"
        className="prep__banner"
        title={
          plan
            ? "A new draft of the plan arrived while you were editing it"
            : `This sheet changed in another window${at ? ` at ${clock(at)}` : ""}`
        }
        actions={
          <>
            <Button size="sm" onClick={onKeepMine}>
              Keep mine
            </Button>
            <Button size="sm" variant="ghost" onClick={onTheirs}>
              {plan ? "Use the new draft" : "Use the other window’s"}
            </Button>
          </>
        }
      >
        Your edits since then are still here, and not saved.
      </Banner>
    );
  }
  return null;
}

/* ── The page's own states ────────────────────────────────────────────────── */

function Loading() {
  return (
    <Doc className="qb qb-prep" label={PREP_LABEL} title={PREP_LABEL}>
      <Busy>Loading the sheet…</Busy>
    </Doc>
  );
}

function CouldNotLoad({ onRetry }) {
  return (
    <Doc className="qb qb-prep" label={PREP_LABEL} title={PREP_LABEL}>
      <Banner
        kind="warn"
        title="Wayside Table couldn’t load this sheet"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        Nothing on it has been lost.
      </Banner>
    </Doc>
  );
}

/**
 * Somebody who is not a GM of the campaign followed a link (D65's Stop, kept
 * soft: the page is often reached through a link a GM shared, #382).
 */
function Blocked({ campaignId, routed }) {
  return (
    <Doc className="qb qb-prep">
      <Stop
        label={PREP_LABEL}
        voice="You have strayed from the path"
        plain="Prep is for the GMs of this campaign. What the table sees of it arrives on the night."
        actions={
          <>
            <Button variant="primary" {...routed(campaignId ? `/campaigns/${campaignId}` : "/dashboard")}>
              Back to the campaign
            </Button>
            <Button variant="ghost" {...routed("/dashboard")}>
              {YOUR_CAMPAIGNS}
            </Button>
          </>
        }
      />
    </Doc>
  );
}

function Missing({ routed }) {
  return (
    <Doc className="qb qb-prep">
      <Stop
        label={PREP_LABEL}
        voice="This session isn’t here"
        plain="It may have been deleted, or the link is from another campaign."
        actions={
          <Button variant="primary" {...routed("/dashboard")}>
            {YOUR_CAMPAIGNS}
          </Button>
        }
      />
    </Doc>
  );
}

/* ── Sections ─────────────────────────────────────────────────────────────── */

/** A notice from the last thing done in a section: an undo, or what failed. */
function Notice({ notice, where, onDismiss }) {
  if (!notice || notice.where !== where) return null;
  return (
    <Banner
      kind={notice.kind}
      className="prep__notice"
      title={notice.title}
      actions={
        notice.undo ? (
          <Button size="sm" busy={notice.busy} onClick={notice.undo}>
            Undo
          </Button>
        ) : (
          <>
            {notice.retry && (
              <Button size="sm" onClick={notice.retry}>
                Try again
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={onDismiss}>
              Dismiss
            </Button>
          </>
        )
      }
    >
      {notice.body}
    </Banner>
  );
}

function WhereWeLeft({ recap, session, routed }) {
  return (
    <Section id="p-where" first title="Where we left it">
      {recap ? (
        <>
          <div className="prose prep__recap">
            {closingOf(recap).map((p, i) => (
              <p key={i}>
                <RecapText text={p} links={recap.links} />
              </p>
            ))}
          </div>
          <p className="faint">
            The end of the {numbered(recap, "last")} recap.{" "}
            <a className="linkish" {...routed(`/sessions/${recap.session_id}`)}>
              Read it all
            </a>
          </p>
        </>
      ) : (
        <p className="muted">
          {session.number === 1
            ? "Nothing yet: this is the first session."
            : "Nothing yet: no earlier session has a recap."}
        </p>
      )}
    </Section>
  );
}

function ItemsSection({ id, title, items, head, empty, where, notice, onDismiss, blockProps }) {
  return (
    <Section id={id} title={title} head={head ? <span className="faint">{head}</span> : null}>
      <Notice notice={notice} where={where} onDismiss={onDismiss} />
      {items.length ? (
        items.map((item) => <ItemBlock key={item.id} item={item} {...blockProps} />)
      ) : (
        <p className="muted">{empty}</p>
      )}
    </Section>
  );
}

function HistorySection({ rows, planResultId, busy, onInsert, onAdopt, onReopen, allHref, routed, ai }) {
  const now = useMinute();
  return (
    <Section
      id="p-history"
      title="History"
      head={
        <>
          <span className="faint">Made for this sheet and not kept</span>
          <span className="grow" />
          <a className="linkish" {...routed(allHref)}>
            All history
          </a>
        </>
      }
    >
      {rows.length ? (
        <ul className="list prep__hist">
          {rows.map((r) => {
            const plan = r.tool_id === "session_prep";
            const done = r.status === "ready";
            const sub = [
              r.label || null,
              r.replaced ? "Replaced" : null,
              dayClock(r.created_at),
              r.status === "pending" ? "Writing…" : r.status === "failed" ? "Did not finish" : null,
              clearsIn(r.clears_at, now),
            ].filter(Boolean);
            return (
              <li key={r.id}>
                <div className="list__main">
                  <div className="list__title">{toolName(r.tool_id)}</div>
                  <div className="list__sub">{sub.join(" · ")}</div>
                </div>
                {done && r.id !== planResultId && (
                  <span className="hist__acts">
                    {plan ? (
                      <Button size="sm" busy={busy === `adopt:${r.id}`} onClick={() => onAdopt(r)}>
                        Use this draft
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        busy={busy === `insert:${r.id}`}
                        aria-label={`Insert into sheet: ${r.label || toolName(r.tool_id)}`}
                        onClick={() => onInsert(r)}
                      >
                        Insert
                      </Button>
                    )}
                    {/* PR-015: the run's drawer, with what it made in it. */}
                    {canReopen(r.tool_id, ai) && (
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Re-open: ${r.label || toolName(r.tool_id)}`}
                        onClick={() => onReopen(r)}
                      >
                        Re-open
                      </Button>
                    )}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="muted">Nothing waiting: everything made for this sheet is kept.</p>
      )}
    </Section>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function PrepSheet() {
  const { id } = useParams();
  // Keyed, so one session's half-typed sheet is never carried onto another's.
  return <Sheet key={id} sessionId={id} />;
}

/** What a request that failed says, in the sheet's words. */
const failed = (e) => plainError(e, `${whyNot(e, "do that")} Nothing on the sheet changed.`);

function Sheet({ sessionId }) {
  const sheet = useSheet(sessionId);
  const { state, values, take, refresh } = sheet;
  const server = state.server;
  const session = server?.session ?? null;
  const campaignId = session?.campaign_id ?? null;
  const ai = useCampaignAi(campaignId);
  const routed = useRouted();
  const { hash } = useLocation();

  // A 403 does not say whose campaign it was; the session does, and anybody
  // in the campaign may read it. That is what "Back to the campaign" needs.
  const [blockedIn, setBlockedIn] = useState(null);
  useEffect(() => {
    if (state.status !== "blocked") return;
    fetchSession(sessionId)
      .then((s) => setBlockedIn(s?.campaign_id ?? null))
      .catch(() => {});
  }, [state.status, sessionId]);

  useDeclareCampaign(
    campaignId ?? blockedIn,
    session ? { id: session.id, number: session.number, title: session.title, sections: PREP_SECTIONS } : null,
  );

  const shelf = useShelf(session?.id, campaignId);
  const roster = useRoster(session);
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState(null);
  const [planFailure, setPlanFailure] = useState(null);
  // Where focus goes after a scene is deleted or brought back: the button
  // that was pressed has gone each time (`ShelfSection`).
  const [sceneFocus, setSceneFocus] = useState(null);

  /* The margin (PREP-2): which drawer is open, which tool in the two that
     hold several, and a History run being re-opened. `?tool=` (PR-013) opens
     its drawer, as the old page's links did. */
  const [params] = useSearchParams();
  const [tools, setTools] = useState(() => {
    const asked = params.get("tool");
    const home = asked ? TOOL_HOME[asked] : null;
    return {
      drawer: home?.drawer ?? null,
      improv: home?.improv ?? "description",
      npc: home?.npc ?? "instant_npc",
      reopen: null,
    };
  });
  const onTools = useCallback((next) => setTools((t) => ({ ...t, ...next })), []);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [titling, setTitling] = useState(() => params.get("tool") === "series_titles");
  // The margin is told how tall the page's scroller is, so a long drawer ends
  // inside the screen and not behind the footer (#1020).
  const [marginRef, setMarginRef] = useScrollerHeight();

  /* History's Re-open (PREP-3) arrives as ?reopen=<run>: its drawer opens
     with the run in it, once the sheet is here to open it beside. */
  const reopenId = params.get("reopen");
  const campaignOf = state.server?.session?.campaign_id ?? null;
  useEffect(() => {
    if (!reopenId || !campaignOf) return;
    fetchWorkbenchResult(campaignOf, reopenId)
      .then((run) => {
        const home = TOOL_HOME[run?.tool_id];
        if (!home) return;
        setTools((t) => ({ ...t, drawer: home.drawer, improv: home.improv ?? t.improv, npc: home.npc ?? t.npc, reopen: run }));
        const margin = marginRef.current;
        if (!margin || margin.offsetParent === null) setSheetOpen(true);
      })
      .catch(() => {});
  }, [reopenId, campaignOf, marginRef]);

  /* Table mode may have moved cards between scenes: read the shelf again on
     coming back, as the sheet itself is (PR-068). */
  const reloadShelf = shelf.reload;
  useEffect(() => {
    const onFocus = () => reloadShelf();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [reloadShelf]);

  /* A jump down the page from the Contents is a hash-only change, which the
     frame leaves to the page; the first arrival is the frame's. */
  const firstHash = useRef(true);
  useEffect(() => {
    if (firstHash.current) {
      firstHash.current = false;
      return;
    }
    const name = hash.replace(/^#/, "");
    if (!name) return;
    jumpTo(document.getElementById(SECTION_ALIASES[name] ?? name));
  }, [hash]);

  /**
   * One action on the sheet: pin, unpin, remove, add to shelf, insert. It
   * answers the sheet (which is taken as a read) or an item (and the sheet is
   * read again). What it did, with its undo, or what failed, is said in the
   * section it was done in.
   */
  const act = useCallback(
    async (key, where, run, { undo, shelf: touchesShelf = false } = {}) => {
      setBusy(key);
      try {
        const answer = await run();
        if (answer && answer.session && answer.version !== undefined) take(answer);
        else await refresh();
        if (touchesShelf) reloadShelf();
        setNotice(undo ? { where, kind: "quiet", ...undo(answer) } : null);
        return answer;
      } catch (e) {
        setNotice({ where, kind: "warn", title: "That didn’t work", body: failed(e) });
        return null;
      } finally {
        setBusy(null);
      }
    },
    [take, refresh, reloadShelf],
  );

  /** A scene made on this sheet is made for this session. A taken name is that scene. */
  const newScene = useCallback(
    async (name) => {
      try {
        const scene = await createScene(campaignId, { name, sessionId });
        reloadShelf();
        return scene;
      } catch (e) {
        if (e?.status === 409 && e.body?.scene) return e.body.scene;
        throw e;
      }
    },
    [campaignId, sessionId, reloadShelf],
  );

  /* What the tools need of the sheet, in one context (tools/PrepTools.jsx). */
  const insert = useCallback(
    async (body) => {
      const item = await insertPrepItem(sessionId, body);
      await refresh();
      return item;
    },
    [sessionId, refresh],
  );
  const addToShelf = useCallback(
    async (card) => {
      const made = await addShelfCard(sessionId, card);
      reloadShelf();
      return made;
    },
    [sessionId, reloadShelf],
  );
  const toolsCtx = useMemo(
    () => ({
      campaignId,
      sessionId,
      scenes: shelf.scenes ?? [],
      newScene,
      insert,
      addToShelf,
      routed,
      flush: sheet.flush,
      refresh,
    }),
    [campaignId, sessionId, shelf.scenes, newScene, insert, addToShelf, routed, sheet.flush, refresh],
  );

  if (state.status === "loading") return <Loading />;
  if (state.status === "blocked") return <Blocked campaignId={blockedIn} routed={routed} />;
  if (state.status === "missing") return <Missing routed={routed} />;
  if (state.status === "error" || !server) return <CouldNotLoad onRetry={sheet.reload} />;

  const scenes = shelf.scenes ?? [];
  const items = server.items ?? [];
  const bySection = (s) => items.filter((i) => i.section === s);
  const generated = bySection("generated");
  const carriedFrom = new Map(
    (server.carried ?? []).map((p) => [p.start.session_id, p.start]),
  );
  const dismiss = () => setNotice(null);
  /* Suggest the next beat's Add (P5): the GM's own edit, saved with the sheet. */
  const addBeat = (beat) => sheet.edit("beats", [...values.beats.filter((b) => b.trim()), beat]);
  /* Re-open (PR-015): the run's drawer, with the run in it. Where the margin
     is not on screen, the Tools sheet opens with it. */
  const reopen = (run) => {
    const home = TOOL_HOME[run.tool_id];
    if (!home) return;
    setTools((t) => ({
      ...t,
      drawer: home.drawer,
      improv: home.improv ?? t.improv,
      npc: home.npc ?? t.npc,
      reopen: run,
    }));
    const margin = marginRef.current;
    if (!margin || margin.offsetParent === null) setSheetOpen(true);
    else margin.scrollIntoView?.({ block: "nearest" });
  };

  const itemHandlers = {
    newScene,
    pin: (item) => act(`pin:${item.id}`, item.section, () => pinPrepItem(item.id)),
    unpin: (item, name) =>
      act(`pin:${item.id}`, item.section, () => unpinPrepItem(item.id), {
        shelf: true,
        undo: () => ({
          ...unpinWords(name, item.pin?.start, session),
          undo: () => act(`pin:${item.id}`, item.section, () => pinPrepItem(item.id), { shelf: true }),
        }),
      }),
    shelve: (item, sceneId) =>
      act(`shelf:${item.id}`, item.section, () => shelvePrepItem(item.id, sceneId), { shelf: true }),
    remove: (item, name) =>
      act(`remove:${item.id}`, item.section, () => removePrepItem(item.id), {
        undo: () => ({
          title: `Removed ${name}`,
          body: item.pin?.pinned
            ? `From this sheet only: its pin still carries it to ${nextOf(session)} and on.`
            : item.kind === "generation"
              ? "It is in History below."
              : null,
          undo: () => act(`remove:${item.id}`, item.section, () => restorePrepItem(item.id)),
        }),
      }),
  };
  const carriedHandlers = {
    newScene,
    unpin: (pin, name) =>
      act(`unpin:${pin.pin_id}`, "carry", () => unpinCarried(session.id, pin.pin_id), {
        shelf: true,
        undo: () => ({
          ...unpinWords(name, pin.start, session),
          undo: () =>
            act(`again:${pin.pin_id}`, "carry", () => pinCarriedAgain(session.id, pin.pin_id), {
              shelf: true,
            }),
        }),
      }),
    pinAgain: (pin) =>
      act(`again:${pin.pin_id}`, "carry", () => pinCarriedAgain(session.id, pin.pin_id), { shelf: true }),
    shelve: (pin, sceneId) =>
      act(`shelf:${pin.pin_id}`, "carry", () => shelveCarried(session.id, pin.pin_id, sceneId), {
        shelf: true,
      }),
  };

  const draft = async () => {
    // The plan reads the saved sheet, so what was just typed goes first.
    const saved = await sheet.flush();
    if (saved === "failed" || saved === "conflict") {
      setPlanFailure("What you typed isn’t saved yet. Save it first, then draft the plan.");
      return;
    }
    setBusy("draft");
    setPlanFailure(null);
    try {
      sheet.take(await draftPlan(session.id));
    } catch (e) {
      setPlanFailure(e?.status === 503 && e.message ? e.message : failed(e));
    } finally {
      setBusy(null);
    }
  };

  /**
   * Delete a scene (IS-318, #1020): Table mode's delete, from the sheet — the
   * same route, at once, with an Undo (D12). The server keeps the scene and
   * what was filed in it, so its cards read as in no scene until the undo
   * files them back. `n` is how many of this session's cards were in it.
   */
  const removeScene = async (scene, n) => {
    setBusy(`scene:${scene.id}`);
    try {
      await deleteScene(campaignId, scene.id);
    } catch {
      setNotice({
        where: "shelf",
        kind: "warn",
        title: `Wayside Table couldn’t delete ${scene.name}`,
        body: "It is still there, with its cards in it.",
        retry: () => removeScene(scene, n),
      });
      return;
    } finally {
      setBusy(null);
    }
    await reloadShelf();
    setNotice({
      where: "shelf",
      kind: "quiet",
      title: `${scene.name} is deleted`,
      body:
        n === 1
          ? "Its 1 card is unfiled, under “No scene yet”."
          : n
            ? `Its ${countWord(n)} cards are unfiled, under “No scene yet”.`
            : null,
      sceneId: scene.id,
      undo: () => bringSceneBack(scene, n),
    });
    // Its group has gone, and its Delete with it: to the Undo.
    setSceneFocus({ what: "notice" });
  };

  const bringSceneBack = async (scene, n) => {
    setNotice((was) => (was?.sceneId === scene.id ? { ...was, busy: true } : was));
    try {
      await restoreScene(campaignId, scene.id);
    } catch (e) {
      setNotice({
        where: "shelf",
        kind: "warn",
        title: `${scene.name} didn’t come back`,
        body:
          e?.status === 409 && e.message
            ? `${e.message} Rename that one, then try again.`
            : n
              ? "It is still deleted, and its cards are still unfiled."
              : "It is still deleted.",
        retry: () => bringSceneBack(scene, n),
      });
      // The Undo has become Try again: to that.
      setSceneFocus({ what: "notice" });
      return;
    }
    await reloadShelf();
    setNotice(null);
    // The notice has gone, and its button with it: to the scene that is back,
    // as Table mode's Scenes panel goes to the restored scene's name.
    setSceneFocus({ what: "scene", id: scene.id });
  };

  const blockProps = {
    session,
    campaignId,
    scenes,
    busy,
    routed,
    on: itemHandlers,
  };

  const tally = tallyLine(roster);
  const planRun = server.plan_run;

  return (
    <PrepToolsContext.Provider value={toolsCtx}>
      <Doc className="qb qb-prep">
        <span className="label">
          {`${SESSIONS} · ${numbered(session, "Session")} · ${session.series_id ? "Prep sheet" : "a one-off"}`}
        </span>
        {/* The heading, with Suggest a title beside it on a recurring session
            (IS-342); it wraps below the heading rather than squeeze. */}
        <div className="titlerow">
          <h1>{`${PREP_LABEL} — ${sheetName(session)}`}</h1>
          {session.series_id && ai.on && (
            <Button size="sm" variant="ghost" disabled={Boolean(ai.writing)} aria-pressed={titling} onClick={() => setTitling((t) => !t)}>
              Suggest a title
            </Button>
          )}
        </div>
        {titling && session.series_id && ai.on && !ai.writing && <TitleSuggestions />}
        <div className="doc__meta">
          <Chip icon="lock">GMs only</Chip>
          {/* One run of text, so on a phone the dot wraps with the tally
              rather than being left at the end of a line on its own. */}
          <span>
            {whenLine(session)}
            {tally ? ` · ${tally}` : ""}
          </span>
          <span className="grow" />
          <SheetSave state={state} dirty={sheet.dirty.length > 0} />
          {/* Where the margin has no room beside the sheet (D42): the Tools
              sheet. On a phone it takes Open the table's place, as drawn. */}
          <Button size="sm" variant="primary" className="prep__toolsbtn" onClick={() => setSheetOpen(true)}>
            <Icon name="prep" /> Tools
          </Button>
          {session.status !== "cancelled" && (
            <Button size="sm" className="prep__tablebtn" {...routed(`/sessions/${session.id}/table`)}>
              <Icon name="table" /> Open the table
            </Button>
          )}
        </div>
      {planRun?.status === "pending" && <PlanPoll since={planRun.created_at} refresh={sheet.refresh} />}
      <SaveBanners
        state={state}
        onRetry={sheet.save}
        onKeepMine={sheet.keepMine}
        onTheirs={sheet.takeTheirs}
      />

      <ToolsSheet
        open={sheetOpen}
        onClose={() => setSheetOpen(false)}
        tools={tools}
        onTools={onTools}
        onBeat={addBeat}
      />

      <AiNeeds reason={ai.writing} />
      <div className="prep">
        <div className="prep__sheet">
          <WhereWeLeft recap={server.where_we_left} session={session} routed={routed} />

          <Section
            id="p-carry"
            title="Carried forward"
            head={<span className="faint">Pinned in earlier sessions</span>}
          >
            <Notice notice={notice} where="carry" onDismiss={dismiss} />
            {server.carried?.length ? (
              server.carried.map((pin) => (
                <CarriedBlock
                  key={pin.pin_id}
                  pin={pin}
                  session={session}
                  scenes={scenes}
                  busy={busy}
                  routed={routed}
                  on={carriedHandlers}
                />
              ))
            ) : (
              <p className="muted">
                Nothing carried forward. Pin something on a sheet and it rides along.
              </p>
            )}
          </Section>

          <Section id="p-want" title="What I want from this session">
            <textarea
              className="field want prep__want"
              rows={2}
              maxLength={2000}
              placeholder={ai.on ? "1 line steers the plan and the tools." : "1 line to keep in mind."}
              aria-label="What I want from this session"
              value={values.want}
              onChange={(e) => sheet.edit("want", e.target.value)}
            />
          </Section>

          <Section id="p-beats" title={BEATS}>
            <Beats beats={values.beats} onChange={(next) => sheet.edit("beats", next)} />
            <NextBeat onAdd={addBeat} />
          </Section>

          <PlanSection
            sheet={server}
            plan={values.plan}
            localText={state.local.plan}
            campaignId={campaignId}
            scenes={scenes}
            busy={busy}
            routed={routed}
            failure={planFailure}
            onDraft={draft}
            ai={ai}
            onEdit={(text) => sheet.edit("plan", text)}
            onShelve={(part, index, sceneId) =>
              act(`plan:${part}:${index}`, "plan", () => planPartToShelf(session.id, { part, index, sceneId }), {
                shelf: true,
              })
            }
            onNewScene={newScene}
            notice={<Notice notice={notice} where="plan" onDismiss={dismiss} />}
          />

          <ItemsSection
            id="p-gen"
            title="Generated"
            where="generated"
            items={generated}
            head={generated.length ? `${generated.length} kept · newest at the bottom` : null}
            empty="Nothing kept yet."
            notice={notice}
            onDismiss={dismiss}
            blockProps={blockProps}
          />
          <ItemsSection
            id="p-rules"
            title={RULES_AND_BESTIARY}
            where="rules"
            items={bySection("rules")}
            empty="Nothing looked up yet."
            notice={notice}
            onDismiss={dismiss}
            blockProps={blockProps}
          />
          <ItemsSection
            id="p-wiki"
            title={WIKI}
            where="wiki"
            items={bySection("wiki")}
            empty="No articles yet."
            notice={notice}
            onDismiss={dismiss}
            blockProps={blockProps}
          />

          <ShelfSection
            session={session}
            shelf={shelf}
            carriedFrom={carriedFrom}
            busy={busy}
            routed={routed}
            on={{
              reload: reloadShelf,
              file: (card, sceneId) =>
                act(`file:${card.id}`, "shelf", () => updateShelfCard(session.id, card.id, { scene_id: sceneId }), {
                  shelf: true,
                }),
              makeScene: async (name) => {
                try {
                  await createScene(campaignId, { name, sessionId: session.id });
                } catch (e) {
                  if (e?.status === 409) throw new Error(`There is already a scene called “${name}”.`, { cause: e });
                  throw e;
                }
                await reloadShelf();
              },
              renameScene: async (scene, name) => {
                try {
                  await updateScene(campaignId, scene.id, { name });
                } catch (e) {
                  if (e?.status === 409) throw new Error(`Another scene is called “${name}”.`, { cause: e });
                  throw e;
                }
                await reloadShelf();
              },
              deleteScene: removeScene,
            }}
            focusOn={sceneFocus}
            notice={<Notice notice={notice} where="shelf" onDismiss={dismiss} />}
          />

          <HistorySection
            rows={server.history ?? []}
            planResultId={planRun?.id ?? null}
            busy={busy}
            onInsert={(r) =>
              act(`insert:${r.id}`, "generated", () =>
                insertPrepItem(session.id, { kind: "generation", generation_result_id: r.id }),
              )
            }
            onAdopt={(r) => act(`adopt:${r.id}`, "plan", () => adoptPlanDraft(session.id, r.id))}
            onReopen={reopen}
            ai={ai}
            allHref={`/campaigns/${campaignId}/planning/history`}
            routed={routed}
          />
        </div>
        <div className="prep__margin" ref={setMarginRef}>
          {/* Not mounted on a phone's first paint either way: the container
              query hides it, and its drawers only read once opened. */}
          {!sheetOpen && <Margin tools={tools} onTools={onTools} onBeat={addBeat} />}
        </div>
      </div>
      </Doc>
    </PrepToolsContext.Provider>
  );
}
