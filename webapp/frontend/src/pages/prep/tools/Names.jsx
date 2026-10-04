/**
 * The Names drawer (PR-103 to PR-112, IS-343): a kind, a feel if you want
 * one, and names with a line each.
 *
 * With no feel it serves a ready-made set, warmed in the background once a
 * session (PR-003, PR-008), and says so with the Ready-made chip; with a
 * feel it makes four. Either way the set is a `names` run now (#693), so it
 * can be inserted, put on the shelf and found in History like any other tool.
 * Each name can go to the wiki on its own, with its line as the GM edited
 * it, and can have another line.
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Busy, Button } from "../../../ui/index.js";
import { getCachedNameOptions, saveCanonicalName, triggerNamePrefetch } from "../../../api/planning.js";
import { generateNameOptions } from "../../../api/sessions.js";
import { createLoreEntry } from "../../../api/campaigns.js";
import { generateWorkbenchTool } from "../../../api/workbench.js";
import { ENTRY_TYPE_LABELS } from "../../../entryTypes.js";
import { SelectField, TextField } from "./bits.jsx";
import { CopyButton, Done, KeepIt } from "./ResultActions.jsx";
import { failure, usePrepTools } from "./PrepTools.jsx";

const KINDS = Object.entries(ENTRY_TYPE_LABELS).map(([value, label]) => ({ value, label }));
export const NAME_KINDS = KINDS.length;

/**
 * A set of names with a feel. On a sheet it is the session's name tool; on
 * Planning there is no session, so it is the same tool run for the campaign.
 */
async function makeNames(campaignId, sessionId, body) {
  if (sessionId) return generateNameOptions(sessionId, body);
  const run = await generateWorkbenchTool(campaignId, "names", body);
  return { options: run.output?.options ?? [], result_id: run.id };
}

function Name({ opt, kind, feel, campaignId, sessionId, onDescription, onReroll }) {
  const [state, setState] = useState({});
  const set = (k, v) => setState((s) => ({ ...s, [k]: v }));
  const save = async () => {
    set("wiki", "busy");
    try {
      // With no session (Planning) it is a plain new article; a session's
      // canonical names are only written from its sheet (survey §3.2).
      if (!sessionId) {
        await createLoreEntry(campaignId, { entry_type: kind, title: opt.name, body: opt.description ?? "" });
        set("wiki", "done");
        return;
      }
      await saveCanonicalName(sessionId, {
        category: kind,
        prompt: feel || null,
        selected_name: opt.name,
        selected_description: opt.description ?? "",
        options: [{ name: opt.name, description: opt.description ?? "" }],
      });
      set("wiki", "done");
    } catch {
      set("wiki", "failed");
    }
  };
  const reroll = async () => {
    set("reroll", "busy");
    try {
      await onReroll(opt);
      set("reroll", null);
    } catch {
      set("reroll", "failed");
    }
  };
  return (
    <li>
      <b>{opt.name}</b>
      <textarea
        className="field"
        rows={2}
        aria-label={`Description of ${opt.name}`}
        value={opt.description ?? ""}
        onChange={(e) => onDescription(opt.name, e.target.value)}
      />
      <span className="drawer__acts">
        {state.wiki === "done" ? (
          <Done>In the wiki as {opt.name}</Done>
        ) : (
          <button type="button" className="linkish linkish--block" disabled={state.wiki === "busy"} onClick={save}>
            {state.wiki === "failed" ? "Not saved. Try again" : "Save to the wiki"}
          </button>
        )}
        <button type="button" className="linkish linkish--block" disabled={state.reroll === "busy"} onClick={reroll}>
          {state.reroll === "busy" ? "Writing…" : state.reroll === "failed" ? "Not rewritten. Try again" : "Another description"}
        </button>
      </span>
    </li>
  );
}

