/**
 * Generation history (PREP-3, lane 6): `/campaigns/:id/planning/history`, the
 * campaign's GMs'. Every run of every tool, from every sheet.
 *
 * History's keep-pin is retired (D39, IS-336): a row says where the run lives
 * instead — in a sheet and kept by it, kept for later, or clearing on a date.
 * What can be done with a row follows from that:
 *
 *   Re-open          a finished run, in its tool's drawer (PR-015, PR-151)
 *   Try again        a failed run, with what it was asked (PR-150)
 *   Insert into …    a loose run, into the next session's sheet
 *   Use this draft   a plan that a redraft replaced
 *   Delete           anything no sheet keeps; no question, and an Undo (IS-344)
 *
 * A run a sheet keeps is refused by the server (409): it is removed from the
 * sheet instead, and the page says so in the server's words.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, Icon, Stop } from "../../ui/index.js";
import {
  deleteResult,
  fetchWorkbenchHistory,
  generateWorkbenchTool,
  restoreResult,
} from "../../api/workbench.js";
import { fetchCampaigns } from "../../api/campaigns.js";
import { adoptPlanDraft, insertPrepItem } from "../../api/prep.js";
import { plainError, whyNot } from "../../utils/plainError.js";
import { usePoll } from "../../shell/usePoll.js";
import { useMinute } from "../../utils/when.js";
import { YOUR_CAMPAIGNS } from "../../vocabulary.js";
import { useRouted } from "../session/useRouted.js";
import { clearsIn, dayClock, numbered, spanWords, toolName } from "./prepText.js";
import { canReopen } from "./tools/Margin.jsx";
import AiNeeds from "../../components/AiNeeds.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import "../../components/session/session.css";
import "./PrepSheet.css";
import "./Planning.css";

/** History's groups (PR-149), absent when they have nothing in them. */
export const GROUPS = [
  { id: "all", label: "Everything", tools: null },
  { id: "plan", label: "The plan", tools: ["session_prep", "series_titles"] },
  { id: "npcs", label: "NPCs", tools: ["instant_npc", "npc_voice"] },
  { id: "names", label: "Names", tools: ["names"] },
  { id: "improv", label: "Improv", tools: ["description", "random_table", "loot_parcel", "rumor"] },
  { id: "arcs", label: "Story arcs", tools: ["arc_suggester", "next_beat"] },
];

/** Where a run lives, and when it clears (PR-150, IS-336). */
export function whereItLives(run, now) {
  if (run.status === "pending") return "Writing…";
  if (run.status === "failed") return `Failed · ${run.error || "it did not finish"}`;
  const kept = run.kept_by;
  if (kept) {
    if (!kept.session) return "Kept for later";
    const sheet = `In ${numbered(kept.session)}’s sheet`;
    const pin = kept.pin;
    if (!pin) return sheet;
    if (pin.pinned) return `${sheet} · pinned`;
    return `${sheet} · pinned, ${spanWords(pin.start, pin.end)}`;
  }
  const clears = clearsIn(run.clears_at, now);
  const cap = clears ? clears.charAt(0).toUpperCase() + clears.slice(1) : null;
  if (run.replaced) return cap ? `Replaced · ${clears}` : "Replaced";
  return cap ?? "Kept";
}

