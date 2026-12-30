/**
 * Planning (PREP-4, D41, lane 6): `/campaigns/:id/planning`, the campaign's
 * GMs'. The five things that belong to no one session:
 *
 *   Sessions ahead   each sheet's state, and the way into it (IS-347)
 *   Carried forward  everything pinned, what it rides, Unpin (IS-348, P8(a))
 *   Scenes           the library: sessions used, cards, made for (IS-349)
 *   Story arcs       edited here now (IS-351; `planning/Arcs.jsx`)
 *   For later        what the tools kept for no session yet (IS-352, P11(a))
 *
 * With the tool margin beside it (IS-353), whose results are kept For later
 * rather than inserted, and which has no shelf to add to — a shelf is a
 * session's. Nothing about Foundry (P2): no pairing, no "Foundry connected".
 *
 * This address was the old Prep palette until now (P1). Links that named a
 * session or a sheet's tool still go to the sheet (`LegacyPlanning.jsx`).
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router";
import { Banner, Busy, Button, Chip, Doc, Icon, Section, Stop, jumpTo } from "../../ui/index.js";
import { createScene, updateScene } from "../../api/scenes.js";
import { fetchPlanning, pinAgainFromPlanning, unpinFromPlanning } from "../../api/planning.js";
import { keepForLater, moveToSheet, removePrepItem, restorePrepItem } from "../../api/prep.js";
import { fetchWorkbenchResult } from "../../api/workbench.js";
import { plainError, whyNot } from "../../utils/plainError.js";
import { kindOf, textOf, titleOf } from "../table/cardKinds.js";
import { useRouted } from "../session/useRouted.js";
import { SECTION_ALIASES } from "../../shell/useContents.js";
import { YOUR_CAMPAIGNS } from "../../vocabulary.js";
import { Block } from "./Blocks.jsx";
import { NameForm } from "./ShelfSection.jsx";
import { Arcs } from "./planning/Arcs.jsx";
import { PrepToolsContext } from "./tools/PrepTools.jsx";
import AiNeeds from "../../components/AiNeeds.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { Margin, TOOL_HOME } from "./tools/Margin.jsx";
import { ToolsSheet } from "./tools/ToolsSheet.jsx";
import { cards, madeAt, numbered, spanWords, toolName, whenLine } from "./prepText.js";
import { useScrollerHeight } from "./useScrollerHeight.js";
import "../../components/session/session.css";
import "./PrepSheet.css";
import "./Planning.css";

/* ── Words ────────────────────────────────────────────────────────────────── */

