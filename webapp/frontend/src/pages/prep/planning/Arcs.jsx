/**
 * Story arcs, edited where they live (IS-351, PR-047 to PR-058, PR-019, PR-053,
 * PR-054): the Arc Board's successor on Planning.
 *
 * - **Reordering moves an arc either way** (PR-053). The handle is a button:
 *   the arrow keys move the arc and say where it went (WCAG 2.5.7's
 *   alternative to dragging, D117's pattern), and Move up and Move down are
 *   there for a pointer.
 * - **Editing is in place**: title, where it stands, notes; Save, Cancel, and
 *   Delete in the row being edited.
 * - **Delete asks nothing and has an Undo** (D12's third tier, PR-019): the
 *   server keeps a deleted arc until the undo is no longer offered.
 * - **A change that fails says so against the arcs**, and what was typed stays
 *   (PR-054).
 * - **An arc somebody else changed meanwhile isn't written over** (#1633):
 *   what was typed stays until their version is asked for.
 * - **Suggest arcs** is the arc suggester, with each suggestion to Accept.
 */

import { useId, useState } from "react";
import { Banner, Button, Icon, Section } from "../../../ui/index.js";
import { createArc, deleteArc, reorderArcs, restoreArc, updateArc } from "../../../api/planning.js";
import { whyNot } from "../../../utils/plainError.js";
import { useEditToken } from "../../session/useEditToken.js";
import { useCampaignAi } from "../../../hooks/useCampaignAi.js";
import { ArcSuggester } from "../tools/ArcsQuests.jsx";

export const ARC_STATUS = [
  { value: "planned", label: "Planned" },
  { value: "active", label: "Active" },
  { value: "concluded", label: "Concluded" },
];
const statusWord = (s) => ARC_STATUS.find((x) => x.value === s)?.label ?? s;

const contentOf = (arc) => JSON.stringify([arc?.title, arc?.status, arc?.notes ?? ""]);

function ArcForm({ arc, busy, onSave, onCancel, onDelete }) {
  // The page reads the arcs again while this is open: saved against the
  // version whose words these boxes started from.
  const { token } = useEditToken(contentOf(arc), arc?.updated_at);
  const [title, setTitle] = useState(arc?.title ?? "");
  const [status, setStatus] = useState(arc?.status ?? "planned");
  const [notes, setNotes] = useState(arc?.notes ?? "");
  const [error, setError] = useState(null);
  const errId = useId();
  const save = (e) => {
    e.preventDefault();
    if (!title.trim()) {
      setError("Give the arc a title.");
      return;
    }
    setError(null);
    onSave({ title: title.trim(), status, notes: notes.trim() || null, ...(arc ? { expected_updated_at: token } : {}) });
  };
  return (
    <form className="arcform" onSubmit={save}>
      <label className="res__label">
        <span>Title</span>
        <input
          className="field"
          value={title}
          maxLength={200}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errId : undefined}
          onChange={(e) => setTitle(e.target.value)}
        />
      </label>
      {error && (
        <p className="tfield__err" role="alert" id={errId}>
          {error}
        </p>
      )}
      <label className="res__label">
        <span>Where it stands</span>
        <select className="field arcform__status" value={status} onChange={(e) => setStatus(e.target.value)}>
          {ARC_STATUS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
      </label>
      <label className="res__label">
        <span>Notes</span>
        <textarea className="field" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <span className="drawer__acts">
        <Button type="submit" size="sm" variant="primary" busy={busy}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        {onDelete && (
          <>
            <span className="grow" />
            <Button size="sm" variant="ghost" onClick={onDelete}>
              Delete
            </Button>
          </>
        )}
      </span>
    </form>
  );
}

