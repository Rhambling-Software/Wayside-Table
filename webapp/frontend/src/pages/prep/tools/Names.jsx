/**
 * The Names drawer (PR-103 to PR-112, IS-343, #1257): a kind, a style, and
 * ten names from Wayside Table's own lists.
 *
 * No AI makes the names. An AI, if the campaign has one, only writes a line
 * about a name the GM picks (Describe). The set is still a `names` run (#693),
 * so it can be inserted, put on the shelf and found in History like any other
 * tool. Each name can go to the wiki on its own, with its line as the GM
 * edited it.
 */

import { useEffect, useState } from "react";
import { Banner, Busy, Button, CopyButton } from "../../../ui/index.js";
import { saveCanonicalName } from "../../../api/planning.js";
import { describeName, fetchNameStyles, makeNameSet } from "../../../api/names.js";
import { createLoreEntry } from "../../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../../entryTypes.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { SelectField } from "./bits.jsx";
import { Done, KeepIt } from "./ResultActions.jsx";
import { failure, usePrepTools } from "./PrepTools.jsx";

const KINDS = Object.entries(ENTRY_TYPE_LABELS).map(([value, label]) => ({ value, label }));
export const NAME_KINDS = KINDS.length;

function Name({ opt, kind, style, campaignId, sessionId, canDescribe, onDescription, onNoAi }) {
  const [state, setState] = useState({});
  const set = (k, v) => setState((s) => ({ ...s, [k]: v }));
  const hasLine = Boolean(opt.description);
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
        prompt: null,
        selected_name: opt.name,
        selected_description: opt.description ?? "",
        options: [{ name: opt.name, description: opt.description ?? "" }],
      });
      set("wiki", "done");
    } catch {
      set("wiki", "failed");
    }
  };
  const describe = async () => {
    set("line", "busy");
    try {
      const r = await describeName(campaignId, { kind, style, name: opt.name, pronouns: opt.pronouns });
      if (r?.description) onDescription(opt.name, r.description);
      set("line", null);
    } catch (e) {
      if (e?.status === 409) onNoAi();
      set("line", "failed");
    }
  };
  const lineLabel = state.line === "busy" ? "Writing…" : state.line === "failed" ? "Not written. Try again" : null;
  return (
    <li>
      <span className="names__name">{opt.name}</span>
      <span className="names__acts">
        {state.wiki === "done" ? (
          <Done>In the wiki as {opt.name}</Done>
        ) : (
          <button
            type="button"
            className="linkish"
            disabled={state.wiki === "busy"}
            aria-label={state.wiki === "failed" ? `Not saved. Try again: ${opt.name}` : `Save to the wiki: ${opt.name}`}
            onClick={save}
          >
            {state.wiki === "failed" ? "Not saved. Try again" : "Save to the wiki"}
          </button>
        )}
        {canDescribe && !hasLine && (
          <button
            type="button"
            className="linkish"
            disabled={state.line === "busy"}
            aria-label={lineLabel ? `${lineLabel}: ${opt.name}` : `Describe: ${opt.name}`}
            onClick={describe}
          >
            {lineLabel ?? "Describe"}
          </button>
        )}
      </span>
      {hasLine && (
        <span className="names__line">
          <textarea
            className="field"
            rows={2}
            aria-label={`Description of ${opt.name}`}
            value={opt.description}
            onChange={(e) => onDescription(opt.name, e.target.value)}
          />
          {canDescribe && (
            <button
              type="button"
              className="linkish"
              disabled={state.line === "busy"}
              aria-label={`${lineLabel ?? "Another description"}: ${opt.name}`}
              onClick={describe}
            >
              {lineLabel ?? "Another description"}
            </button>
          )}
        </span>
      )}
    </li>
  );
}

