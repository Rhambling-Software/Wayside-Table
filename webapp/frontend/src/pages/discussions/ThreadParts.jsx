/**
 * The pieces of a thread (CAMP-20; the drawing's `post`, `replyBox` and the
 * dialogs under "Moderation" and "Changing who can see it"). `Thread.jsx`
 * holds the state; these draw it.
 */

import { useEffect, useId, useRef, useState } from "react";
import {
  AudienceControl,
  AudiencePill,
  Button,
  Choices,
  Field,
  Icon,
  InlineError,
  Menu,
  MenuGroup,
  MenuItem,
  Modal,
  PersonDisc,
  Select,
  Textarea,
  audiencePhrase,
  listWords,
} from "../../ui/index.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { searchCampaign } from "../../api/search.js";
import { useUnsavedPart } from "../../hooks/UnsavedParts.jsx";
import { focusIfLost, focusSoon } from "../../utils/focusSoon.js";
import { whenText } from "../../utils/when.js";
import { agoText, authorMeta, authorName, firstName, longDay } from "./talk.js";

/* ── A post ───────────────────────────────────────────────────────────────── */

/** "20 minutes ago", with the whole date and time for whoever asks. */
function When({ iso, now }) {
  return (
    <time dateTime={iso} title={whenText(iso) ?? undefined}>
      {agoText(iso, now)}
    </time>
  );
}

/**
 * The GM's menu on a post (IS-154): edit, hide or show again, delete. The
 * opening post is never deleted on its own — deleting the thread does that.
 */
function PostMenu({ post, mine, onEdit, onHide, onDelete }) {
  const [open, setOpen] = useState(false);
  const who = firstName(authorName(post.author));
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label="Moderate this post"
      trigger={({ ref, props }) => (
        <Button ref={ref} {...props} size="sm" variant="ghost" className="post__more" aria-label="Moderate this post">
          <Icon name="more" />
        </Button>
      )}
    >
      <MenuGroup>
        <MenuItem icon="edit" onSelect={onEdit}>
          {mine ? "Edit" : `Edit ${who}’s post`}
        </MenuItem>
        <MenuItem icon="no" onSelect={onHide}>
          {post.hidden ? "Show it again" : "Hide it"}
        </MenuItem>
      </MenuGroup>
      {!post.is_opening && (
        <MenuGroup last>
          <MenuItem icon="warning" className="menu__danger" onSelect={onDelete}>
            Delete it
          </MenuItem>
        </MenuGroup>
      )}
    </Menu>
  );
}