/** "3 beats · the plan drafted · 2 kept · 5 cards on the shelf", or "Nothing yet". */
export function sheetState(s) {
  const parts = [
    s.beats > 0 && `${s.beats} ${s.beats === 1 ? "beat" : "beats"}`,
    s.plan_drafted && "the plan drafted",
    s.items > 0 && `${s.items} kept`,
    s.shelf_cards > 0 && `${cards(s.shelf_cards)} on the shelf`,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "Nothing yet";
}

/** A session ahead's standing, where it is not simply confirmed. */
function standing(s) {
  if (s.status === "in_progress") return "being played";
  if (s.status === "proposed") return s.scheduling_mode === "vote" ? "being voted on" : "pencilled in";
  return null;
}

/** "Sessions 13–14", "Sessions 9, 12 and 14", "Session 14". */
export function sessionsWords(refs) {
  const n = [...new Set((refs ?? []).map((r) => r.number).filter((x) => x != null))].sort((a, b) => a - b);
  if (!n.length) return null;
  if (n.length === 1) return `Session ${n[0]}`;
  const run = n.every((x, i) => i === 0 || x === n[i - 1] + 1);
  if (run) return `Sessions ${n[0]}–${n[n.length - 1]}`;
  return `Sessions ${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`;
}

/** A scene's line: "Sessions 13–14 · 3 cards", "Made for Session 14 · empty". */
export function sceneLine(scene) {
  const used = sessionsWords(scene.sessions);
  const count = scene.total_cards > 0 ? cards(scene.total_cards) : "empty";
  if (used) return `${used} · ${count}`;
  if (scene.made_for) return `Made for ${numbered(scene.made_for)} · ${count}`;
  return count === "empty" ? "Empty" : count;
}

/** "Pinned in Session 11 · on the sheets and the shelf" (P3). */
export function pinLineFor(pin) {
  return `Pinned in ${numbered(pin.start)} · ${pin.on_shelf ? "on the sheets and the shelf" : "on the sheets"}`;
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function Notice({ notice, where, onDismiss }) {
  if (!notice || notice.where !== where) return null;
  return (
    <Banner
      kind={notice.kind}
      className="prep__notice"
      title={notice.title}
      actions={
        notice.undo ? (
          <Button size="sm" onClick={notice.undo}>
            Undo
          </Button>
        ) : (
          <Button size="sm" variant="ghost" onClick={onDismiss}>
            Dismiss
          </Button>
        )
      }
    >
      {notice.body}
    </Banner>
  );
}

const failedWords = (e) => plainError(e, `${whyNot(e, "do that")} Nothing changed.`);

export default function Planning() {
  const { id: campaignId } = useParams();
  const ai = useCampaignAi(campaignId);
  const routed = useRouted();
  const { hash } = useLocation();
  const [params] = useSearchParams();
  const [read, setRead] = useState({ status: "loading", data: null, error: null });
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState(null);
  const [naming, setNaming] = useState(false);
  const [renaming, setRenaming] = useState(null);

  const load = useCallback(
    () =>
      fetchPlanning(campaignId)
        .then((data) => setRead({ status: "ready", data, error: null }))
        .catch((error) =>
          setRead((r) => (r.data ? r : { status: error?.status === 403 ? "blocked" : "error", data: null, error })),
        ),
    [campaignId],
  );
  useEffect(() => {
    load();
  }, [load]);

  /* The margin (IS-353): as on a sheet, with ?tool= opening its drawer. */
  const [tools, setTools] = useState(() => {
    const home = TOOL_HOME[params.get("tool")];
    return { drawer: home?.drawer ?? null, improv: home?.improv ?? "description", npc: home?.npc ?? "instant_npc", reopen: null };
  });
  const onTools = useCallback((next) => setTools((t) => ({ ...t, ...next })), []);
  const [sheetOpen, setSheetOpen] = useState(false);
  // As the prep sheet's: the margin ends inside the screen (#1020).
  const [marginRef, setMarginRef] = useScrollerHeight();

  /* History's Re-open for a run made for no session lands here (?reopen=). */
  const reopenId = params.get("reopen");
  useEffect(() => {
    if (!reopenId) return;
    fetchWorkbenchResult(campaignId, reopenId)
      .then((run) => {
        const home = TOOL_HOME[run?.tool_id];
        if (!home) return;
        setTools((t) => ({ ...t, drawer: home.drawer, improv: home.improv ?? t.improv, npc: home.npc ?? t.npc, reopen: run }));
        const margin = marginRef.current;
        if (!margin || margin.offsetParent === null) setSheetOpen(true);
      })
      .catch(() => {});
  }, [campaignId, reopenId, marginRef]);

  /* A jump to a section (#arcs from "Edit the arcs", #later from "Plan
     without a date") once the page is there to jump in. */
  const ready = read.status === "ready";
  useEffect(() => {
    if (!ready) return;
    const name = hash.replace(/^#/, "");
    if (name) jumpTo(document.getElementById(SECTION_ALIASES[name] ?? name));
  }, [hash, ready]);

  const act = useCallback(
    async (key, where, run, undo) => {
      setBusy(key);
      try {
        const answer = await run();
        await load();
        setNotice(undo ? { where, kind: "quiet", ...undo(answer) } : null);
      } catch (e) {
        setNotice({ where, kind: "warn", title: "That didn’t work", body: failedWords(e) });
      } finally {
        setBusy(null);
      }
    },
    [load],
  );

  const data = read.data;
  const newScene = useCallback(
    async (name) => {
      try {
        const scene = await createScene(campaignId, { name });
        load();
        return scene;
      } catch (e) {
        if (e?.status === 409 && e.body?.scene) return e.body.scene;
        throw e;
      }
    },
    [campaignId, load],
  );
  const toolsCtx = useMemo(
    () => ({
      campaignId,
      sessionId: null,
      scenes: data?.scenes ?? [],
      newScene,
      insert: async (body) => {
        const item = await keepForLater(campaignId, body);
        await load();
        return item;
      },
      addToShelf: null,
      routed,
      refresh: load,
    }),
    [campaignId, data?.scenes, newScene, load, routed],
  );

  if (read.status === "loading") {
    return (
      <Doc className="qb qb-prep" label="Planning" title="Planning">
        <Busy>Loading Planning…</Busy>
      </Doc>
    );
  }
  if (read.status === "blocked") {
    return (
      <Doc className="qb qb-prep">
        <Stop
          label="Planning"
          voice="You have strayed from the path"
          plain="Planning is for the GMs of this campaign. What the table sees of it arrives on the night."
          actions={
            <>
              <Button variant="primary" {...routed(`/campaigns/${campaignId}`)}>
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
  if (!data) {
    return (
      <Doc className="qb qb-prep" label="Planning" title="Planning">
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load Planning"
          actions={
            <Button size="sm" onClick={load}>
              Try again
            </Button>
          }
        >
          Nothing in it has been lost.
        </Banner>
      </Doc>
    );
  }

  const next = data.sessions_ahead?.[0] ?? null;
  const dismiss = () => setNotice(null);

  return (
    <PrepToolsContext.Provider value={toolsCtx}>
      <Doc className="qb qb-prep qb-planning">
        <span className="label">{`${data.campaign?.name ?? "The campaign"} · for the GM`}</span>
        <div className="titlerow">
          <h1>Planning</h1>
        </div>
        <div className="doc__meta">
          <Chip icon="lock">GMs only</Chip>
          <a className="linkish" {...routed(`/campaigns/${campaignId}/planning/history`)}>
            Generation history
          </a>
          <span className="grow" />
          <Button size="sm" variant="primary" className="prep__toolsbtn" onClick={() => setSheetOpen(true)}>
            <Icon name="prep" /> Tools
          </Button>
        </div>

        <ToolsSheet open={sheetOpen} onClose={() => setSheetOpen(false)} tools={tools} onTools={onTools} />

        <AiNeeds reason={ai.writing} />
        <div className="prep">
          <div className="prep__sheet">
            {/* ── Sessions ahead (IS-347) ── */}
            <Section id="ahead" first title="Sessions ahead">
              {data.sessions_ahead?.length ? (
                <ul className="list">
                  {data.sessions_ahead.map((s) => (
                    <li key={s.id}>
                      <div className="list__main">
                        <div className="list__title">
                          {numbered(s, s.title ?? "A session")}{" "}
                          <span className="faint planning__when">
                            · {whenLine(s)}
                            {standing(s) ? `, ${standing(s)}` : ""}
                          </span>
                        </div>
                        <div className="list__sub">{sheetState(s)}</div>
                      </div>
                      <Button size="sm" {...routed(`/sessions/${s.id}/prep`)}>
                        {s.has_sheet ? "Open the sheet" : "Start its sheet"}
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted">Nothing scheduled. Propose a session and its sheet starts with it.</p>
              )}
              <div className="planning__acts">
                <Button size="sm" variant={data.sessions_ahead?.length ? "ghost" : "primary"} {...routed(`/campaigns/${campaignId}/sessions/new`)}>
                  <Icon name="calendar-add" /> Propose the next session
                </Button>
              </div>
            </Section>

            {/* ── Carried forward (IS-348, P8(a)) ── */}
            <Section id="carried" title="Carried forward" head={<span className="faint">Everything pinned, in every session</span>}>
              <Notice notice={notice} where="pins" onDismiss={dismiss} />
              {data.pins?.length ? (
                <ul className="list">
                  {data.pins.map((pin) => {
                    const name = pin.title || titleOf(pin) || kindOf(pin);
                    return (
                      <li key={pin.pin_id}>
                        <div className="list__main">
                          <div className="list__title">
                            {name} <span className="faint sg__kind">· {kindOf(pin)}</span>
                          </div>
                          <div className="list__sub">{pinLineFor(pin)}</div>
                        </div>
                        <Button
                          size="sm"
                          variant="ghost"
                          busy={busy === `unpin:${pin.pin_id}`}
                          aria-label={`Unpin ${name}`}
                          onClick={() =>
                            act(`unpin:${pin.pin_id}`, "pins", () => unpinFromPlanning(campaignId, pin.pin_id), (answer) => ({
                              title: `Unpinned ${name}`,
                              body: `It stops at ${numbered(answer?.stopped_at, "the last session played")}: the sessions played keep it, and nothing after it carries it.`,
                              undo: () =>
                                act(`again:${pin.pin_id}`, "pins", () => pinAgainFromPlanning(campaignId, pin.pin_id)),
                            }))
                          }
                        >
                          Unpin
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="muted">Nothing pinned yet. Pin something on a sheet and it is listed here while it rides along.</p>
              )}
              {data.ended_pins?.length > 0 && (
                <p className="faint planning__ended">
                  Ended:{" "}
                  {data.ended_pins
                    .map((p) => `${p.title || titleOf(p) || kindOf(p)}, carried ${spanWords(p.start, p.end)}`)
                    .join("; ")}
                  .
                </p>
              )}
            </Section>

            {/* ── Scenes (IS-349; no Foundry, P2) ── */}
            <Section
              id="scenes"
              title="Scenes"
              head={
                <>
                  <span className="grow" />
                  <Button size="sm" variant="ghost" aria-expanded={naming} onClick={() => setNaming(true)}>
                    <Icon name="add" /> New scene
                  </Button>
                </>
              }
            >
              {naming && (
                <div className="sg">
                  <NameForm
                    label="Name the new scene"
                    action="Make the scene"
                    onCancel={() => setNaming(false)}
                    onSave={async (name) => {
                      try {
                        await createScene(campaignId, { name });
                      } catch (e) {
                        if (e?.status === 409) throw new Error(`There is already a scene called “${name}”.`, { cause: e });
                        throw e;
                      }
                      await load();
                      setNaming(false);
                    }}
                  />
                </div>
              )}
              {data.scenes?.length ? (
                <ul className="list">
                  {data.scenes.map((scene) => (
                    <li key={scene.id}>
                      {renaming === scene.id ? (
                        <NameForm
                          label="Scene name"
                          initial={scene.name}
                          action="Save"
                          onCancel={() => setRenaming(null)}
                          onSave={async (name) => {
                            try {
                              await updateScene(campaignId, scene.id, { name });
                            } catch (e) {
                              if (e?.status === 409) throw new Error(`Another scene is called “${name}”.`, { cause: e });
                              throw e;
                            }
                            await load();
                            setRenaming(null);
                          }}
                        />
                      ) : (
                        <>
                          <div className="list__main">
                            <div className="list__title">{scene.name}</div>
                            <div className="list__sub">{sceneLine(scene)}</div>
                          </div>
                          <Button size="sm" variant="ghost" aria-label={`Rename ${scene.name}`} onClick={() => setRenaming(scene.id)}>
                            Rename
                          </Button>
                        </>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                !naming && <p className="muted">No scenes yet. A scene can start empty.</p>
              )}
            </Section>

            {/* ── Story arcs (IS-351) ── */}
            <Arcs campaignId={campaignId} arcs={data.arcs ?? []} onChanged={load} />

            {/* ── For later (IS-352, P11(a)) ── */}
            <Section id="later" title="For later" head={<span className="faint">Made for no session yet</span>}>
              <Notice notice={notice} where="later" onDismiss={dismiss} />
              {data.later?.length ? (
                data.later.map((item) => {
                  const name = titleOf(item) || toolName(item.snapshot?.tool_id);
                  return (
                    <Block
                      key={item.id}
                      label={item.kind === "generation" ? toolName(item.snapshot?.tool_id) : kindOf(item)}
                      src={madeAt(item.created_at)}
                      title={titleOf(item)}
                      text={textOf(item)}
                      routed={routed}
                      actions={
                        <>
                          {next && (
                            <Button
                              size="sm"
                              busy={busy === `move:${item.id}`}
                              onClick={() =>
                                act(`move:${item.id}`, "later", () => moveToSheet(item.id, next.id), () => ({
                                  title: `Moved to ${numbered(next, "the next session")}’s sheet`,
                                  body: null,
                                }))
                              }
                            >
                              Move to {numbered(next, "the next session")}’s sheet
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            busy={busy === `remove:${item.id}`}
                            aria-label={`Remove: ${name}`}
                            onClick={() =>
                              act(`remove:${item.id}`, "later", () => removePrepItem(item.id), () => ({
                                title: `Removed ${name}`,
                                body: item.kind === "generation" ? "It is in Generation history." : null,
                                undo: () => act(`remove:${item.id}`, "later", () => restorePrepItem(item.id)),
                              }))
                            }
                          >
                            Remove
                          </Button>
                        </>
                      }
                    />
                  );
                })
              ) : (
                <p className="muted">
                  Nothing kept for later. Keep something from the tools and it waits here until it is moved to a sheet.
                </p>
              )}
            </Section>
          </div>
          <div className="prep__margin" ref={setMarginRef}>
            {!sheetOpen && <Margin tools={tools} onTools={onTools} />}
          </div>
        </div>
      </Doc>
    </PrepToolsContext.Provider>
  );
}
