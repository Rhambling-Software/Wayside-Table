/**
 * A thread (CAMP-20, #654; lane 7, #733) — forum style (D59): the opening
 * post, then the replies oldest first, then a box to add one.
 *
 * **What the head carries.** The kind, what it is about, the title; who can
 * see it (a control for a GM, which opens the picker and then the widen or
 * narrow question, IS-142); who started it; Follow (IS-149, a real toggle);
 * a rumour's Confirm it and Deny it (IS-155); and the GM's More — change who
 * can see it, lock, delete.
 *
 * **Who may do what** is the server's rule, read from what it sends
 * (`you_are_gm`, `started_by_you`, `can_edit`), and the server refuses
 * anything else regardless:
 *
 * - whoever asked a question, or a GM, marks the reply that settles it —
 *   never the question itself, a note or a hidden post;
 * - anyone edits their own post and a GM anyone's, and an edit says so
 *   (T9(a): "Edited", "Edited by Dana");
 * - only a GM hides, deletes, locks, decides a rumour, or makes an answer
 *   canon — and canon only for a thread the whole table can read
 *   (T7(a)).
 *
 * **Deleting the thread is reversible** (D12's first tier): it goes at once,
 * and the page says so with Undo where it happened. Deleting a post is not,
 * so it asks first, offering to hide it instead.
 *
 * **A thread the reader cannot see is a 404**, and says the same "not here"
 * as one that does not exist — the server's rule, kept on the page.
 */

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useParams } from "react-router";
import {
  AudienceControl,
  AudiencePill,
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Icon,
  Menu,
  MenuGroup,
  MenuItem,
  sameAudience,
  toWire,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { UnsavedParts } from "../../hooks/UnsavedParts.jsx";
import {
  checkNoteAudience,
  deletePost,
  deleteThread,
  editPost,
  fetchThread,
  markThreadRead,
  followThread,
  hidePost,
  lockThread,
  makeCanon,
  markAnswer,
  previewAudienceChange,
  replyToThread,
  restoreThread,
  setVerdict,
  updateThread,
} from "../../api/discussions.js";
import { DISCUSSIONS } from "../../vocabulary.js";
import { useMinute } from "../../utils/when.js";
import { useRouted } from "../session/useRouted.js";
import {
  ABOUT_ICON,
  aboutHref,
  agoText,
  authorName,
  boardHref,
  typeChip,
} from "./talk.js";
import { useFocusRefresh, useRoster } from "./useTalk.js";
import {
  AudienceChangeDialog,
  CanonDialog,
  DeletePostDialog,
  LockedLine,
  Post,
  ReplyBox,
} from "./ThreadParts.jsx";
import "./Discussions.css";

/** The verdict line under a decided rumour (the drawing's words). */
function Verdict({ thread }) {
  if (thread.kind !== "rumour" || !thread.verdict) return null;
  const who = thread.verdict.by?.name ?? "The GM";
  const confirmed = thread.verdict.verdict === "confirmed";
  return (
    <p className={`thread__verdict thread__verdict--${thread.verdict.verdict}`}>
      <Icon name={confirmed ? "good" : "no"} />
      {confirmed
        ? `${who} confirmed this. It is true in the story.`
        : `${who} denied this. It isn’t true, though somebody in the story may still believe it.`}
    </p>
  );
}

/** The GM's More on the thread (IS-154). */
function ThreadMenu({ thread, onAudience, onLock, onReopen, onDelete }) {
  const [open, setOpen] = useState(false);
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label="More"
      trigger={({ ref, props }) => (
        <Button ref={ref} {...props} size="sm" variant="ghost" aria-label="More">
          <Icon name="more" />
        </Button>
      )}
    >
      <MenuGroup>
        <MenuItem icon="members" onSelect={onAudience}>
          Change who can see it
        </MenuItem>
        <MenuItem icon="lock" onSelect={onLock}>
          {thread.locked ? "Unlock the thread" : "Lock the thread"}
        </MenuItem>
        {thread.kind === "rumour" && thread.verdict && (
          <MenuItem icon="lore" onSelect={onReopen}>
            Take back the verdict
          </MenuItem>
        )}
      </MenuGroup>
      <MenuGroup last>
        <MenuItem icon="warning" className="menu__danger" onSelect={onDelete}>
          Delete the thread
        </MenuItem>
      </MenuGroup>
    </Menu>
  );
}