/** Editing a post in place (T9(a): anyone their own, a GM anyone's). */
function PostEditor({ post, onSave, onCancel }) {
  const [text, setText] = useState(post.body ?? "");
  useUnsavedPart(text !== (post.body ?? ""), "the post");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const boxId = useId();
  // The button that opened this has gone, or its menu has closed (#1754).
  useEffect(() => focusSoon(boxId), [boxId]);
  const save = async () => {
    if (!text.trim()) {
      setError("A post can’t be empty. Delete it instead, or put something back.");
      return;
    }
    setBusy(true);
    setError(null);
    const failed = await onSave(text.trim());
    if (failed) {
      setError(failed);
      setBusy(false);
    }
  };
  return (
    <div className="post__edit">
      <Textarea id={boxId} label="Edit the post" rows={4} value={text} onChange={(e) => setText(e.target.value)} error={error} />
      <div className="row-wrap">
        <Button size="sm" variant="primary" busy={busy} onClick={save}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/**
 * One post: the person with their own pronouns and who they play (#653),
 * when, the words, and what the post is — the answer, a note for fewer
 * people, hidden. `can` says what this reader may do to it.
 */
export function Post({ post, me, now, campaignId, can, onMark, onCanon, onEdit, onHide, onDelete, routed, isNew = false }) {
  const [editing, setEditing] = useState(false);
  const article = useRef(null);
  // Back to what opened the editor, or to the post when that is not drawn (#1754).
  const stopEditing = () => {
    setEditing(false);
    focusIfLost(() => article.current?.querySelector("[data-edit], [aria-haspopup]") ?? article.current);
  };
  const gmView = can.moderate;
  const author = post.author;
  const name = authorName(author);
  const mine = Boolean(author?.user_id && author.user_id === me);

  // Everyone but a GM reads that a post was hidden, rather than a gap — and
  // never its words, which the server has already withheld.
  if (post.hidden && !gmView) {
    return (
      <article className="post post--gone" id={`post-${post.id}`}>
        <p className="faint post__line">
          <Icon name="no" /> A post was hidden by {post.hidden.by?.name ?? "a GM"}.
        </p>
      </article>
    );
  }

  const cls = [
    "post",
    post.is_answer && "post--answer",
    post.audience && "post--note",
    post.hidden && "post--hidden",
    isNew && "post--new",
  ]
    .filter(Boolean)
    .join(" ");
  const meta = authorMeta(author);
  const edited = post.edited
    ? post.edited.by && post.edited.by.user_id !== author?.user_id
      ? `Edited by ${post.edited.by.name}`
      : "Edited"
    : null;

  return (
    <article ref={article} tabIndex={-1} className={cls} id={`post-${post.id}`} aria-label={`${name}, ${agoText(post.created_at, now)}`}>
      <header className="post__head">
        <PersonDisc initial={name[0]} gm={Boolean(author?.is_gm)} off={!author} />
        <span className="post__who">
          <b>{mine ? `${name} (you)` : name}</b>
          {meta && <span className="faint"> {meta}</span>}
        </span>
        {isNew && (
          <span className="post__new">
            <span className="post__newdot" aria-hidden="true" />
            New
          </span>
        )}
        <span className="post__when faint">
          <When iso={post.created_at} now={now} />
          {edited && ` · ${edited}`}
        </span>
        {post.audience && <AudiencePill audience={post.audience} me={me} />}
        {gmView && !can.locked && (
          <PostMenu
            post={post}
            mine={mine}
            onEdit={() => setEditing(true)}
            onHide={() => onHide(post)}
            onDelete={() => onDelete(post)}
          />
        )}
      </header>
      {post.hidden && (
        <p className="faint post__line">
          <Icon name="no" /> Hidden from everyone else.{" "}
          <button type="button" className="linkish" onClick={() => onHide(post)}>
            Show it again
          </button>
        </p>
      )}
      {editing ? (
        <PostEditor
          post={post}
          onCancel={stopEditing}
          onSave={async (text) => {
            const failed = await onEdit(post, text);
            if (!failed) stopEditing();
            return failed;
          }}
        />
      ) : (
        <p className="post__body">{post.body}</p>
      )}
      {post.is_answer && (
        <p className="post__answer">
          <Icon name="good" /> The answer
          {post.canon && (
            <>
              {" · now canon on "}
              <a {...routed(`/campaigns/${campaignId}/wiki/${post.canon.lore_entry_id}`)}>{post.canon.title}</a>
            </>
          )}
          {can.canon(post) && (
            <>
              {" · "}
              <button type="button" className="linkish" onClick={() => onCanon(post)}>
                Make it canon
              </button>
            </>
          )}
        </p>
      )}
      {!post.is_answer && (post.canon || can.canon(post)) && (
        <p className="post__answer">
          <Icon name="lore" />
          {post.canon ? (
            <>
              Now canon on{" "}
              <a {...routed(`/campaigns/${campaignId}/wiki/${post.canon.lore_entry_id}`)}>{post.canon.title}</a>
            </>
          ) : (
            <button type="button" className="linkish" onClick={() => onCanon(post)}>
              Make it canon
            </button>
          )}
        </p>
      )}
      {!editing && (can.mark(post) || (mine && post.can_edit && !gmView && !can.locked)) && (
        <div className="post__acts">
          {can.mark(post) && (
            <button type="button" className="linkish" onClick={() => onMark(post)}>
              Mark as the answer
            </button>
          )}
          {mine && post.can_edit && !gmView && !can.locked && (
            <button type="button" className="linkish" data-edit onClick={() => setEditing(true)}>
              Edit
            </button>
          )}
        </div>
      )}
    </article>
  );
}

/* ── The reply box ────────────────────────────────────────────────────────── */

/**
 * A reply reaches everyone who can read the thread, and the foot says who
 * that is. A GM can instead make it a note for fewer people (IS-144), picked
 * explicitly, players first; nobody can make one reach further, and the page
 * says so before posting rather than after (IS-145).
 *
 *   onCheck(audience) → { ok, reason }   the server's audience-check
 *   onPost({ body, note }) → error text or null
 *
 * A locked thread has no box, unless it was locked while somebody was writing:
 * then their words stay, to copy, with nothing to press (#1750).
 */
export function ReplyBox({ thread, me, gm, roster, locked = false, onCheck, onPost }) {
  const [text, setText] = useState("");
  const [note, setNote] = useState(null);
  useUnsavedPart(Boolean(text.trim()), note ? "your note" : "your reply");
  const [picking, setPicking] = useState(false);
  const [refused, setRefused] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const errId = useId();

  // A note is checked against the thread each time its audience is settled,
  // so "Refused" is said before anybody presses Post.
  const settle = async (aud) => {
    setRefused(null);
    if (!aud || (aud.kind === "chosen" && !(aud.people ?? []).length)) return;
    const res = await onCheck(aud);
    if (res && !res.ok) setRefused(res.reason ?? "A note can’t reach further than its thread.");
  };

  const startNote = () => {
    setNote({ kind: "chosen", people: [], by: "players", gms: roster?.gms ?? thread.audience?.gms ?? [] });
    setRefused(null);
    setPicking(true);
  };
  const stopNote = () => {
    setNote(null);
    setRefused(null);
  };

  const noOne = note && note.kind === "chosen" && !(note.people ?? []).length;
  // A refusal is said in full under the box, so the button only stops; an
  // empty choice of people has nowhere else to be said, so the button says it.
  const why = !refused && noOne ? "Choose who the note is for." : undefined;

  const send = async () => {
    if (!text.trim()) {
      setError("Write something first.");
      return;
    }
    setBusy(true);
    setError(null);
    const failed = await onPost({ body: text.trim(), note });
    setBusy(false);
    if (failed) {
      if (failed.refused) setRefused(failed.message);
      else setError(failed.message);
      return;
    }
    setText("");
    setNote(null);
  };

  if (locked && !text.trim()) return null;
  return (
    <div className="treply">
      {/* The drawing's box has no label above it, only its placeholder; the
          name is still there for a screen reader, and so is the error. */}
      <textarea
        className="field treply__field"
        rows={3}
        aria-label={note ? "A note" : "Reply"}
        placeholder={note ? "A note" : "Reply"}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errId : undefined}
        readOnly={locked}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          if (error) setError(null);
        }}
      />
      {error && (
        <p className="form__err" id={errId} role="alert">
          <Icon name="warning" />
          {error}
        </p>
      )}
      {!locked && (
        <div className="treply__foot">
          {note ? (
            <span className="treply__seen">
              A note for{" "}
              <AudienceControl
                value={note}
                onChange={setNote}
                onDone={settle}
                roster={roster}
                gm
                use="note"
                open={picking}
                onOpen={() => setPicking(true)}
                onClose={() => setPicking(false)}
              />
            </span>
          ) : (
            <span className="treply__seen faint">
              Seen by everyone who can read this thread: {audiencePhrase(thread.audience, { me })}
            </span>
          )}
          {gm && (
            <button type="button" className="linkish" onClick={note ? stopNote : startNote}>
              {note ? "Make it a reply to everyone" : "Make it a note for fewer people"}
            </button>
          )}
          <span className="treply__send">
            <Button size="sm" variant="primary" busy={busy} why={why} disabled={Boolean(refused)} onClick={send}>
              {busy ? "Posting…" : note ? "Post the note" : "Reply"}
            </Button>
          </span>
        </div>
      )}
      {refused && !locked && (
        <p className="form__err" role="alert">
          <Icon name="warning" />
          {refused}
        </p>
      )}
    </div>
  );
}