export function Arcs({ campaignId, arcs: given, onChanged }) {
  const [order, setOrder] = useState(null); // an optimistic order, until the read catches up
  const [editing, setEditing] = useState(null); // arc id | "new"
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const [failed, setFailed] = useState(null); // { again, error, what }
  const [clash, setClash] = useState(false); // somebody else changed the arc being edited
  const [reads, setReads] = useState(0); // a new form for each time theirs is loaded
  const [said, setSaid] = useState("");
  const [suggesting, setSuggesting] = useState(false);
  const ai = useCampaignAi(campaignId);

  const arcs = order ? order.map((id) => given.find((a) => a.id === id)).filter(Boolean) : given;

  const edit = (which) => {
    setEditing(which);
    setClash(false);
  };

  /* `what` finishes "Wayside Table couldn’t …"; `after` is what follows once it
     has worked, at the first try or at a later one (#1753). */
  const attempt = async (what, fn, after) => {
    setBusy(true);
    setFailed(null);
    setClash(false);
    try {
      await fn();
      after?.();
    } catch (error) {
      if (error?.status === 409) setClash(true);
      else setFailed({ again: () => attempt(what, fn, after), error, what });
    } finally {
      setBusy(false);
    }
  };

  const move = async (arc, by) => {
    const ids = arcs.map((a) => a.id);
    const from = ids.indexOf(arc.id);
    const to = from + by;
    if (to < 0 || to >= ids.length) return;
    ids.splice(from, 1);
    ids.splice(to, 0, arc.id);
    setOrder(ids);
    setSaid(`${arc.title} moved to ${to + 1} of ${ids.length}.`);
    await attempt(`move “${arc.title}”`, async () => {
      await reorderArcs(campaignId, ids);
      await onChanged();
    });
    // Back to the server's order either way: the new one when it saved, the
    // old one when it did not (and the banner says so).
    setOrder(null);
    // Focus follows the arc it moved: the handle is drawn again in its new place.
    requestAnimationFrame(() => document.getElementById(`arc-grip-${arc.id}`)?.focus());
  };

  const loadTheirs = async () => {
    await onChanged();
    setReads((n) => n + 1);
    setClash(false);
  };

  const remove = async (arc) => {
    const gone = () => {
      edit(null);
      setNotice({
        title: `Deleted “${arc.title}”`,
        body: "Its notes went with it.",
        undo: async () => {
          setNotice(null);
          await attempt(`put “${arc.title}” back`, async () => {
            await restoreArc(campaignId, arc.id);
            await onChanged();
          });
        },
      });
    };
    await attempt(
      `delete “${arc.title}”`,
      async () => {
        await deleteArc(campaignId, arc.id);
        await onChanged();
      },
      gone,
    );
  };

  const head = (
    <>
      <span className="grow" />
      <span className="row-wrap sec__acts">
        {ai.on && (
          <Button
            size="sm"
            variant="ghost"
            disabled={Boolean(ai.writing)}
            aria-pressed={suggesting}
            onClick={() => setSuggesting((s) => !s)}
          >
            Suggest arcs
          </Button>
        )}
        <Button size="sm" onClick={() => edit("new")}>
          <Icon name="add" /> Add an arc
        </Button>
      </span>
    </>
  );

  return (
    <Section id="arcs" title="Story arcs" head={head}>
      <p className="sr-only" role="status" aria-live="polite">
        {said}
      </p>
      {failed && (
        <Banner
          kind="warn"
          className="prep__notice"
          title={`Wayside Table couldn’t ${failed.what}`}
          actions={
            <Button size="sm" onClick={failed.again}>
              Try again
            </Button>
          }
        >
          {whyNot(failed.error, failed.what)}{editing ? " What you typed is still here." : ""}
        </Banner>
      )}
      {notice && (
        <Banner
          kind="quiet"
          className="prep__notice"
          title={notice.title}
          actions={
            <Button size="sm" onClick={notice.undo}>
              Undo
            </Button>
          }
        >
          {notice.body}
        </Banner>
      )}
      {suggesting && (
        <div className="drawer__res planning__suggest">
          <ArcSuggester
            onAccepted={onChanged}
            heading="Suggested from the last 3 sessions, the open arcs and the wiki"
          />
        </div>
      )}
      {editing === "new" && (
        <div className="arcnew">
          <ArcForm
            busy={busy}
            onCancel={() => edit(null)}
            onSave={async (fields) => {
              await attempt(
                "save the arc",
                async () => {
                  await createArc(campaignId, fields);
                  await onChanged();
                },
                () => edit(null),
              );
            }}
          />
        </div>
      )}
      {arcs.length ? (
        <ul className="list arcs">
          {arcs.map((arc, i) =>
            editing === arc.id ? (
              <li key={arc.id} className="arcs__editing">
                {clash && (
                  <Banner
                    kind="warn"
                    className="prep__notice"
                    title="Someone else changed this arc while you were editing"
                    actions={
                      <Button size="sm" onClick={loadTheirs}>
                        Load their changes
                      </Button>
                    }
                  >
                    Your edits are unsaved. Loading theirs replaces them.
                  </Banner>
                )}
                <ArcForm
                  key={reads}
                  arc={arc}
                  busy={busy}
                  onCancel={() => edit(null)}
                  onDelete={() => remove(arc)}
                  onSave={async (fields) => {
                    await attempt(
                      "save the arc",
                      async () => {
                        await updateArc(campaignId, arc.id, fields);
                        await onChanged();
                      },
                      () => edit(null),
                    );
                  }}
                />
              </li>
            ) : (
              <li key={arc.id}>
                <button
                  type="button"
                  id={`arc-grip-${arc.id}`}
                  className="grip"
                  aria-label={`Move ${arc.title}: ${i + 1} of ${arcs.length}. Use the arrow keys.`}
                  onKeyDown={(e) => {
                    if (e.key === "ArrowUp") {
                      e.preventDefault();
                      move(arc, -1);
                    } else if (e.key === "ArrowDown") {
                      e.preventDefault();
                      move(arc, 1);
                    }
                  }}
                />
                <div className="list__main">
                  <div className="list__title">{arc.title}</div>
                  {arc.notes && <div className="list__sub">{arc.notes}</div>}
                </div>
                <span className="list__end arcs__end">
                  <span className="chip">{statusWord(arc.status)}</span>
                  <Button size="sm" variant="ghost" disabled={i === 0} onClick={() => move(arc, -1)} aria-label={`Move ${arc.title} up`}>
                    Up
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={i === arcs.length - 1}
                    onClick={() => move(arc, 1)}
                    aria-label={`Move ${arc.title} down`}
                  >
                    Down
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => edit(arc.id)} aria-label={`Edit ${arc.title}`}>
                    Edit
                  </Button>
                </span>
              </li>
            ),
          )}
        </ul>
      ) : (
        editing !== "new" && <p className="muted">No arcs yet.</p>
      )}
    </Section>
  );
}