function NotHere({ campaignId, routed }) {
  return (
    <Doc className="qb qb-talk" label={DISCUSSIONS}>
      <h1>This thread isn’t here</h1>
      <p className="prose">It may have been deleted, or it’s one you can’t see.</p>
      {campaignId && (
        <Button variant="primary" {...routed(boardHref(campaignId))}>
          Back to {DISCUSSIONS}
        </Button>
      )}
    </Doc>
  );
}

export default function Thread() {
  return (
    <UnsavedParts>
      <ThreadPage />
    </UnsavedParts>
  );
}

function ThreadPage() {
  const { id: campaignId, threadId } = useParams();
  const { hash } = useLocation();
  const routed = useRouted();
  const now = useMinute();
  const { user } = useAuth();
  const me = user?.id ?? null;

  const [thread, setThread] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const [failed, setFailed] = useState(null);
  const [deleted, setDeleted] = useState(null);
  const [busy, setBusy] = useState(null);

  /* What was unread when the reader opened it (#1020). The server marks a
     thread read as it answers the GET, so every later read of it says nothing
     is new: the posts are remembered here from the answers that said so, and
     stay marked for this visit. A write's answer is not asked (it carries no
     `is_new`); a later read adds what arrived since. `readThrough` is the
     reader's position at the first read, for the "since you were last here"
     line: null when they had never opened it. */
  const [newIds, setNewIds] = useState(() => new Set());
  const [readThrough, setReadThrough] = useState(null);
  const takeNew = useCallback((t) => {
    const ids = (t?.posts ?? []).filter((p) => p.is_new).map((p) => p.id);
    if (ids.length) setNewIds((prev) => new Set([...prev, ...ids]));
  }, []);

  /* Marking it read (#1163): once on open, and again only when a refetch
     brought something new into view (the post count or the latest post
     changed since the last mark). Never while the tab is hidden: nobody is
     looking, so it is marked when the tab becomes visible. */
  const latest = useRef(null);
  const marked = useRef(null);
  const syncRead = useCallback(
    (t) => {
      if (!t) return;
      latest.current = t;
      const sig = `${t.posts.length}:${t.posts.at(-1)?.id ?? ""}`;
      if (sig === marked.current) return;
      if (typeof document !== "undefined" && document.visibilityState !== "visible") return;
      marked.current = sig;
      markThreadRead(threadId, t.campaign_id, t.posts.at(-1)?.created_at);
    },
    [threadId],
  );
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") syncRead(latest.current);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [syncRead]);

  const load = useCallback(async () => {
    try {
      const t = await fetchThread(threadId);
      setThread(t);
      syncRead(t);
      takeNew(t);
      setLoadError(null);
      return t;
    } catch (e) {
      setLoadError(e);
      return null;
    }
  }, [threadId, takeNew, syncRead]);

  useEffect(() => {
    let live = true;
    fetchThread(threadId)
      .then((t) => {
        if (!live) return;
        setThread(t);
        // The first read of this thread: start the visit's marks afresh.
        setNewIds(new Set(t.posts.filter((p) => p.is_new).map((p) => p.id)));
        setReadThrough(t.read_through ?? null);
        setLoadError(null);
        // Once per open, after it is shown.
        marked.current = null;
        syncRead(t);
      })
      .catch((e) => live && setLoadError(e));
    return () => {
      live = false;
    };
    // syncRead is keyed on threadId, so this runs once per open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [threadId]);
  useFocusRefresh(() => {
    if (thread && !deleted) load();
  });

  // A bell row points at the post it is about (`#post-<id>`); bring it into
  // view once the posts are there.
  const loaded = Boolean(thread);
  useEffect(() => {
    if (!loaded || !hash.startsWith("#post-")) return;
    document.getElementById(hash.slice(1))?.scrollIntoView?.({ block: "center" });
  }, [loaded, hash]);

  const roster = useRoster(thread?.you_are_gm ? thread.campaign_id : null, me);

  /* The GM's audience control holds a draft: it changes as she picks, and the
     thread changes only once she has said yes to what that means. */
  const [draft, setDraft] = useState(null);
  const [picking, setPicking] = useState(false);
  const [change, setChange] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [canon, setCanon] = useState(null);
  const [canonError, setCanonError] = useState(null);

  /**
   * Run one action; on failure say what did not happen, and keep the page.
   *
   * A 404 can be the thread or only the post acted on (deleted by somebody
   * else a moment ago), so the thread is read again: if it is the one that is
   * gone, that read says so (#1750).
   */
  const act = useCallback(async (what, run, message) => {
    setBusy(what);
    setFailed(null);
    try {
      const res = await run();
      return res ?? true;
    } catch (e) {
      if (e?.status === 404) {
        await load();
      }
      setFailed({ title: message, detail: e?.message });
      return null;
    } finally {
      setBusy(null);
    }
  }, [load]);

  if (!thread && !loadError) {
    return (
      <Doc className="qb qb-talk" label={DISCUSSIONS}>
        <Busy>Loading the thread…</Busy>
      </Doc>
    );
  }
  if (loadError && (loadError.status === 404 || loadError.status === 403 || !thread)) {
    if (loadError.status === 404 || loadError.status === 403) return <NotHere campaignId={campaignId} routed={routed} />;
    return (
      <Doc className="qb qb-talk" label={DISCUSSIONS}>
        <h1>Wayside Table couldn’t load this thread</h1>
        <Banner
          kind="warn"
          title="Something went wrong on our side"
          actions={
            <Button size="sm" onClick={load}>
              Try again
            </Button>
          }
        >
          Nothing in it has changed.
        </Banner>
      </Doc>
    );
  }

  if (deleted) {
    return (
      <Doc className="qb qb-talk" label={DISCUSSIONS}>
        <Banner
          kind="quiet"
          title={`“${deleted.title}” is deleted.`}
          actions={
            <>
              <Button
                size="sm"
                busy={busy === "restore"}
                onClick={async () => {
                  const t = await act("restore", () => restoreThread(deleted.id), "The thread was not restored");
                  if (t) {
                    setThread(t);
                    setDeleted(null);
                  }
                }}
              >
                Undo
              </Button>
              <Button size="sm" variant="ghost" {...routed(boardHref(campaignId))}>
                Back to {DISCUSSIONS}
              </Button>
            </>
          }
        >
          Nobody can read it now.
        </Banner>
        {failed && (
          <Banner kind="warn" title={failed.title}>
            {failed.detail}
          </Banner>
        )}
      </Doc>
    );
  }

  const gm = Boolean(thread.you_are_gm);
  const chip = typeChip(thread);
  const locked = thread.locked;
  const asker = thread.started_by_you;
  const about = thread.about;
  // The page offers canon on table-wide threads only (T7(a)). The server takes
  // a narrower answer too, in a block for its audience (D219).
  const wide = thread.audience?.kind === "table";
  const shownAudience = draft ?? thread.audience;

  const can = {
    moderate: gm,
    locked: Boolean(locked),
    mark: (post) =>
      (gm || asker) &&
      thread.kind === "question" &&
      thread.state === "open" &&
      !post.is_opening &&
      !post.audience &&
      !post.hidden,
    canon: (post) =>
      gm &&
      wide &&
      !post.canon &&
      !post.audience &&
      !post.hidden &&
      (post.is_answer || (thread.kind === "rumour" && thread.state === "confirmed" && post.is_opening)),
  };

  const replace = (t) => {
    if (t && typeof t === "object" && t.posts) setThread(t);
  };
  // The first post a reader who has been here before has not read: the line
  // "New since you were last here" goes just above it. A post hidden from a
  // player is a "was hidden" line, not a post, so it is not one.
  const firstNewId = thread.posts.find((p) => newIds.has(p.id) && !(p.hidden && !thread.you_are_gm))?.id;

  /* ── Changing who can see it ─────────────────────────────────────────── */
  const settleAudience = async (next) => {
    if (!next || sameAudience(next, thread.audience)) {
      setDraft(null);
      return;
    }
    if (next.kind === "chosen" && !(next.people ?? []).length) {
      setDraft(null);
      return;
    }
    const res = await act("preview", () => previewAudienceChange(thread.id, toWire(next)), "Wayside Table couldn’t change who can see it");
    if (!res) {
      setDraft(null);
      return;
    }
    if (!res.gains?.length && !res.loses?.length) {
      const t = await act("audience", () => updateThread(thread.id, { audience: toWire(next) }), "Wayside Table couldn’t change who can see it");
      replace(t);
      setDraft(null);
      return;
    }
    setChange({ next, gains: res.gains ?? [], loses: res.loses ?? [] });
  };

  const header = (
    <header className="thread__head">
      <div className="thread__top">
        <Chip kind={chip.kind} icon={chip.icon}>
          {chip.label}
        </Chip>
        {about && (
          <span className="trow__on">
            <Icon name={ABOUT_ICON[about.kind]} /> on <a {...routed(aboutHref(about, thread.campaign_id))}>{about.label}</a>
          </span>
        )}
      </div>
      <h1 className="thread__title">{thread.title}</h1>
      <div className="thread__meta">
        {gm ? (
          <AudienceControl
            value={shownAudience}
            onChange={setDraft}
            onDone={settleAudience}
            roster={roster}
            gm
            open={picking}
            onOpen={() => setPicking(true)}
            onClose={() => setPicking(false)}
          />
        ) : (
          <AudiencePill audience={thread.audience} me={me} />
        )}
        <span className="faint">
          Started by {asker ? "you" : authorName(thread.started_by)} · {agoText(thread.created_at, now)}
        </span>
        <span className="thread__acts">
          {gm && thread.kind === "rumour" && thread.state === "open" && (
            <>
              <Button
                size="sm"
                busy={busy === "confirmed"}
                onClick={async () => replace(await act("confirmed", () => setVerdict(thread.id, "confirmed"), "The rumor was not confirmed"))}
              >
                <Icon name="good" /> Confirm it
              </Button>
              <Button
                size="sm"
                busy={busy === "denied"}
                onClick={async () => replace(await act("denied", () => setVerdict(thread.id, "denied"), "The rumor was not denied"))}
              >
                <Icon name="no" /> Deny it
              </Button>
            </>
          )}
          <Button
            size="sm"
            variant={thread.following ? "default" : "ghost"}
            aria-pressed={Boolean(thread.following)}
            busy={busy === "follow"}
            onClick={async () => {
              const res = await act("follow", () => followThread(thread.id, !thread.following), "Following did not change");
              if (res && typeof res.following === "boolean") setThread({ ...thread, following: res.following });
            }}
          >
            {thread.following ? (
              <>
                <Icon name="bell" /> Following
              </>
            ) : (
              "Follow"
            )}
          </Button>
          {gm && (
            <ThreadMenu
              thread={thread}
              onAudience={() => setPicking(true)}
              onLock={async () =>
                replace(
                  await act("lock", () => lockThread(thread.id, !locked), locked ? "The thread was not unlocked" : "The thread was not locked"),
                )
              }
              onReopen={async () => replace(await act("verdict", () => setVerdict(thread.id, null), "The verdict was not taken back"))}
              onDelete={async () => {
                const res = await act("delete", () => deleteThread(thread.id), "The thread was not deleted");
                if (res) setDeleted({ id: thread.id, title: thread.title });
              }}
            />
          )}
        </span>
      </div>
      <Verdict thread={thread} />
    </header>
  );

  const postAction = async (what, run, message) => {
    const res = await act(what, run, message);
    if (res) await load();
    return res;
  };

  return (
    <Doc className="qb qb-talk" label={DISCUSSIONS}>
      <div className="thread">
        {failed && (
          <Banner
            kind="warn"
            title={failed.title}
            actions={
              <Button size="sm" variant="ghost" onClick={() => setFailed(null)}>
                Dismiss
              </Button>
            }
          >
            {failed.detail || "Nothing changed. Try again."}
          </Banner>
        )}
        {header}
        <div className="thread__posts">
          {thread.posts.map((p) => (
            <Fragment key={p.id}>
              {/* The line before the first new post, for someone who has been here before. */}
              {readThrough && p.id === firstNewId && (
                <div className="thread__since">New since you were last here</div>
              )}
            <Post
              isNew={newIds.has(p.id)}
              post={p}
              me={me}
              now={now}
              campaignId={thread.campaign_id}
              can={can}
              routed={routed}
              onMark={async (post) =>
                replace(await act("mark", () => markAnswer(thread.id, post.id), "The answer was not marked"))
              }
              onCanon={(post) => {
                setCanonError(null);
                setCanon(post);
              }}
              onHide={(post) =>
                postAction("hide", () => hidePost(post.id, !post.hidden), post.hidden ? "The post is still hidden" : "The post was not hidden")
              }
              onDelete={(post) => setDeleting(post)}
              onEdit={async (post, body) => {
                try {
                  await editPost(post.id, body);
                  await load();
                  return null;
                } catch (e) {
                  return e?.message || "The edit was not saved — try again.";
                }
              }}
            />
            </Fragment>
          ))}
        </div>
        {locked && <LockedLine locked={locked} />}
        <ReplyBox
          thread={thread}
          me={me}
          gm={gm}
          roster={roster}
          locked={Boolean(locked)}
          onCheck={async (aud) => {
            try {
              return await checkNoteAudience(thread.id, toWire(aud));
            } catch {
              return null;
            }
          }}
          onPost={async ({ body, note }) => {
            try {
              await replyToThread(thread.id, { body, audience: note ? toWire(note) : null });
            } catch (e) {
              if (e?.status === 409) {
                await load();
                return { message: "The thread was locked while you were writing. What you wrote is still here." };
              }
              if (e?.status === 422 && note) return { refused: true, message: e.message };
              return { message: e?.message || "Your reply was not posted — try again." };
            }
            await load();
            return null;
          }}
        />
      </div>

      <AudienceChangeDialog
        change={change}
        thread={thread}
        me={me}
        busy={busy === "audience"}
        onCancel={() => {
          setChange(null);
          setDraft(null);
        }}
        onConfirm={async () => {
          const t = await act("audience", () => updateThread(thread.id, { audience: toWire(change.next) }), "Who can see it was not changed");
          replace(t);
          setChange(null);
          setDraft(null);
        }}
      />
      <DeletePostDialog
        post={deleting}
        busy={busy === "delete-post"}
        onCancel={() => setDeleting(null)}
        onHide={async () => {
          const p = deleting;
          setDeleting(null);
          await postAction("hide", () => hidePost(p.id, true), "The post was not hidden");
        }}
        onDelete={async () => {
          const p = deleting;
          await postAction("delete-post", () => deletePost(p.id), "The post was not deleted");
          setDeleting(null);
        }}
      />
      {canon && (
        <CanonDialog
          post={canon}
          thread={thread}
          campaignId={thread.campaign_id}
          busy={busy === "canon"}
          error={canonError}
          onCancel={() => setCanon(null)}
          onMake={async (body) => {
            setBusy("canon");
            setCanonError(null);
            try {
              await makeCanon(canon.id, body);
              setCanon(null);
              await load();
            } catch (e) {
              setCanonError(e?.message || "It was not made canon — try again.");
            } finally {
              setBusy(null);
            }
          }}
        />
      )}
    </Doc>
  );
}
