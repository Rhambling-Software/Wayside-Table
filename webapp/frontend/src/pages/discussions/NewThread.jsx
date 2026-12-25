/**
 * Start a thread (CAMP-19's "Opens"; the drawing's `newThreadDoc`; lane 7,
 * #733).
 *
 * **Kind first**, because it decides what happens next: a question waits for
 * an answer, a rumour for the GM's verdict, a discussion for nothing. The
 * primary says "Ask" for a question and "Post" otherwise.
 *
 * **Who can see it starts narrow for a player** — just them and the GMs — and
 * at the table for a GM. That default is the one CAMP-19 warns is easy to
 * invert, so it is `defaultAudience`'s alone and a test pins it.
 *
 * **What it is about.** A question or a discussion may be about a session or
 * an article, found with the campaign's own search (`search-all`), or about
 * nothing; a rumour is about a quest, and only a rumour is (T6(a) — today's
 * quest log). Started from a Talk tab, the thing is already chosen
 * (`?session=` or `?article=`), and posting goes to the new thread.
 */

import { useEffect, useId, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import {
  AudienceControl,
  Banner,
  Button,
  Doc,
  Field,
  Form,
  FormActions,
  Icon,
  InlineError,
  Select,
  Textarea,
  audienceText,
  toWire,
  useLeaveGuard,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { fetchQuestPages } from "../../api/planning.js";
import { fetchSession } from "../../api/sessions.js";
import { searchCampaign } from "../../api/search.js";
import { startThread } from "../../api/discussions.js";
import { DISCUSSIONS, sessionLabel } from "../../vocabulary.js";
import { ABOUT_ICON, boardHref, defaultAudience, threadHref } from "./talk.js";
import { gmNames, useRoster } from "./useTalk.js";
import "./Discussions.css";

const KINDS = [
  { id: "question", label: "A question" },
  { id: "discussion", label: "A discussion" },
  { id: "rumour", label: "A rumor" },
];

const STEP = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 };

/** The kind, as a row of buttons that is one radio group (one tab stop). */
function KindPick({ value, onChange, labelId }) {
  const onKeyDown = (e) => {
    if (!(e.key in STEP)) return;
    e.preventDefault();
    const here = KINDS.findIndex((k) => k.id === value);
    const next = KINDS[(here + STEP[e.key] + KINDS.length) % KINDS.length];
    onChange(next.id);
    e.currentTarget.parentElement.querySelector(`[data-kind="${next.id}"]`)?.focus();
  };
  return (
    <div className="talk-kind" role="radiogroup" aria-labelledby={labelId}>
      {KINDS.map((k) => (
        <button
          key={k.id}
          type="button"
          role="radio"
          data-kind={k.id}
          aria-checked={k.id === value}
          tabIndex={k.id === value ? 0 : -1}
          className="btn btn--sm"
          onClick={() => onChange(k.id)}
          onKeyDown={onKeyDown}
        >
          {k.label}
        </button>
      ))}
    </div>
  );
}

/**
 * "About · optional": a search over the campaign's sessions and articles, or
 * the thing already chosen with a way to take it off.
 */
function AboutPick({ campaignId, value, onChange }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState([]);
  const [failed, setFailed] = useState(null); // the words whose search did not answer
  const [tries, setTries] = useState(0);
  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) return undefined;
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      searchCampaign(campaignId, term, { kinds: ["session", "wiki"], signal: ctrl.signal })
        .then((d) => {
          // A session found by its transcript comes back once per line; it is
          // one thing to talk about.
          const seen = new Set();
          const rows = [];
          for (const item of d?.items ?? []) {
            if (item.kind !== "session" && item.kind !== "wiki") continue;
            const key = `${item.kind}:${item.id}`;
            if (seen.has(key)) continue;
            seen.add(key);
            rows.push({ kind: item.kind, id: item.id, label: item.title });
          }
          setHits(rows.slice(0, 6));
          setFailed(null);
        })
        .catch((e) => {
          if (e?.name === "AbortError") return;
          setHits([]);
          setFailed(term);
        });
    }, 250);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [campaignId, q, tries]);

  if (value) {
    return (
      <div className="form__row">
        <span className="form__lab">
          About <span className="faint">· optional</span>
        </span>
        <div className="talk-about__chosen">
          <span className="trow__on">
            <Icon name={ABOUT_ICON[value.kind]} />
            {value.label}
          </span>
          <button type="button" className="linkish linkish--block" onClick={() => onChange(null)}>
            Not about this
          </button>
        </div>
        <p className="form__hint">Also listed on its Talk tab.</p>
      </div>
    );
  }
  const shown = q.trim().length >= 2 ? hits : [];
  return (
    <div className="talk-about">
      <Field
        label={
          <>
            About <span className="faint">· optional</span>
          </>
        }
        type="search"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="An article, a session, or nothing in particular"
        hint="Also listed on its Talk tab."
        autoComplete="off"
      />
      {failed && failed === q.trim() && (
        <InlineError onRetry={() => setTries((n) => n + 1)}>The search didn’t answer.</InlineError>
      )}
      {shown.length > 0 && (
        <ul className="talk-about__hits" aria-label="Things to talk about">
          {shown.map((h) => (
            <li key={`${h.kind}:${h.id}`}>
              <button type="button" onClick={() => onChange(h)}>
                <Icon name={ABOUT_ICON[h.kind]} />
                <span>
                  {h.label}
                  <span className="sr-only">{h.kind === "session" ? " (session)" : " (article)"}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** What a Talk tab's "Start a thread about this" said it was about. */
function useStartedAbout(campaignId) {
  const [params] = useSearchParams();
  const sessionId = params.get("session");
  const articleId = params.get("article");
  const [about, setAbout] = useState(null);
  useEffect(() => {
    if (!sessionId && !articleId) return undefined;
    let live = true;
    const read = sessionId
      ? fetchSession(sessionId).then((s) => ({ kind: "session", id: sessionId, label: sessionLabel(s) }))
      : fetchLoreEntry(campaignId, articleId).then((art) => ({
          kind: "wiki",
          id: articleId,
          label: art?.entry?.title ?? "This article",
        }));
    read.then((a) => live && setAbout(a)).catch(() => {});
    return () => {
      live = false;
    };
  }, [campaignId, sessionId, articleId]);
  return about;
}

export default function NewThread() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const me = user?.id ?? null;
  const { gm, known, failed: roleFailed } = useIsGm(campaignId);
  const roster = useRoster(campaignId, me);
  const started = useStartedAbout(campaignId);

  const [kind, setKind] = useState("question");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [audience, setAudience] = useState(null);
  const [aboutChoice, setAboutChoice] = useState(undefined);
  const [quest, setQuest] = useState("");
  const [quests, setQuests] = useState(null);
  const [questsFailed, setQuestsFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [tried, setTried] = useState(false);
  const [done, setDone] = useState(null);
  const kindLabelId = useId();

  // The audience starts where the reader's role says, once both are known;
  // after that it is the reader's. A role that could not be read starts at the
  // narrowest, which the reader can widen, so the form still works (#1722).
  const shown = audience ?? ((known || roleFailed) && roster ? defaultAudience(roster, gm) : null);
  // What it is about: the reader's choice once they have made one (null is a
  // choice: "not about this"), otherwise what the Talk tab said.
  const about = aboutChoice === undefined ? started : aboutChoice;

  useEffect(() => {
    if (kind !== "rumour" || quests) return;
    fetchQuestPages(campaignId)
      .then((list) => {
        // D196/W10: no quest is pre-selected — a rumour may be about nothing
        // yet, and picking one is the writer's choice, not a default.
        setQuests(Array.isArray(list) ? list : []);
        setQuestsFailed(false);
      })
      .catch(() => {
        setQuests([]);
        setQuestsFailed(true);
      });
  }, [kind, quests, campaignId]);

  const dirty = !done && Boolean(title.trim() || body.trim());
  useLeaveGuard(dirty, "your thread");

  useEffect(() => {
    if (done) navigate(threadHref(campaignId, done), { replace: true });
  }, [done, campaignId, navigate]);

  const titleErr = tried && !title.trim() ? (kind === "question" ? "Write the question." : "Give it a title.") : null;
  const bodyErr = tried && !body.trim() ? "Write a message." : null;
  const noQuest = kind === "rumour" && quests && quests.length === 0;

  const submit = async () => {
    setTried(true);
    setError(null);
    if (!title.trim() || !body.trim() || !shown) return;
    // D196/W10: a rumour may be about no quest yet.
    const payload = {
      kind,
      title: title.trim(),
      body: body.trim(),
      audience: toWire(shown),
      about:
        kind === "rumour"
          ? quest
            ? { kind: "quest", id: quest }
            : null
          : about
            ? { kind: about.kind, id: about.id }
            : null,
    };
    setBusy(true);
    try {
      const thread = await startThread(campaignId, payload);
      setDone(thread.id);
    } catch (e) {
      setError(e?.message || "Wayside Table couldn’t post that. Try again.");
      setBusy(false);
    }
  };

  const hint =
    kind === "question"
      ? `Waits for an answer. Whoever asked, or ${gmNames(roster)}, marks the one that settles it.`
      : kind === "rumour"
        ? `Something heard in the story. It sits on its quest until ${gmNames(roster)} confirms or denies it.`
        : "No answer to wait for.";
  const audienceHint = !shown
    ? null
    : shown.kind === "mine"
      ? `The narrowest, to start. You or ${gmNames(roster)} can widen it later; narrowing it later hides what was already said.`
      : shown.kind === "gm"
        ? "Only GMs will see it."
        : `${audienceText(shown, { me })} will see it.`;

  return (
    <Doc className="qb qb-talk" label={`${DISCUSSIONS} · New`} title="Start a thread">
      <Form className="talk-form" onSubmit={submit} noValidate>
        <div className="form__row">
          <span className="form__lab" id={kindLabelId}>
            What kind
          </span>
          <KindPick value={kind} onChange={setKind} labelId={kindLabelId} />
          <p className="form__hint">{hint}</p>
        </div>

        {kind === "rumour" &&
          (noQuest ? (
            <div className="form__row">
              <span className="form__lab">About which quest</span>
              {questsFailed ? (
                <InlineError onRetry={() => setQuests(null)}>
                  Wayside Table couldn’t load the quests. This one can start without one.
                </InlineError>
              ) : (
                <p className="form__hint">There’s no quest yet. This one can start without one.</p>
              )}
            </div>
          ) : (
            <Select
              label="About which quest"
              value={quest}
              onChange={(e) => setQuest(e.target.value)}
              options={[
                { value: "", label: "No quest yet" },
                ...(quests ?? []).map((q) => ({ value: q.id, label: q.title })),
              ]}
            />
          ))}

        <Field
          label={kind === "question" ? "The question" : "Title"}
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder={kind === "question" ? "Did anyone keep the brass split-key?" : undefined}
          maxLength={200}
          error={titleErr}
        />
        <Textarea
          label="Message"
          rows={4}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          error={bodyErr}
        />

        <div className="form__row">
          <span className="form__lab">Who can see it</span>
          <div>
            {shown ? (
              <AudienceControl value={shown} onChange={setAudience} roster={roster} gm={gm} use="thread" />
            ) : (
              <span className="faint">…</span>
            )}
          </div>
          {audienceHint && <p className="form__hint">{audienceHint}</p>}
        </div>

        {kind !== "rumour" && <AboutPick campaignId={campaignId} value={about} onChange={setAboutChoice} />}

        {error && (
          <Banner kind="warn" title="Wayside Table couldn’t post your thread">
            {error}
          </Banner>
        )}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy}>
            {busy ? "Posting…" : kind === "question" ? "Ask" : "Post"}
          </Button>
          <Button
            variant="ghost"
            onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(boardHref(campaignId)))}
          >
            Cancel
          </Button>
        </FormActions>
      </Form>
    </Doc>
  );
}
