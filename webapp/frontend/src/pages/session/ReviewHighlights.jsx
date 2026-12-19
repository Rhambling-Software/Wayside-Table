/**
 * `## Highlights` — the GM's (SE-104 to SE-112; the drawing's
 * `highlightsList` with `edit`; #116; #730, lane 4).
 *
 * The quotes and moments of the night, as the Read tab draws them, each with
 * **Edit** and **Delete**, and **Add one** under them. A draft wears "Draft —
 * publishes when the summary is approved", and "One of these is still a
 * draft." says so above the list: approving the summary is what publishes
 * every one of them at once (there is no per-highlight publish), so this is
 * where a GM takes out what the players should not see.
 *
 * - **Adding**: A quote or A moment; who said it (a quote's), when (optional),
 *   and the line itself — "Write the line itself." when it is empty.
 * - **Editing** is the same fields, in place.
 * - **Deleting** asks, and says what it takes away: "…" is taken off this
 *   session and off Highlights, and the players stop seeing it.
 */

import { useId, useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Chip,
  ChipButton,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  Modal,
  Segmented,
  Textarea,
  useAsync,
} from "../../ui/index.js";
import {
  closeLineOfTheNightVote,
  createHighlight,
  deleteHighlight,
  pickLineOfTheNight,
  updateHighlight,
} from "../../api/highlights.js";
import { countWordCap } from "../../components/session/words.js";
import { clockOf, firstName } from "./read.js";
import { BestMark, LINE_OF_THE_NIGHT, bestFirst, closesText, shortOf, useLineOfTheNight, votesText } from "./lineOfTheNight.jsx";

const EMPTY = { kind: "quote", speaker: "", timestamp_ref: "", text: "" };
const DRAFT = "Draft: published when you approve the summary";

/** "1 of these is still a draft." */
export const draftsLine = (n) =>
  n === 1 ? "1 of these is still a draft." : `${n} of these are still drafts.`;

const payload = (f) => ({
  kind: f.kind,
  speaker: f.kind === "quote" ? f.speaker.trim() || null : null,
  text: f.text.trim(),
  timestamp_ref: f.timestamp_ref.trim() || null,
});

const short = shortOf;