export function NamesDrawer({ reopen }) {
  const { campaignId, sessionId } = usePrepTools();
  const ai = useCampaignAi(campaignId);
  const seeded = reopen?.tool_id === "names" ? reopen : null;
  const [kind, setKind] = useState(seeded?.params?.kind ?? seeded?.params?.category ?? "npc");
  const [style, setStyle] = useState(seeded?.params?.style ?? "");
  const [stylesFor, setStyles] = useState({ kind: null, status: "loading", list: [] });
  const [aiConfigured, setAiConfigured] = useState(false);
  const [set, setSet] = useState(() =>
    seeded?.output?.options ? { options: seeded.output.options, runId: seeded.id } : null,
  );
  const [state, setState] = useState({ status: "idle", since: null, error: null });

  // The styles follow the kind; changing kind picks the first of the new list.
  useEffect(() => {
    let alive = true;
    fetchNameStyles(campaignId, kind)
      .then((r) => {
        if (!alive) return;
        const list = r?.styles ?? [];
        setStyles({ kind, status: "ready", list });
        setAiConfigured(Boolean(r?.ai_configured));
        setStyle((cur) => (list.some((s) => s.id === cur) ? cur : (list[0]?.id ?? "")));
      })
      .catch(() => {
        if (alive) setStyles({ kind, status: "failed", list: [] });
      });
    return () => {
      alive = false;
    };
  }, [campaignId, kind]);

  const go = async () => {
    setState({ status: "busy", since: Date.now(), error: null });
    try {
      const r = await makeNameSet(campaignId, sessionId, { kind, style });
      setSet({ options: r.options ?? [], runId: r.result_id ?? null });
      setState({ status: "done", since: null, error: null });
    } catch (e) {
      setState({ status: "failed", since: null, error: failure(e) });
    }
  };

  const describe = (name, description) =>
    setSet((s) => ({ ...s, options: s.options.map((o) => (o.name === name ? { ...o, description } : o)) }));

  const options = set?.options ?? [];
  const text = options.map((o) => (o.description ? `${o.name} — ${o.description}` : o.name)).join("\n");
  // Styles belong to the kind they were fetched for; until they arrive for this one, it is loading.
  const styles = stylesFor.kind === kind ? stylesFor : { status: "loading", list: [] };
  const none = styles.status === "ready" && styles.list.length === 0;
  // The two kinds with no names yet, said in the plural (lane 6l).
  const kindWord = { concept: "concepts", quest: "quests" }[kind] ?? (ENTRY_TYPE_LABELS[kind] ?? "this kind").toLowerCase();
  const styleOptions = none
    ? [{ value: "", label: "None yet" }]
    : styles.status === "loading"
      ? [{ value: "", label: "Loading…" }]
      : styles.list.map((s) => ({ value: s.id, label: s.label }));
  const blurb = styles.list.find((s) => s.id === style)?.blurb;
  return (
    <>
      <div className="names__pick">
        <SelectField
          label="Kind of name"
          value={kind}
          onChange={(v) => {
            setKind(v);
            setStyle("");
            setSet(null);
            setState({ status: "idle", since: null, error: null });
          }}
          options={KINDS}
        />
        <SelectField
          label="Style"
          value={style}
          onChange={(v) => {
            setStyle(v);
            setSet(null);
          }}
          options={styleOptions}
          disabled={none || styles.status !== "ready"}
        />
      </div>
      {blurb && <p className="drawer__sub">{blurb}</p>}
      {styles.status === "failed" && (
        <Banner kind="warn" title="That didn’t work">
          The styles didn’t load. Close the drawer and open it again.
        </Banner>
      )}
      {none ? (
        <p className="names__empty">Wayside Table has no names for {kindWord} yet.</p>
      ) : (
        <>
          <div className="drawer__acts">
            <Button size="sm" variant="primary" busy={state.status === "busy"} disabled={!style} onClick={go}>
              {options.length ? "Another set" : "Get names"}
            </Button>
          </div>
          {state.status === "busy" && <Busy since={state.since}>Getting names…</Busy>}
          {state.status === "failed" && (
            <Banner
              kind="warn"
              title="That didn’t work"
              actions={
                <Button size="sm" onClick={go}>
                  Try again
                </Button>
              }
            >
              {state.error}
            </Banner>
          )}
          {options.length > 0 && (
            <>
              <ul className="drawer__rows names__rows">
                {options.map((o) => (
                  <Name
                    key={o.name}
                    opt={o}
                    kind={kind}
                    style={style}
                    campaignId={campaignId}
                    sessionId={sessionId}
                    canDescribe={aiConfigured && ai.on && !ai.writing}
                    onDescription={describe}
                    onNoAi={() => setAiConfigured(false)}
                  />
                ))}
              </ul>
              <div className="drawer__acts res__acts">
                <KeepIt runId={set.runId} what={`${ENTRY_TYPE_LABELS[kind] ?? "Names"} names`} />
                <CopyButton text={text} size="sm" variant="ghost" refused="Could not copy" />
              </div>
            </>
          )}
        </>
      )}
    </>
  );
}