/** The line a locked thread has instead of a box to type into. */
export function LockedLine({ locked }) {
  return (
    <p className="treply__locked faint">
      <Icon name="lock" /> {locked.by?.name ?? "A GM"} locked this thread on {longDay(locked.at)}. It can still be read.
    </p>
  );
}

/* ── The dialogs ──────────────────────────────────────────────────────────── */

/**
 * Widening or narrowing a thread (IS-142). Everything already said goes with
 * the thread, so the dialog says who gains it and who loses it — and that the
 * starter is told when it widens.
 */
export function AudienceChangeDialog({ change, thread, me, busy, onConfirm, onCancel }) {
  if (!change) return null;
  const { next, gains, loses } = change;
  const gainNames = listWords(gains.map((p) => (p.user_id === me ? "you" : p.name)));
  const loseNames = listWords(loses.map((p) => (p.user_id === me ? "you" : p.name)));
  const starter = thread.started_by;
  const starterName = thread.started_by_you ? "your" : `${firstName(authorName(starter))}’s`;
  const toldStarter = !thread.started_by_you && starter && gains.length > 0;
  const widening = gains.length > 0 && loses.length === 0;
  const phrase = audiencePhrase(next, { me });
  const title = widening ? `Let ${phrase} see this?` : `Narrow this to ${phrase}?`;
  return (
    <Modal
      open
      onClose={onCancel}
      title={title}
      actions={
        <>
          <Button onClick={onCancel}>{widening ? "Keep it private" : "Leave it"}</Button>
          <Button variant="primary" busy={busy} onClick={onConfirm}>
            {widening ? "Widen it" : "Narrow it"}
          </Button>
        </>
      }
    >
      <p className="prose">
        {gains.length > 0 && (
          <>
            {gainNames} will see the whole thread, including {starterName} first post.
            {toldStarter && ` ${firstName(authorName(starter))} is told.`}{" "}
          </>
        )}
        {loses.length > 0 && (
          <>
            {loseNames} stop seeing it, including the replies already here. Nothing is deleted, and you can widen it
            again.
          </>
        )}
      </p>
    </Modal>
  );
}

