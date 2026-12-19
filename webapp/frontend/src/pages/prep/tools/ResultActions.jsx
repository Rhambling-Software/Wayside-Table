/**
 * Where a result goes, drawn once for every tool (the drawing's `resActs`,
 * PR-139 to PR-142, TB-082 to TB-085).
 *
 *   Insert into sheet   kept in this sheet, for good (D39) — the primary
 *   Add to shelf        this session's shelf, in a scene or none (IS-341)
 *   Append to X         only when an article was the subject (PR-141)
 *   Save to the wiki    a new article: a title and a kind (PR-140)
 *   Copy                "Copied" (PR-142)
 *
 * Each says what happened in its own place — "In the sheet", "On the shelf",
 * "In the wiki as …", "A draft of Odile Marsh is waiting for you" — and a
 * failure says so beside the button that failed, with Try again, and nothing
 * else on the row changes (TB-083).
 */

import { useState } from "react";
import { Button, Icon, Select } from "../../../ui/index.js";
import { createLoreEntry, startAppendDraft } from "../../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../../entryTypes.js";
import { AddToShelf } from "../AddToShelf.jsx";
import { keepWords, usePrepTools } from "./PrepTools.jsx";

const KINDS = Object.entries(ENTRY_TYPE_LABELS).map(([value, label]) => ({ value, label }));

export function Done({ children }) {
  return (
    <span className="ins__state" role="status">
      <Icon name="good" /> {children}
    </span>
  );
}

export function Failed({ children, onRetry }) {
  return (
    <span className="res__fail" role="alert">
      <Icon name="warning" /> {children}{" "}
      <button type="button" className="linkish" onClick={onRetry}>
        Try again
      </button>
    </span>
  );
}

/** Save to the wiki: a new article, named and kinded here (PR-140). */
export function SaveToWiki({ text, title: initialTitle = "", kind: initialKind = "concept", label = "Save to the wiki", linkish = false, fields = null }) {
  const { campaignId, routed } = usePrepTools();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(initialTitle);
  const [kind, setKind] = useState(initialKind);
  const [state, setState] = useState({ busy: false, error: null, saved: null });

  if (state.saved) {
    return (
      <span className="ins__state" role="status">
        <Icon name="good" /> In the wiki as{" "}
        <a {...routed(`/campaigns/${campaignId}/wiki/${state.saved.id}`)}>{state.saved.title}</a>
      </span>
    );
  }
  if (!open) {
    return linkish ? (
      <button type="button" className="linkish linkish--block" onClick={() => setOpen(true)}>
        {label}
      </button>
    ) : (
      <Button size="sm" onClick={() => setOpen(true)}>
        {label}
      </Button>
    );
  }
  const save = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setState({ busy: false, error: "Give the article a title.", saved: null });
      return;
    }
    setState({ busy: true, error: null, saved: null });
    try {
      const entry = await createLoreEntry(campaignId, { entry_type: kind, title: title.trim(), body: text, ...fields });
      setState({ busy: false, error: null, saved: entry });
    } catch (err) {
      setState({ busy: false, error: err?.message || "Quest Board couldn’t save it. Try again.", saved: null });
    }
  };
  return (
    <form className="res__form" onSubmit={save}>
      <label className="res__label">
        <span>Title</span>
        <input
          className="field"
          value={title}
          maxLength={200}
          aria-invalid={state.error ? true : undefined}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      <Select label="Kind" value={kind} options={KINDS} onChange={(e) => setKind(e.target.value)} />
      {state.error && (
        <p className="res__fail" role="alert">
          {state.error}
        </p>
      )}
      <span className="drawer__acts">
        <Button type="submit" size="sm" variant="primary" busy={state.busy}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </span>
    </form>
  );
}