export default function History() {
  const { id: campaignId } = useParams();
  const routed = useRouted();
  const navigate = useNavigate();
  const now = useMinute();
  const [group, setGroup] = useState("all");
  const [read, setRead] = useState({ status: "loading", rows: [], groups: null });
  const [next, setNext] = useState(null);
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(() => {
    const tools = GROUPS.find((g) => g.id === group)?.tools ?? null;
    return fetchWorkbenchHistory(campaignId, tools ? { tool_id: tools } : {})
        .then((rows) =>
          setRead((r) => {
            const list = Array.isArray(rows) ? rows : [];
            // Which groups there are comes from Everything, read once.
            const groups = r.groups ?? (tools ? null : GROUPS.filter((g) => !g.tools || list.some((x) => g.tools.includes(x.tool_id))));
            return { status: "ready", rows: list, groups };
          }),
        )
        .catch((e) => setRead((r) => ({ ...r, status: e?.status === 403 ? "blocked" : "error" })));
  }, [campaignId, group]);
  useEffect(() => {
    load();
  }, [load]);

  /* The next session, for "Insert into Session 14". */
  useEffect(() => {
    fetchCampaigns()
      .then((list) => setNext((Array.isArray(list) ? list : []).find((c) => c.id === campaignId)?.prep_session ?? null))
      .catch(() => {});
  }, [campaignId]);

  const ai = useCampaignAi(campaignId);

  /* A run in flight (PR-156): read again until it lands. */
  const running = read.rows.some((r) => r.status === "pending");
  usePoll(load, 3000, { on: running });

  const act = async (key, run, after) => {
    setBusy(key);
    try {
      const answer = await run();
      await load();
      setNotice(after ? after(answer) : null);
    } catch (e) {
      setNotice({
        kind: "warn",
        title: "That didn’t work",
        body: plainError(e, `${whyNot(e, "do that")} Nothing changed.`),
      });
    } finally {
      setBusy(null);
    }
  };

  const groups = useMemo(() => read.groups ?? GROUPS.slice(0, 1), [read.groups]);

  if (read.status === "blocked") {
    return (
      <Doc className="qb qb-prep">
        <Stop
          label="Generation history"
          voice="You have strayed from the path"
          plain="Generation history is for the GMs of this campaign."
          actions={
            <Button variant="primary" {...routed("/dashboard")}>
              {YOUR_CAMPAIGNS}
            </Button>
          }
        />
      </Doc>
    );
  }

  return (
    <Doc className="qb qb-prep qb-history" label="Prep · every session" title="Generation history">
      {read.status === "loading" && <Busy>Loading the history…</Busy>}
      {read.status === "error" && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load history"
          actions={
            <Button size="sm" onClick={load}>
              Try again
            </Button>
          }
        >
          Nothing in it has been lost.
        </Banner>
      )}
      {read.rows.some((r) => r.status === "failed") && <AiNeeds reason={ai.writing} />}
      {read.status === "ready" && groups.length > 1 && (
        <div className="row-wrap tchips filters" role="group" aria-label="Show">
          {groups.map((g) => (
            <button
              key={g.id}
              type="button"
              className="chip chip--btn"
              aria-pressed={group === g.id}
              onClick={() => setGroup(g.id)}
            >
              {g.label}
            </button>
          ))}
        </div>
      )}
      {notice && (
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
              <Button size="sm" variant="ghost" onClick={() => setNotice(null)}>
                Dismiss
              </Button>
            )
          }
        >
          {notice.body}
        </Banner>
      )}
      {read.status === "ready" &&
        (read.rows.length ? (
          <ul className="list hist">
            {read.rows.map((r) => {
              const what = r.label || toolName(r.tool_id);
              const done = r.status === "ready";
              const loose = done && !r.kept_by && !r.replaced;
              const planRun = r.tool_id === "session_prep";
              return (
                <li key={r.id}>
                  <div className="list__main">
                    <div className="list__title">
                      {toolName(r.tool_id)} <span className="faint sg__kind">· {what}</span>
                    </div>
                    <div className="hist__where">
                      {dayClock(r.created_at)} ·{" "}
                      {r.status === "pending" && <span className="spin" aria-hidden="true" />}
                      {r.status === "failed" && <Icon name="warning" />} {whereItLives(r, now)}
                    </div>
                  </div>
                  <span className="hist__acts">
                    {r.status === "failed" && (ai.on || r.tool_id === "names") && (
                      <Button
                        size="sm"
                        disabled={Boolean(ai.writing) && r.tool_id !== "names"}
                        busy={busy === `again:${r.id}`}
                        onClick={() =>
                          act(`again:${r.id}`, () => generateWorkbenchTool(campaignId, r.tool_id, r.params ?? {}, r.session_id))
                        }
                      >
                        Try again
                      </Button>
                    )}
                    {done && canReopen(r.tool_id, ai) && (
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Re-open: ${what}`}
                        onClick={() =>
                          navigate(
                            r.session_id
                              ? `/sessions/${r.session_id}/prep?reopen=${r.id}`
                              : `/campaigns/${campaignId}/planning?reopen=${r.id}`,
                          )
                        }
                      >
                        Re-open
                      </Button>
                    )}
                    {loose && !planRun && next && (
                      <Button
                        size="sm"
                        busy={busy === `insert:${r.id}`}
                        onClick={() =>
                          act(`insert:${r.id}`, () => insertPrepItem(next.id, { kind: "generation", generation_result_id: r.id }), () => ({
                            kind: "quiet",
                            title: `In ${numbered(next)}’s sheet`,
                            body: "It is kept there now, and will not clear.",
                          }))
                        }
                      >
                        Insert into {numbered(next)}
                      </Button>
                    )}
                    {planRun && r.replaced && done && r.session_id && (
                      <Button size="sm" busy={busy === `adopt:${r.id}`} onClick={() => act(`adopt:${r.id}`, () => adoptPlanDraft(r.session_id, r.id))}>
                        Use this draft
                      </Button>
                    )}
                    {!r.kept_by && r.status !== "pending" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        busy={busy === `delete:${r.id}`}
                        aria-label={`Delete: ${what}`}
                        onClick={() =>
                          act(`delete:${r.id}`, () => deleteResult(campaignId, r.id), () => ({
                            kind: "quiet",
                            title: `Deleted “${what}”`,
                            body: "It was not in any sheet.",
                            undo: () => act(`restore:${r.id}`, () => restoreResult(campaignId, r.id)),
                          }))
                        }
                      >
                        Delete
                      </Button>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="muted">{group === "all" ? "Nothing has been made yet." : "Nothing of this kind has been made yet."}</p>
        ))}
    </Doc>
  );
}