/** "Delete Tomás's post?" — D12's middle tier, with the reversible way offered. */
export function DeletePostDialog({ post, busy, onHide, onDelete, onCancel }) {
  if (!post) return null;
  const who = firstName(authorName(post.author));
  return (
    <Modal
      open
      onClose={onCancel}
      title={`Delete ${who}’s post?`}
      actions={
        <>
          <Button onClick={onCancel}>Cancel</Button>
          {!post.hidden && <Button onClick={onHide}>Hide it instead</Button>}
          <Button variant="danger" busy={busy} onClick={onDelete}>
            Delete it
          </Button>
        </>
      }
    >
      <p className="prose">
        It goes for everyone, {who} included.
        {!post.hidden && " Hiding it instead keeps it where you can show it again."}
      </p>
    </Modal>
  );
}

/** A wiki article to append to, found with the campaign's search. */
function ArticleSearch({ campaignId, value, onChange }) {
  const [q, setQ] = useState("");
  const [found, setFound] = useState({ term: "", hits: [] });
  const [tries, setTries] = useState(0);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) return undefined;
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      searchCampaign(campaignId, term, { kinds: ["wiki"], signal: ctrl.signal })
        .then((d) =>
          setFound({
            term,
            hits: (d?.items ?? []).filter((i) => i.kind === "wiki").slice(0, 6).map((i) => ({ id: i.id, title: i.title })),
          }),
        )
        .catch((e) => e?.name !== "AbortError" && setFound({ term, hits: [], failed: true }));
    }, 250);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [campaignId, q, tries]);
  if (value) {
    return (
      <div className="form__row">
        <span className="form__lab">The article</span>
        <div className="talk-about__chosen">
          <span className="trow__on">
            <Icon name="wiki" />
            {value.title}
          </span>
          <button type="button" className="linkish" onClick={() => onChange(null)}>
            Choose another
          </button>
        </div>
      </div>
    );
  }
  const term = q.trim();
  const shown = term.length >= 2 ? found.hits : [];
  // Said once the answer is for what is typed, not for the word before it.
  const failed = term.length >= 2 && found.term === term && Boolean(found.failed);
  const answered = term.length >= 2 && found.term === term && !failed;
  return (
    <div>
      <Field label="The article" type="search" value={q} onChange={(e) => setQ(e.target.value)} autoComplete="off" />
      <p className={answered && !shown.length ? "faint" : "sr-only"} role="status">
        {!answered ? "" : shown.length ? `${shown.length} ${shown.length === 1 ? "article" : "articles"}` : "No articles match."}
      </p>
      {failed && <InlineError onRetry={() => setTries((n) => n + 1)}>The search didn’t answer.</InlineError>}
      {shown.length > 0 && (
        <ul className="talk-about__hits" aria-label="Articles">
          {shown.map((h) => (
            <li key={h.id}>
              <button type="button" onClick={() => onChange(h)}>
                <Icon name="wiki" />
                {h.title}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const TYPE_OPTIONS = Object.entries(ENTRY_TYPE_LABELS).map(([value, label]) => ({ value, label }));

/**
 * Make it canon (IS-146): a new article starting from the answer, or a section
 * of one that exists. The page offers it only on a thread the whole table can
 * read (T7(a)).
 */
export function CanonDialog({ post, thread, campaignId, busy, error, onMake, onCancel }) {
  const [target, setTarget] = useState("new");
  const [title, setTitle] = useState(thread.title);
  const [type, setType] = useState("historical_event");
  const [article, setArticle] = useState(null);
  const [heading, setHeading] = useState(thread.title);
  const [tried, setTried] = useState(false);
  if (!post) return null;
  const who = firstName(authorName(post.author));
  const missing =
    target === "new" ? (!title.trim() ? "Give the article a title." : null) : !article ? "Choose the article." : !heading.trim() ? "Give the section a heading." : null;
  const make = () => {
    setTried(true);
    if (missing) return;
    onMake(
      target === "new"
        ? { target: "new", title: title.trim(), entry_type: type }
        : { target: "section", lore_entry_id: article.id, heading: heading.trim() },
    );
  };
  return (
    <Modal
      open
      onClose={onCancel}
      title={post.is_answer ? "Make this answer canon" : "Make this rumor canon"}
      actions={
        <>
          <Button onClick={onCancel}>Cancel</Button>
          <Button variant="primary" busy={busy} onClick={make}>
            Make it canon
          </Button>
        </>
      }
    >
      <Choices
        legend="Where it goes"
        name={`canon-${post.id}`}
        value={target}
        onChange={setTarget}
        options={[
          {
            value: "new",
            title: "A new article",
            description: `Called “${title || thread.title}”, starting from ${who}’s ${post.is_answer ? "answer" : "post"}.`,
          },
          {
            value: "section",
            title: "A section of an existing one",
            description: article
              ? `In ${article.title}, under a new heading, “${heading || thread.title}”.`
              : "Under a new heading, in an article you choose.",
          },
        ]}
      />
      {target === "new" ? (
        <>
          <Field label="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
          <Select label="Kind of article" value={type} onChange={(e) => setType(e.target.value)} options={TYPE_OPTIONS} />
        </>
      ) : (
        <>
          <ArticleSearch campaignId={campaignId} value={article} onChange={setArticle} />
          <Field label="Heading" value={heading} onChange={(e) => setHeading(e.target.value)} />
        </>
      )}
      {((tried && missing) || error) && (
        <p className="form__err" role="alert">
          <Icon name="warning" />
          {error || missing}
        </p>
      )}
    </Modal>
  );
}