/** The fields, for adding one and for editing one in place (SE-108, SE-109). */
function HighlightForm({ start, names, submit, busy, error, onSubmit, onCancel }) {
  const [form, setForm] = useState(start);
  const [empty, setEmpty] = useState(false);
  const listId = useId();
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const quote = form.kind === "quote";
  return (
    <Form
      className="sess-hl__form"
      aria-label={submit === "Add it" ? "A highlight" : "This highlight"}
      onSubmit={() => {
        if (!form.text.trim()) {
          setEmpty(true);
          return;
        }
        onSubmit(payload(form));
      }}
    >
      <div className="form__row">
        <span className="form__lab" id={`${listId}k`}>
          A highlight
        </span>
        <Segmented
          className="sess-hl__kind"
          aria-labelledby={`${listId}k`}
          value={form.kind}
          options={[
            { value: "quote", label: "A quote" },
            { value: "moment", label: "A moment" },
          ]}
          onChange={(kind) => setForm((f) => ({ ...f, kind }))}
        />
      </div>
      <FormTwo>
        {quote && (
          <Field label="Who said it" list={listId} autoComplete="off" value={form.speaker} onChange={set("speaker")} />
        )}
        <Field
          label={
            <>
              When <span className="faint sess-hl__opt">· optional</span>
            </>
          }
          placeholder="1:09"
          value={form.timestamp_ref}
          maxLength={20}
          onChange={set("timestamp_ref")}
        />
      </FormTwo>
      <datalist id={listId}>
        {names.map((n) => (
          <option key={n} value={n} />
        ))}
      </datalist>
      <Textarea
        label={quote ? "What was said" : "What happened"}
        rows={2}
        maxLength={2000}
        value={form.text}
        error={empty && !form.text.trim() ? "Write the line itself." : undefined}
        onChange={set("text")}
      />
      {error && (
        <Banner kind="warn" className="sess-rev__failed" title={submit === "Add it" ? "Quest Board couldn’t add the highlight" : "Quest Board couldn’t save the highlight"}>
          {error.status === 422 && error.message ? error.message : "Something went wrong on our side — try again."}
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={busy}>
          {submit}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function Item({ h, onEdit, onDelete, line }) {
  const draft = h.approved === false;
  const chip = draft && (
    <Chip kind="warn" className="hl__draft">
      {DRAFT}
    </Chip>
  );
  const acts = (
    <span className="hl__acts">
      {line}
      <Button size="sm" variant="ghost" aria-label={`Edit “${short(h.text)}”`} onClick={onEdit}>
        Edit
      </Button>
      <Button size="sm" variant="ghost" aria-label={`Delete “${short(h.text)}”`} onClick={onDelete}>
        Delete
      </Button>
    </span>
  );
  if (h.kind === "moment") {
    const at = clockOf(h.timestamp_ref);
    return (
      <div className="hl">
        <p className="moment">
          {h.text}
          {(at || draft) && (
            <span className="moment__t">
              {at && `at ${at}`}
              {chip}
            </span>
          )}
        </p>
        {acts}
      </div>
    );
  }
  return (
    <div className="hl">
      <blockquote className="quote">
        “{h.text}”
        {(h.speaker || draft) && (
          <cite>
            {h.speaker && `— ${h.speaker}`}
            {chip}
          </cite>
        )}
      </blockquote>
      {acts}
    </div>
  );
}

export default function ReviewHighlights({ session, members, read }) {
  const id = session.id;
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const line = useLineOfTheNight(id);
  const { lotn } = line;

  const add = useAsync(async (data) => {
    await createHighlight(id, data);
    setAdding(false);
    await read.load();
    return true;
  });
  const save = useAsync(async (hid, data) => {
    await updateHighlight(id, hid, data);
    setEditing(null);
    await read.load();
    return true;
  });
  const remove = useAsync(async (hid) => {
    await deleteHighlight(id, hid);
    setDeleting(null);
    await read.load();
    return true;
  });

  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="The highlights wouldn’t load"
        actions={
          <Button size="sm" onClick={read.load}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  if (read.status !== "done") return <Busy>Loading highlights…</Busy>;

  const items = read.value ?? [];
  const drafts = items.filter((h) => h.approved === false).length;
  // Who could have said it: the table's characters, and the GM.
  const names = [
    ...new Set(
      members
        .map((m) => (m.role === "gm" ? firstName(m) : m.character_name))
        .filter(Boolean),
    ),
  ];

  const bestId = lotn ? lotn.best_highlight_id : (items.find((h) => h.is_best)?.id ?? null);
  const counts = lotn?.vote_counts ?? null;
  const pick = (h) =>
    line.act(() => pickLineOfTheNight(id, bestId === h.id ? null : h.id)).then(() => read.load());
  /** The mark on a highlight: a toggle for the GM who may pick, a plain label once it is decided. */
  const lineOf = (h) => {
    // A GM who picks may pick a draft before approving, so the Discord post
    // approval sends carries it (#1530); a vote only ever counts published ones.
    if (h.approved === false && lotn?.state !== "gm") return null;
    const votes = counts?.[h.id];
    const tally = votes ? <span className="faint hl__votes">{votesText(votes)}</span> : null;
    if (lotn?.can_pick) {
      const on = bestId === h.id;
      return (
        <>
          {tally}
          <ChipButton
            className="hl__best"
            pressed={on}
            disabled={line.busy}
            aria-label={`${on ? "This is the line of the night" : "Make this the line of the night"}: “${short(h.text)}”`}
            onClick={() => pick(h)}
          >
            <Icon name="good" /> {LINE_OF_THE_NIGHT}
          </ChipButton>
        </>
      );
    }
    return bestId === h.id ? <BestMark votes={counts?.[h.id]} /> : tally;
  };

  const addOne = (
    <Button
      variant="ghost"
      onClick={() => {
        add.reset();
        setAdding(true);
      }}
    >
      <Icon name="add" /> Add a highlight
    </Button>
  );

  return (
    <div className="sess-hl">
      {items.length === 0 && !adding && <p className="muted sess__empty">No highlights yet.</p>}
      {drafts > 0 && <p className="form__hint sess-hl__drafts">{draftsLine(drafts)}</p>}
      {lotn?.state === "waiting" && (
        <p className="muted sess-hl__voting">Voting for the line of the night opens when you approve the summary.</p>
      )}
      {lotn?.state === "open" && (
        <p className="muted sess-hl__voting">
          Voting closes {closesText(lotn.closes_at)}{" "}
          <Button
            size="sm"
            busy={line.busy}
            onClick={() => line.act(() => closeLineOfTheNightVote(id)).then(() => read.load())}
          >
            Close voting now
          </Button>
        </p>
      )}
      {lotn?.needs_gm_pick && (
        <p className="sess-hl__voting">
          {lotn.total_votes ? "It was a tie." : "No one voted."} Pick the line of the night.
        </p>
      )}
      {line.failed && <InlineError>Quest Board couldn’t save that change. Try again.</InlineError>}
      {bestFirst(items, bestId).map((h) =>
        editing === h.id ? (
          <HighlightForm
            key={h.id}
            start={{
              kind: h.kind,
              speaker: h.speaker ?? "",
              timestamp_ref: h.timestamp_ref ?? "",
              text: h.text,
            }}
            names={names}
            submit="Save the highlight"
            busy={save.busy}
            error={save.failed ? save.error : null}
            onSubmit={(data) => save.run(h.id, data)}
            onCancel={() => setEditing(null)}
          />
        ) : (
          <Item
            key={h.id}
            h={h}
            line={lineOf(h)}
            onEdit={() => {
              save.reset();
              setEditing(h.id);
            }}
            onDelete={() => {
              remove.reset();
              setDeleting(h);
            }}
          />
        ),
      )}
      {adding ? (
        <HighlightForm
          start={EMPTY}
          names={names}
          submit="Add it"
          busy={add.busy}
          error={add.failed ? add.error : null}
          onSubmit={(data) => add.run(data)}
          onCancel={() => setAdding(false)}
        />
      ) : (
        <div className="row-wrap">{addOne}</div>
      )}
      {deleting && (
        <Modal
          open
          onClose={() => setDeleting(null)}
          title="Delete this highlight?"
          actions={
            <>
              <Button onClick={() => setDeleting(null)}>Keep it</Button>
              <Button variant="danger" busy={remove.busy} onClick={() => remove.run(deleting.id)}>
                Delete highlight
              </Button>
            </>
          }
        >
          <p>
            {deleting.approved === false
              ? `“${short(deleting.text)}” is taken off this session. It was never published, so the players haven’t seen it.`
              : `“${short(deleting.text)}” is taken off this session and off Highlights. The players stop seeing it.`}
          </p>
          {remove.failed && (
            <Banner kind="warn" className="sess-q__failed" title="Quest Board couldn’t delete the highlight">
              Something went wrong on our side. It is still there — try again.
            </Banner>
          )}
        </Modal>
      )}
    </div>
  );
}