/** Copy, and "Copied" (PR-142). */
export function CopyButton({ text, linkish = false }) {
  const [said, setSaid] = useState(null);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("Could not copy");
    }
  };
  if (said) {
    return (
      <span className="ins__state" role="status">
        {said === "Copied" && <Icon name="good" />} {said}
      </span>
    );
  }
  return linkish ? (
    <button type="button" className="linkish linkish--block" onClick={copy}>
      Copy
    </button>
  ) : (
    <Button size="sm" variant="ghost" onClick={copy}>
      Copy
    </Button>
  );
}

/** Append to an article, as a draft to review (PR-141). */
function AppendTo({ target, text }) {
  const { campaignId, routed } = usePrepTools();
  const [state, setState] = useState("idle");
  if (state === "done") {
    return (
      <span className="ins__state" role="status">
        <Icon name="good" /> A draft of {target.title} is waiting for you.{" "}
        <a {...routed(`/campaigns/${campaignId}/wiki/${target.entryId}/draft`)}>Review it</a>
      </span>
    );
  }
  const append = async () => {
    setState("busy");
    try {
      await startAppendDraft(campaignId, target.entryId, text);
      setState("done");
    } catch {
      setState("failed");
    }
  };
  if (state === "failed") return <Failed onRetry={append}>{target.title} has a draft waiting already, or Quest Board couldn’t save it.</Failed>;
  return (
    <Button size="sm" busy={state === "busy"} onClick={append}>
      Append to {target.title}
    </Button>
  );
}

/**
 * Insert into sheet and Add to shelf for one run: what every tool's row
 * starts with, and what Names and Rumours use for the whole set.
 */
export function KeepIt({ runId, what, all = false, shelfLabel = "Add to shelf" }) {
  const ctx = usePrepTools();
  const { insert, addToShelf, scenes, newScene } = ctx;
  const words = keepWords(ctx);
  const insertLabel = all ? words.all : words.button;
  const [kept, setKept] = useState("idle");
  const [shelved, setShelved] = useState("idle");
  const [scene, setScene] = useState(null);

  const doInsert = async () => {
    setKept("busy");
    try {
      await insert({ kind: "generation", generation_result_id: runId });
      setKept("done");
    } catch {
      setKept("failed");
    }
  };
  const doShelve = async (sceneId = scene) => {
    setScene(sceneId);
    setShelved("busy");
    try {
      await addToShelf({ card_kind: "generation", generation_result_id: runId, scene_id: sceneId });
      setShelved("done");
    } catch {
      setShelved("failed");
    }
  };

  if (!runId) return null;
  return (
    <>
      {kept === "done" ? (
        <Done>{words.done}</Done>
      ) : kept === "failed" ? (
        <Failed onRetry={doInsert}>Not kept.</Failed>
      ) : (
        <Button size="sm" variant="primary" busy={kept === "busy"} onClick={doInsert}>
          {insertLabel}
        </Button>
      )}
      {!addToShelf ? null : shelved === "done" ? (
        <Done>On the shelf</Done>
      ) : shelved === "failed" ? (
        <Failed onRetry={() => doShelve()}>Not added to the shelf.</Failed>
      ) : (
        <AddToShelf
          inline
          what={what}
          label={shelfLabel}
          scenes={scenes}
          busy={shelved === "busy"}
          onAdd={doShelve}
          onNewScene={newScene}
        />
      )}
    </>
  );
}

/**
 * The whole row. `wiki` is false for a tool that saves to the wiki per item
 * instead (Loot, Names); `append` is the article the tool was pointed at.
 * `wikiFields` replace the plain text with a page's own fields (an NPC's
 * pronouns, facts and GM block). `children` go before Save to the wiki — Instant NPC's "Save as a page,
 * with a block" (IS-432).
 */
export function ResultActions({ runId, what, text, title, kind, append = null, wiki = true, copy = true, wikiFields = null, children }) {
  return (
    <div className="drawer__acts res__acts">
      <KeepIt runId={runId} what={what} />
      {append && <AppendTo target={append} text={text} />}
      {children}
      {wiki && <SaveToWiki text={text} title={title} kind={kind} fields={wikiFields} />}
      {copy && <CopyButton text={text} />}
    </div>
  );
}