export function NamesDrawer({ reopen }) {
  const { campaignId, sessionId } = usePrepTools();
  const seeded = reopen?.tool_id === "names" ? reopen : null;
  const [kind, setKind] = useState(seeded?.params?.category ?? "npc");
  const [feel, setFeel] = useState(seeded?.params?.prompt ?? "");
  const [set, setSet] = useState(() =>
    seeded?.output?.options ? { options: seeded.output.options, runId: seeded.id, cached: false } : null,
  );
  const [state, setState] = useState({ status: "idle", since: null, error: null, notReady: false });
  const warmed = useRef(false);

  // Once a session (PR-008): warm the ready-made sets while the GM reads.
  useEffect(() => {
    if (warmed.current) return;
    warmed.current = true;
    triggerNamePrefetch(campaignId).catch(() => {});
  }, [campaignId]);

  const go = async () => {
    const custom = feel.trim();
    setState({ status: "busy", since: Date.now(), error: null, notReady: false });
    try {
      const r = custom
        ? await makeNames(campaignId, sessionId, { category: kind, prompt: custom, count: 4 })
        : await getCachedNameOptions(campaignId, kind, sessionId);
      setSet({ options: r.options ?? [], runId: r.result_id ?? null, cached: Boolean(r.cached) });
      setState({ status: "done", since: null, error: null, notReady: false });
    } catch (e) {
      // A ready-made set that cannot be made (no model) is its own sentence
      // (PR-112): a feel still works, if more slowly.
      setState({ status: "failed", since: null, error: failure(e), notReady: !custom && e?.status === 503 });
    }
  };

  const describe = (name, description) =>
    setSet((s) => ({ ...s, options: s.options.map((o) => (o.name === name ? { ...o, description } : o)) }));
  const reroll = async (opt) => {
    const r = await makeNames(campaignId, sessionId, {
      category: kind,
      prompt: `Generate a description for: ${opt.name}.`,
      count: 3,
    });
    const fresh = r.options?.[0]?.description;
    if (fresh) describe(opt.name, fresh);
  };

  const options = set?.options ?? [];
  const text = options.map((o) => (o.description ? `${o.name} — ${o.description}` : o.name)).join("\n");
  const custom = Boolean(feel.trim());
  return (
    <>
      <span className="row-wrap">
        <SelectField label="Kind of name" value={kind} onChange={(v) => { setKind(v); setSet(null); }} options={KINDS} />
        {set?.cached && <span className="chip">Ready-made</span>}
      </span>
      <TextField label="A feel, if you want one" value={feel} onChange={setFeel} placeholder="assay clerks, careful and underpaid" />
      <div className="drawer__acts">
        <Button size="sm" variant="primary" busy={state.status === "busy"} onClick={go}>
          {custom ? "Make four" : options.length ? "Another set" : "Get names"}
        </Button>
      </div>
      {state.status === "busy" && (
        <Busy since={state.since} usually={custom ? "usually a few seconds" : "a few seconds, once a session"}>
          {custom ? "Writing…" : "Getting a ready-made set…"}
        </Busy>
      )}
      {state.status === "failed" &&
        (state.notReady ? (
          <Banner kind="quiet" title="Names not ready">
            Ready-made names are not available right now. A feel still works; the first one takes a little longer.
          </Banner>
        ) : (
          <Banner
            kind="warn"
            title="That did not work"
            actions={
              <Button size="sm" onClick={go}>
                Try again
              </Button>
            }
          >
            {state.error} Nothing you typed is lost.
          </Banner>
        ))}
      {options.length > 0 && (
        <>
          <ul className="drawer__rows">
            {options.map((o) => (
              <Name
                key={o.name}
                opt={o}
                kind={kind}
                feel={feel.trim()}
                campaignId={campaignId}
                sessionId={sessionId}
                onDescription={describe}
                onReroll={reroll}
              />
            ))}
          </ul>
          <div className="drawer__acts res__acts">
            <KeepIt runId={set.runId} what={`${ENTRY_TYPE_LABELS[kind] ?? "Names"} names`} />
            <CopyButton text={text} />
          </div>
        </>
      )}
    </>
  );
}
