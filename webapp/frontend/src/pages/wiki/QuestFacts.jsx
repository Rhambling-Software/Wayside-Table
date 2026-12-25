/**
 * A quest page's own facts, and the GM's editor for them (#925, D242; the
 * drawing is lane6d `quests`, IS-100 to IS-104, PR-077).
 *
 * Status, main or side, who gave it, the reward, the sessions it started and
 * ended in, and its objectives. The server sends only the objectives this
 * reader may see (a hidden one is GM-only), so nothing here filters. Changing
 * the status leaves a line on the page's timeline (IS-104), so a save asks
 * the article to read the page again.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import {
  Button,
  Check,
  Chip,
  Field,
  Form,
  FormActions,
  InlineError,
  Modal,
  Select,
  Textarea,
  useAsync,
} from "../../ui/index.js";
import { fetchQuestDetails, updateQuestDetails } from "../../api/planning.js";
import { fetchLoreEntries } from "../../api/campaigns.js";
import { sessionLabel } from "../../vocabulary.js";
import "./QuestFacts.css";

const STATUS = {
  rumored: { label: "Rumor", kind: "warn" },
  active: { label: "Active", kind: "on" },
  completed: { label: "Completed", kind: "default" },
  failed: { label: "Failed", kind: "default" },
  abandoned: { label: "Abandoned", kind: "default" },
};
const STATUS_ORDER = ["rumored", "active", "completed", "failed", "abandoned"];

const sessionOf = (id, sessions) => (id ? (sessions ?? []).find((s) => s.id === id) : null);
const sessionWords = (id, sessions) => {
  const s = sessionOf(id, sessions);
  return s ? sessionLabel(s) : null;
};

function QuestEditor({ campaignId, entryId, details, sessions, pages, onSaved, onCancel }) {
  const [status, setStatus] = useState(details.status);
  const [main, setMain] = useState(details.main);
  const [giver, setGiver] = useState(details.giver?.id ?? "");
  const [giverNote, setGiverNote] = useState(details.giver_note ?? "");
  const [reward, setReward] = useState(details.reward ?? "");
  const [started, setStarted] = useState(details.started_session_id ?? "");
  const [ended, setEnded] = useState(details.ended_session_id ?? "");
  const [objectives, setObjectives] = useState(
    details.objectives.map((o) => ({
      key: o.id,
      text: o.text,
      done: o.done_session_id ?? "",
      hidden: o.audience?.kind === "gm",
    })),
  );
  const save = useAsync(async () => {
    const saved = await updateQuestDetails(campaignId, entryId, {
      status,
      main,
      giver_entry_id: giver || null,
      giver_note: giverNote.trim() || null,
      reward: reward.trim() || null,
      started_session_id: started || null,
      ended_session_id: ended || null,
      objectives: objectives
        .filter((o) => o.text.trim())
        .map((o) => ({
          text: o.text.trim(),
          done_session_id: o.done || null,
          audience: { kind: o.hidden ? "gm" : "table" },
        })),
    });
    onSaved(saved);
  });
  const sessionOptions = [
    { value: "", label: "Not yet" },
    ...(sessions ?? []).map((s) => ({ value: s.id, label: `${sessionLabel(s)}${s.title && s.number != null ? ` · ${s.title}` : ""}` })),
  ];
  const change = (i, patch) => setObjectives((list) => list.map((o, j) => (j === i ? { ...o, ...patch } : o)));
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        save.run();
      }}
    >
      <Select
        label="Status"
        value={status}
        onChange={(e) => setStatus(e.target.value)}
        options={STATUS_ORDER.map((s) => ({ value: s, label: STATUS[s].label }))}
      />
      <Check label="A main quest" checked={main} onChange={setMain} />
      <Select
        label="Given by"
        value={giver}
        onChange={(e) => setGiver(e.target.value)}
        options={[{ value: "", label: "Nobody named" }, ...pages.map((p) => ({ value: p.id, label: p.title }))]}
      />
      <Field label="How they gave it (if you like)" value={giverNote} onChange={(e) => setGiverNote(e.target.value)} />
      <Textarea
        label="Reward"
        hint="What the table was promised. Keep the truth in a GM block on the page."
        value={reward}
        onChange={(e) => setReward(e.target.value)}
        rows={2}
      />
      <div className="qfacts__two">
        <Select label="Started in" value={started} onChange={(e) => setStarted(e.target.value)} options={sessionOptions} />
        <Select label="Ended in" value={ended} onChange={(e) => setEnded(e.target.value)} options={sessionOptions} />
      </div>
      <fieldset className="qfacts__objs">
        <legend className="form__lab">Objectives</legend>
        {objectives.map((o, i) => (
          <div className="qfacts__obj" key={o.key}>
            <Field label={`Objective ${i + 1}`} value={o.text} onChange={(e) => change(i, { text: e.target.value })} />
            <Select label="Done in" value={o.done} onChange={(e) => change(i, { done: e.target.value })} options={sessionOptions} />
            <Check label="GMs only" checked={o.hidden} onChange={(v) => change(i, { hidden: v })} />
            <Button size="sm" variant="ghost" onClick={() => setObjectives((list) => list.filter((_, j) => j !== i))}>
              Remove objective {i + 1}
            </Button>
          </div>
        ))}
        <Button
          size="sm"
          variant="ghost"
          onClick={() => setObjectives((list) => [...list, { key: `new-${list.length}-${Date.now()}`, text: "", done: "", hidden: false }])}
        >
          + An objective
        </Button>
      </fieldset>
      {save.failed && <InlineError onRetry={save.retry}>It wasn&rsquo;t saved. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          Save the quest
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

export default function QuestFacts({ campaignId, entryId, isGm, sessions, onChanged }) {
  const [state, setState] = useState({ id: null, details: null, failed: false });
  const [editing, setEditing] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [pages, setPages] = useState([]);
  const edit = () => {
    setEditing(true);
    // Who gave it is a page; the list is read when the editor opens.
    fetchLoreEntries(campaignId, {}, { cache: false })
      .then((list) =>
        setPages((Array.isArray(list) ? list : list?.items ?? []).filter((p) => p.id !== entryId && p.entry_type !== "quest")),
      )
      .catch(() => setPages([]));
  };
  useEffect(() => {
    let alive = true;
    fetchQuestDetails(campaignId, entryId)
      .then((d) => alive && setState({ id: entryId, details: d, failed: false }))
      .catch(() => alive && setState({ id: entryId, details: null, failed: true }));
    return () => {
      alive = false;
    };
  }, [campaignId, entryId, attempt]);

  const details = state.id === entryId ? state.details : null;
  if (state.id === entryId && state.failed) {
    return <InlineError onRetry={() => setAttempt((n) => n + 1)}>The quest’s status and objectives didn’t load.</InlineError>;
  }
  if (!details) return null;
  const st = STATUS[details.status] ?? { label: details.status, kind: "default" };
  const started = sessionWords(details.started_session_id, sessions);
  const ended = sessionWords(details.ended_session_id, sessions);

  return (
    <section className="qfacts" aria-label="The quest">
      <div className="qfacts__head">
        <Chip kind={st.kind}>{st.label}</Chip>
        <span className="faint">{details.main ? "A main quest" : "A side quest"}</span>
        {isGm && (
          <Button size="sm" onClick={edit}>
            Edit the quest
          </Button>
        )}
      </div>
      <dl className="qfacts__facts">
        {details.giver && (
          <>
            <dt>Given by</dt>
            <dd>
              <Link to={`/campaigns/${campaignId}/wiki/${details.giver.id}`}>{details.giver.title}</Link>
              {details.giver_note ? <span className="faint"> · {details.giver_note}</span> : null}
            </dd>
          </>
        )}
        {details.reward && (
          <>
            <dt>Reward</dt>
            <dd>{details.reward}</dd>
          </>
        )}
        {started && (
          <>
            <dt>Started</dt>
            <dd>{started}</dd>
          </>
        )}
        {ended && (
          <>
            <dt>Ended</dt>
            <dd>{ended}</dd>
          </>
        )}
      </dl>
      {details.objectives.length > 0 && (
        <>
          <h3 className="qfacts__h">Objectives</h3>
          <ul className="qfacts__list">
            {details.objectives.map((o) => {
              const done = sessionWords(o.done_session_id, sessions);
              return (
                <li key={o.id} className={o.done_session_id ? "qfacts__done" : undefined}>
                  <span className="qfacts__mark" aria-hidden="true">
                    {o.done_session_id ? "✓" : "○"}
                  </span>
                  <span>
                    {o.text}
                    {o.done_session_id && <span className="faint"> · done{done ? ` in ${done}` : ""}</span>}
                    {o.audience?.kind === "gm" && (
                      <>
                        {" "}
                        <Chip kind="gm">GMs only</Chip>
                      </>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
      <Modal open={editing} onClose={() => setEditing(false)} title="Edit the quest">
        {editing && (
          <QuestEditor
            campaignId={campaignId}
            entryId={entryId}
            details={details}
            sessions={sessions}
            pages={pages}
            onSaved={(saved) => {
              setState({ id: entryId, details: saved, failed: false });
              setEditing(false);
              onChanged?.();
            }}
            onCancel={() => setEditing(false)}
          />
        )}
      </Modal>
    </section>
  );
}
