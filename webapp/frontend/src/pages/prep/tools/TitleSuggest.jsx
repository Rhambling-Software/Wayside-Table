/**
 * Suggest a title (IS-342, PR-042 to PR-044): the old Series Titles tool as a
 * pressed button beside a recurring session's heading. It suggests from the
 * previous session in the series, so the first of a series has nothing to
 * suggest from and says so; the form for writing your own is always there.
 *
 * Absent on a one-off — there is no series to title from (IS-342).
 */

import { useEffect, useState } from "react";
import { Button } from "../../../ui/index.js";
import { updateSession } from "../../../api/sessions.js";
import { RunState } from "./bits.jsx";
import { Done } from "./ResultActions.jsx";
import { usePrepTools } from "./PrepTools.jsx";
import { useToolRun } from "./useToolRun.js";

function Suggestion({ s, onUse }) {
  const [state, setState] = useState("idle");
  const use = async () => {
    setState("busy");
    try {
      await onUse(s.title, s.description ?? "");
      setState("done");
    } catch {
      setState("failed");
    }
  };
  return (
    <li>
      <div className="list__main">
        <div className="list__title">{s.title}</div>
        {s.description && <div className="list__sub">{s.description}</div>}
      </div>
      <span className="list__end">
        {state === "done" ? (
          <Done>Titled this session</Done>
        ) : state === "failed" ? (
          <span className="res__fail" role="alert">
            Not saved.{" "}
            <button type="button" className="linkish" onClick={use}>
              Try again
            </button>
          </span>
        ) : (
          <Button size="sm" busy={state === "busy"} onClick={use}>
            Use this title
          </Button>
        )}
      </span>
    </li>
  );
}

function OwnTitle({ onUse }) {
  const [title, setTitle] = useState("");
  const [line, setLine] = useState("");
  const [state, setState] = useState({ busy: false, error: null, done: false });
  const save = async (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setState({ busy: false, error: "Give the session a title.", done: false });
      return;
    }
    setState({ busy: true, error: null, done: false });
    try {
      await onUse(title.trim(), line.trim());
      setState({ busy: false, error: null, done: true });
    } catch (err) {
      setState({ busy: false, error: err?.message || "Wayside Table couldn’t save it. Try again.", done: false });
    }
  };
  return (
    <form className="drawer__res titles__form" onSubmit={save}>
      <label className="res__label">
        <span>Title</span>
        <input className="field" value={title} maxLength={200} aria-invalid={state.error ? true : undefined} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <label className="res__label">
        <span>A line to go with it</span>
        <input className="field" value={line} placeholder="Optional" onChange={(e) => setLine(e.target.value)} />
      </label>
      {state.error && (
        <p className="res__fail" role="alert">
          {state.error}
        </p>
      )}
      <span className="drawer__acts">
        {state.done ? (
          <Done>Titled this session</Done>
        ) : (
          <Button type="submit" size="sm" busy={state.busy}>
            Save the title
          </Button>
        )}
      </span>
    </form>
  );
}

export function TitleSuggestions() {
  const { campaignId, sessionId, refresh } = usePrepTools();
  const run = useToolRun({ campaignId, sessionId, toolId: "series_titles" });
  // Pressing the button is asking: the suggestions are made as it opens.
  const { go } = run;
  useEffect(() => {
    go({ session_id: sessionId });
  }, [go, sessionId]);
  const use = async (title, description) => {
    await updateSession(sessionId, { title, description });
    await refresh();
  };
  const suggestions = run.output?.suggestions ?? [];
  return (
    <div className="titles">
      <RunState run={run} onRetry={() => run.go({ session_id: sessionId })} busyWords="Looking at the last session…" />
      {run.status === "done" &&
        (suggestions.length ? (
          <ul className="list titles__list">
            {suggestions.map((s, i) => (
              <Suggestion key={`${s.title}-${i}`} s={s} onUse={use} />
            ))}
          </ul>
        ) : (
          <p className="muted">Nothing to suggest from yet: this is the first session of the series.</p>
        ))}
      <OwnTitle onUse={use} />
    </div>
  );
}
