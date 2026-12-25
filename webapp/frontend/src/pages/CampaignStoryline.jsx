/**
 * Storyline — the story, and the timeline (CAMP-6, D47, #729).
 *
 * D47 is a reduction and this page is the shape of it. Storyline used to be
 * four things: a generated story, milestones on a rail, a "journal" of
 * everyone's session notes, and a Wiki tab with a suggested-updates row. It is
 * two now. The journal has gone — each session keeps its own notes (D30) — and
 * the wiki pieces went back to the wiki, which is why this file is no longer
 * the wiki's front page (`pages/wiki/Front.jsx` is, since lane 8 PR P1; the
 * address `/wiki` is unchanged).
 *
 * What is left is worth saying plainly, because each half has its own rules:
 *
 * **The story** is prose in chapters, written from the recaps and editable by
 * the GM. A missing story is not an error — it is "No story yet", in one of
 * three wordings — and *anything else* is (WK-028). The server says so with a
 * 404, and collapsing that into the failure case is the one mistake this page
 * is most likely to make.
 *
 * **The timeline** is sessions, milestones and the wiki's own events on one
 * line each (`IS-094`, `IS-358`, `IS-359`). Three things about it come from
 * the server and are not re-derived here:
 *
 * - `editable` decides whether a row has Edit and Remove. It is true only for
 *   a GM and only for a milestone with a row behind it, so a generated NPC
 *   reappearance and every wiki line are read-only without this page having to
 *   know why — D36, a target appears only when it can work.
 * - `id` is a string and sometimes composite (`npc:…`, `{entry}:{event}`). It
 *   is a React key. What may be written to is `editable`.
 * - Visibility is filtered by the reader on the server, through the wiki's own
 *   predicate. Nothing that arrives here wants hiding again.
 *
 * The whole list is fetched once and the filter row narrows it in the browser.
 * `?kinds=` exists and is used where a caller wants one kind
 * (`CampaignHighlights` asks for `session`); here the four buttons are four
 * views of one answer, so pressing one is instant and cannot fail.
 *
 * **Session numbers** (#760). The drawing's rows read "S13" and its footer
 * "last updated after Session 13". Sessions have numbers now and the timeline
 * carries `session_number`, but this page was built before they did: a row is
 * still its date and the footer names the session by its title. Drawing the
 * number here is the storyline's own follow-up, not D86's four places.
 */

import { Fragment, useContext, useEffect, useId, useMemo, useRef, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Card,
  ChipButton,
  Columns,
  Doc,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  List,
  ListRow,
  Modal,
  Section,
  SectionBoundary,
  Segmented,
  Select,
  Textarea,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { useIsGm } from "../hooks/useCampaignRole.js";
import { AuthContext } from "../hooks/authContext.js";
import {
  appendStorylineChapter,
  createMilestone,
  deleteMilestone,
  fetchCampaign,
  fetchStoryline,
  fetchTimeline,
  regenerateStoryline,
  updateCampaign,
  updateMilestone,
  updateStoryline,
} from "../api/campaigns.js";
import { STORYLINE, THE_STORY, THE_TIMELINE } from "../vocabulary.js";
import { RecapText } from "../wiki/RecapText.jsx";
import { plainWikiText } from "../wiki/plainWikiText.js";
import { focusIfLost } from "../utils/focusSoon.js";
import "./CampaignStoryline.css";

/* ── Words for things ─────────────────────────────────────────────────────── */

/** "Mon 8 Sep" — the weekday and the date, in the reader's own order. */
export function dayText(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

/** A small number as the rest of the product says it: numerals, and "No" for none. */
export function count(n) {
  return n === 0 ? "No" : String(n);
}

/** `YYYY-MM-DD` for a date input, in the reader's own zone. */
export function dateValue(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (v) => String(v).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/**
 * A date the GM picked, as the instant the server stores.
 *
 * Noon rather than midnight on purpose: a milestone is a day, not a moment,
 * and midnight local lands on the day before in half the world's zones once it
 * has been through UTC. Noon is the hour that survives the round trip
 * everywhere.
 */
export function dateInstant(value) {
  if (!value) return null;
  const [y, m, d] = value.split("-").map(Number);
  if (!y || !m || !d) return null;
  return new Date(y, m - 1, d, 12, 0, 0).toISOString();
}

/** The story, as the paragraphs and chapter headings it is written in. */
const CHAPTER = /^Chapter\s+\d+\s*[—–-]/i;

/** A paragraph that is only rule characters — a markdown thematic break
 * (`---`, `***`, a run of em dashes) an LLM sometimes drops between
 * sections. It is not prose and not a heading, so it is dropped rather than
 * printed as a literal line of dashes (#773). */
const RULE_ONLY = /^[-–—*_\s]{3,}$/;

export function chapters(body) {
  // A heading is words (it is also the chapter list's title and an anchor's
  // text); a paragraph keeps its markup, for `Prose` to draw the links in.
  return (body ?? "")
    .split(/\n{2,}/)
    .map((text) => text.trim())
    .filter(Boolean)
    .filter((text) => !RULE_ONLY.test(text))
    .map((text) => {
      const heading = CHAPTER.test(text);
      return { heading, text: heading ? plainWikiText(text) : text };
    });
}

/**
 * The story's chapter headings, each with the anchor it is drawn with and the
 * title the chapter list shows (D110). The anchor is the chapter's own number
 * — `Chapter 3 — The Ledger Room` is `#chapter-3` — so a link to a chapter
 * still lands after the chapters around it are rewritten. A number written
 * twice (the story is prose an LLM wrote, and a GM can edit) keeps the first
 * its number and gives the next one `-2`, so no two headings share an anchor.
 */
export function chapterHeads(body) {
  const taken = new Set();
  return chapters(body)
    .filter((part) => part.heading)
    .map(({ text }, i) => {
      const n = /^Chapter\s+(\d+)/i.exec(text)?.[1] ?? String(i + 1);
      let id = `chapter-${n}`;
      for (let k = 2; taken.has(id); k += 1) id = `chapter-${n}-${k}`;
      taken.add(id);
      return { id, n, text, title: text.replace(CHAPTER, "").trim() || text };
    });
}

/** The timeline section's anchor, for "Jump to the timeline". */
export const TIMELINE_ID = "timeline";

/** The eight marks a milestone may wear, and what each is called aloud. */
const MARKS = [
  ["xp", "XP"],
  ["good", "Good"],
  ["map", "Map"],
  ["quests", "Quests"],
  ["people", "People"],
  ["places", "Places"],
  ["loot", "Loot"],
  ["lore", "Lore"],
];

/** The five voices offered. The field is free text; these are suggestions. */
const VOICES = [
  "Epic fantasy prose",
  "A neutral chronicle",
  "An in-world historian",
  "A bard",
  "A news report",
];

/* ── Waiting for something a worker writes ────────────────────────────────── */

/**
 * Writing the story, or one chapter of it.
 *
 * Both are queued work the page cannot wait on — the server answers 202 and a
 * worker does the writing — so the page says what is happening and asks again
 * until the answer changes (`WK-018`, `IS-369`: a line where the action was
 * taken, never a banner that vanishes). The answer has changed when the story
 * was written at another time than before (`version`), not when there is one:
 * the old story is there all along (#1718). It gives up after a few minutes
 * rather than asking for ever, and says so; the chapter may still come.
 */
const ASK_EVERY = 5000;
const GIVE_UP_AFTER = 3 * 60 * 1000;

function useWriting(version, onCheck) {
  // { what: "all" | "append", from: the version it was asked for over, late }
  const [asked, setAsked] = useState(null);
  const check = useRef(onCheck);
  useEffect(() => {
    check.current = onCheck;
  });

  const waiting = Boolean(asked) && !asked.late && asked.from === version;

  useEffect(() => {
    if (!waiting) return undefined;
    const started = Date.now();
    const timer = setInterval(() => {
      if (Date.now() - started > GIVE_UP_AFTER) setAsked((was) => was && { ...was, late: true });
      else check.current?.();
    }, ASK_EVERY);
    return () => clearInterval(timer);
  }, [waiting]);

  return {
    writing: waiting ? asked.what : null,
    late: Boolean(asked?.late) && asked.from === version,
    ask: (what, from) => setAsked({ what, from, late: false }),
  };
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function CampaignStoryline() {
  const { id: campaignId } = useParams();
  const { gm } = useIsGm(campaignId);

  const story = useAsync(
    async () => {
      try {
        return await fetchStoryline(campaignId);
      } catch (e) {
        // A missing story is "No story yet", not a failure (WK-028).
        if (e?.status === 404) return null;
        throw e;
      }
    },
    { keep: true },
  );

  const timeline = useAsync(() => fetchTimeline(campaignId, { kinds: "session,milestone,wiki" }), { keep: true });

  const { run: loadStory } = story;
  const { run: loadTimeline } = timeline;
  useEffect(() => {
    loadStory();
    loadTimeline();
  }, [loadStory, loadTimeline, campaignId]);

  /* The campaign, for the voice the story is written in
     (`campaigns.narrative_style`). Its failure is silent: the voice is one
     field inside an editor nobody has opened, and the page has nothing else to
     say about it. */
  const [voice, setVoice] = useState("");
  useEffect(() => {
    const ctrl = new AbortController();
    fetchCampaign(campaignId, { signal: ctrl.signal })
      .then((c) => setVoice(c?.narrative_style ?? ""))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId]);

  const storyline = story.result;
  const entries = useMemo(
    () => (Array.isArray(timeline.result) ? timeline.result : []),
    [timeline.result],
  );
  const sessions = useMemo(() => entries.filter((e) => e.kind === "session"), [entries]);
  /* "Summarised" is the server's own answer: a session's `line` is the first
     sentence of its summary, so a session with one has been written up and a
     session without has not. */
  const summarised = useMemo(() => sessions.filter((s) => s.line), [sessions]);

  const body = storyline?.body?.trim() ? storyline.body : null;
  const lastSession = sessions.find((s) => s.session_id === storyline?.last_updated_session_id);
  const newest = summarised[0];
  const nothingNew =
    summarised.length === 0 || newest?.session_id === storyline?.last_updated_session_id;

  return (
    <Doc className="qb qb-story" label={STORYLINE} title={STORYLINE}>
      <Columns className="qb-story__cols" side={body && <StoryNav body={body} />}>
        <SectionBoundary name={THE_STORY}>
          <StoryPart
            campaignId={campaignId}
            gm={gm}
            story={story}
            storyline={storyline}
            body={body}
            voice={voice}
            setVoice={setVoice}
            summarised={summarised.length}
            newest={newest}
            nothingNew={nothingNew}
            lastSession={lastSession}
          />
        </SectionBoundary>
        <SectionBoundary name={THE_TIMELINE}>
          <TimelinePart
            campaignId={campaignId}
            gm={gm}
            timeline={timeline}
            entries={entries}
            sessions={sessions}
          />
        </SectionBoundary>
      </Columns>
    </Doc>
  );
}

/* ── The way round it ─────────────────────────────────────────────────────── */

/**
 * The chapters, and "Jump to the timeline" (D110). The owner asked for "a way
 * to navigate between chapters, and to jump to the timeline", at every width:
 * a strip over the story until the window reaches the side-column breakpoint,
 * then a card beside it that stays in view as the story scrolls (`Columns`).
 * Drawn only when there is a story; with none, the timeline is the next thing
 * on the page anyway.
 */
export function StoryNav({ body }) {
  const heads = chapterHeads(body);
  return (
    <nav className="qb-story__nav" aria-label="Chapters">
      {heads.length > 0 && (
        <>
          <span className="label" aria-hidden="true">
            Chapters
          </span>
          <ol>
            {heads.map((h) => (
              <li key={h.id}>
                {/* Named in words, which the disc only draws: "Chapter 2:
                    The Accord". The words are hidden text and the disc is
                    hidden from readers, with no aria-label, so axe's
                    label-content-name-mismatch has nothing to compare
                    (#1229). "Chapter 2:" is one piece: split round the disc,
                    which is laid out as a box, it read "Chapter 2 : …". */}
                <a href={`#${h.id}`}>
                  <span className="sr-only">{`Chapter ${h.n}:`}</span>
                  <span className="qb-story__num" aria-hidden="true">
                    {h.n}
                  </span>{" "}
                  {h.title}
                </a>
              </li>
            ))}
          </ol>
        </>
      )}
      <a className="qb-story__jump" href={`#${TIMELINE_ID}`}>
        <Icon name="events" />
        Jump to the timeline
      </a>
    </nav>
  );
}

/* ── The story ────────────────────────────────────────────────────────────── */

function Prose({ body, links }) {
  // Each heading wears the anchor the chapter list links to, in order.
  const ids = chapterHeads(body).map((h) => h.id);
  const parts = [];
  let chapter = 0;
  for (const [i, part] of chapters(body).entries()) {
    if (part.heading) {
      parts.push(
        <h3 key={i} id={ids[chapter]}>
          {part.text}
        </h3>,
      );
      chapter += 1;
    } else {
      parts.push(
        <p key={i}>
          <RecapText text={part.text} links={links} />
        </p>,
      );
    }
  }
  return <div className="prose qb-story__prose">{parts}</div>;
}

function TakingLong() {
  return (
    <p className="form__hint" role="status">
      This is taking longer than usual. Reload the page later to see whether it’s done.
    </p>
  );
}

function StoryPart({
  campaignId,
  gm,
  story,
  storyline,
  body,
  voice,
  setVoice,
  summarised,
  newest,
  nothingNew,
  lastSession,
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [draftVoice, setDraftVoice] = useState("");
  const [asking, setAsking] = useState(false);
  const voiceList = useId();
  const reasonId = useId();

  const { run: reload } = story;
  const generatedAt = storyline?.generated_at ?? null;
  const { writing, late, ask } = useWriting(generatedAt, reload);
  const waitId = useId();

  const save = useAsync(async () => {
    await updateStoryline(campaignId, { body: draft });
    if (draftVoice !== voice) {
      await updateCampaign(campaignId, { narrative_style: draftVoice });
      setVoice(draftVoice);
    }
    await reload();
    setEditing(false);
  });

  const write = useAsync(async (what) => {
    if (what === "append") await appendStorylineChapter(campaignId);
    else await regenerateStoryline(campaignId);
    ask(what, generatedAt);
  });

  const dirty = editing && (draft !== (storyline?.body ?? "") || draftVoice !== voice);
  useLeaveGuard(dirty, "the story");

  const open = () => {
    setDraft(storyline?.body ?? "");
    setDraftVoice(voice);
    save.reset();
    setEditing(true);
  };

  if (story.status === "idle" || (story.busy && storyline === undefined)) {
    return (
      <Section title={THE_STORY} first>
        <Busy>Loading the story…</Busy>
      </Section>
    );
  }

  // One check that fails while a chapter is being written is not news.
  if (story.failed && !writing) {
    return (
      <Section title={THE_STORY} first>
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the storyline"
          actions={
            <Button size="sm" onClick={story.retry}>
              Try again
            </Button>
          }
        >
          Nothing is lost.
        </Banner>
      </Section>
    );
  }

  if (editing) {
    return (
      <Section title={THE_STORY} first>
        <Form onSubmit={() => save.run()}>
          <Field
            label="Voice"
            className="qb-story__voice"
            list={voiceList}
            value={draftVoice}
            onChange={(e) => setDraftVoice(e.target.value)}
            hint="Or: a neutral chronicle, an in-world historian, a bard, a news report."
          />
          {/* The five offered (CA-072). Each option is its own text rather
              than a `value` with an empty body: in a datalist the text *is*
              the suggestion, and one of the two is what a reader is read. */}
          <datalist id={voiceList}>
            {VOICES.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </datalist>
          <Textarea
            label={THE_STORY}
            className="qb-story__edit"
            rows={10}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          {save.failed && (
            <Banner kind="warn" title="Wayside Table couldn’t save the story">
              {whyItFailed(save.error, "What you wrote is still here — save again.")}
            </Banner>
          )}
          <FormActions>
            <Button type="submit" variant="primary" busy={save.busy}>
              {save.busy ? "Saving…" : save.failed ? "Save again" : "Save"}
            </Button>
            <Button variant="ghost" onClick={() => setEditing(false)}>
              Cancel
            </Button>
          </FormActions>
        </Form>
      </Section>
    );
  }

  if (!body) {
    /* Three wordings, and which one depends on who is reading and on whether
       there is anything to write from (WK-022, WK-023, WK-024). */
    const ready = gm && summarised > 0;
    const one = summarised === 1;
    return (
      <Section title={THE_STORY} first>
        <p className="muted qb-story__none">
          {!gm
            ? "No story yet. It starts after the first session has been played and summarized."
            : ready
              ? `No story yet. ${count(summarised)} ${one ? "session has" : "sessions have"} been summarized, so it can be written from ${one ? "it" : "them"} now.`
              : "No story yet. It’s written from summarized sessions, and there are none yet."}
        </p>
        {ready && (
          <div className="row-wrap">
            <Button
              variant="primary"
              busy={write.busy || Boolean(writing)}
              onClick={() => write.run("all")}
            >
              Write it from the recaps
            </Button>
          </div>
        )}
        {writing && (
          <Busy>It is being written from the recaps… it appears here when it is done.</Busy>
        )}
        {late && <TakingLong />}
        {write.failed && (
          <Banner
            kind="warn"
            title="Wayside Table couldn’t write the story"
            actions={
              <Button size="sm" onClick={write.retry}>
                Try again
              </Button>
            }
          >
            Nothing has changed.
          </Banner>
        )}
      </Section>
    );
  }

  const nextChapter = Math.max(0, ...chapterHeads(body).map((h) => Number(h.n))) + 1;

  return (
    <Section
      title={THE_STORY}
      first
      head={
        gm ? (
          <span className="row-wrap">
            {/* `disabled` rather than the kit's `why`, which is the one case
                `Button` allows it in: the reason is on the page already, under
                the head, where WK-014 puts it — "the reason is on the page,
                not in a tooltip". Said in the head instead, it is a sentence
                between three buttons. */}
            <Button
              size="sm"
              busy={write.busy || Boolean(writing)}
              disabled={nothingNew}
              aria-describedby={nothingNew ? reasonId : undefined}
              onClick={() => write.run("append")}
            >
              Add a chapter
            </Button>
            {/* An edit started now would be saved over the chapter that is on
                its way. The line under the head says what it waits for. */}
            <Button
              size="sm"
              variant="ghost"
              disabled={Boolean(writing)}
              aria-describedby={writing ? waitId : undefined}
              onClick={open}
            >
              Edit
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={Boolean(writing)}
              aria-describedby={writing ? waitId : undefined}
              onClick={() => setAsking(true)}
            >
              Rewrite it all…
            </Button>
          </span>
        ) : undefined
      }
    >
      {nothingNew && !writing && (
        <p className="form__hint qb-story__reason" id={reasonId}>
          Nothing new to add: every played session is in the story.
        </p>
      )}
      {writing && (
        <div id={waitId}>
          <Busy>
            {writing === "append"
              ? `Writing Chapter ${nextChapter} from ${newest?.title || "the last session"}… it appears here when it is done.`
              : "It is being written again from every recap… it appears here when it is done."}
          </Busy>
        </div>
      )}
      {late && <TakingLong />}
      {write.failed && (
        <Banner
          kind="warn"
          title={`Wayside Table couldn’t write chapter ${nextChapter}`}
          actions={
            <Button size="sm" onClick={write.retry}>
              Try again
            </Button>
          }
        >
          The story is as it was.
        </Banner>
      )}

      <Prose body={body} links={storyline?.body_links} />

      <p className="faint qb-story__foot">
        {lastSession?.title
          ? `Written from the recaps · last updated after ${lastSession.title}`
          : "Written from the recaps"}
      </p>

      <Modal
        open={asking}
        onClose={() => setAsking(false)}
        tier="confirm"
        title="Rewrite the whole story?"
        consequence="It is written again from every recap, and your edits to it are replaced."
        confirmLabel="Rewrite it"
        onConfirm={() => {
          setAsking(false);
          write.run("all");
        }}
      />
    </Section>
  );
}

/* ── The timeline ─────────────────────────────────────────────────────────── */

const KINDS = [
  ["", "Everything"],
  ["session", "Sessions"],
  ["milestone", "Milestones"],
  ["wiki", "From the wiki"],
];

const KIND_WORD = { session: "Session", milestone: "Milestone", wiki: "From the wiki" };
/* The drawing's own three (lane2c, `timelinePart`): a milestone wears its
   mark when it has one, and the kind's glyph when it has not. */
const KIND_ICON = { session: "sessions", wiki: "wiki", milestone: "xp" };

/** What a row says under its title: what it is, when it was, and the line. */
export function rowSub(entry) {
  const source = entry.source
    ? `From ${entry.source.entry_title}’s page, ${entry.source.chapter}`
    : null;
  return [KIND_WORD[entry.kind], dayText(entry.at), entry.line, source]
    .filter(Boolean)
    .join(" · ");
}

/** What a row says under its title, with where it falls in the story first (#126). An age is in italics. */
function rowSubNode(entry) {
  const rest = rowSub(entry);
  if (!entry.world_label) return rest;
  return (
    <>
      <span className="qb-tl__world">{entry.world_age ? <em>{entry.world_label}</em> : entry.world_label}</span>
      {" · "}
      {rest}
    </>
  );
}

/* ── "As we played" and "In the world" (#126, C11) ─────────────────────────── */

const ORDERS = [
  { value: "played", label: "As we played" },
  { value: "world", label: "In the world" },
];

const orderKey = (campaignId, me) => `qb:storyline-order:${campaignId}:${me}`;

function readOrder(key) {
  try {
    return localStorage.getItem(key) === "world" ? "world" : "played";
  } catch {
    return "played";
  }
}
function writeOrder(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* storage unavailable: the choice holds for this visit */
  }
}

/** Lines with a place in the story, in order, and the rest (kept in the order they came in). */
export function worldOrder(rows) {
  const dated = rows.filter((r) => r.world_sort != null);
  dated.sort((a, b) => a.world_sort - b.world_sort || new Date(a.at) - new Date(b.at));
  return { dated, undated: rows.filter((r) => r.world_sort == null) };
}

/**
 * How long after one session the next began, in the calendar's own days:
 * from the last day the first covered to the first day of the next. The
 * numbers are the engine's sort numbers, so a festival day counts as the day
 * it is. null when they overlap.
 */
export function gapText(previousEnd, nextStart) {
  const days = nextStart - previousEnd;
  if (!Number.isFinite(days) || days < 0) return null;
  if (days === 0) return "The same day";
  if (days === 1) return "The next day";
  return `${days} days later`;
}

/** A milestone's fields, as the form holds them. */
function fieldsFrom(entry) {
  return {
    title: entry?.title ?? "",
    description: entry?.line ?? "",
    session_id: entry?.session_id ?? "",
    date: dateValue(entry?.at),
    icon: entry?.mark ?? "",
  };
}

/** Those fields, as the server takes them. `entry` is the milestone being
 * changed: a day left as it was is not sent, so its hour, and with it its
 * place among that day's lines, stays (#1725). */
function toBody(fields, entry = null) {
  const body = {
    title: fields.title.trim(),
    description: fields.description.trim() || null,
    session_id: fields.session_id || null,
    icon: fields.icon || null,
  };
  if (!entry || fields.date !== dateValue(entry.at)) body.milestone_date = dateInstant(fields.date);
  return body;
}

/** Why a save failed: the server's reason when it refused, else that it is ours. */
const whyItFailed = (error, next) =>
  `${error?.status >= 400 && error.status < 500 ? error.message : "Something went wrong on our side."} ${next}`;

function MilestoneForm({ fields, setFields, sessions, busy, submitLabel, onSubmit, onCancel }) {
  const markId = useId();
  const set = (key) => (e) => setFields({ ...fields, [key]: e.target.value });

  return (
    <Form className="qb-tl__form" onSubmit={onSubmit}>
      <Field label="Milestone" value={fields.title} onChange={set("title")} />
      <FormTwo>
        <Select
          label="Session"
          value={fields.session_id}
          onChange={set("session_id")}
          options={[
            { value: "", label: "No session" },
            ...sessions.map((s) => ({ value: s.session_id, label: s.title || "A session" })),
          ]}
        />
        <Field label="Date" type="date" value={fields.date} onChange={set("date")} />
      </FormTwo>
      <div className="form__row">
        <span className="form__lab" id={markId}>
          Mark
        </span>
        <div className="row-wrap" role="group" aria-labelledby={markId}>
          {MARKS.map(([name, label]) => (
            <ChipButton
              key={name}
              icon={name}
              aria-label={label}
              pressed={fields.icon === name}
              onClick={() => setFields({ ...fields, icon: fields.icon === name ? "" : name })}
            />
          ))}
        </div>
      </div>
      <Field
        label={
          <>
            A line about it <span className="faint qb-tl__opt">· optional</span>
          </>
        }
        value={fields.description}
        onChange={set("description")}
      />
      <FormActions>
        <Button
          type="submit"
          variant="primary"
          busy={busy}
          why={fields.title.trim() ? undefined : "Give the milestone a name first."}
        >
          {busy ? "Saving…" : submitLabel}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function TimelinePart({ campaignId, gm, timeline, entries, sessions }) {
  const [only, setOnly] = useState("");
  // Remembered for each person, per campaign; storage may be off (try/catch).
  const auth = useContext(AuthContext);
  const orderStore = orderKey(campaignId, auth?.user?.id ?? "anon");
  const [orderChoice, setOrderChoice] = useState(() => readOrder(orderStore));
  const [orderFor, setOrderFor] = useState(orderStore);
  if (orderFor !== orderStore) {
    setOrderFor(orderStore);
    setOrderChoice(readOrder(orderStore));
  }
  const pickOrder = (value) => {
    setOrderChoice(value);
    writeOrder(orderStore, value);
  };
  const [adding, setAdding] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [fields, setFields] = useState(() => fieldsFrom(null));
  const [going, setGoing] = useState(null);
  /* What was just removed, and everything needed to put it back. D12's
     lightest tier: it happens, and the way back is beside where it happened. */
  const [removed, setRemoved] = useState(null);

  const { run: reload } = timeline;

  // Where the keyboard goes when a form or a button that was pressed leaves.
  const uid = useId();
  const editId = (id) => `${uid}-edit-${id}`;
  const toAdd = () => focusIfLost(`${uid}-add`);
  const toRow = (id) =>
    focusIfLost(() => document.getElementById(editId(id)) ?? document.getElementById(`${uid}-add`));

  const add = useAsync(async () => {
    await createMilestone(campaignId, toBody(fields));
    await reload();
    setAdding(false);
    toAdd();
  });

  const edit = useAsync(async (milestoneId) => {
    await updateMilestone(campaignId, milestoneId, toBody(fields, entries.find((e) => e.id === milestoneId)));
    await reload();
    setEditingId(null);
    toRow(milestoneId);
  });

  const remove = useAsync(async (entry) => {
    setGoing(entry.id);
    await deleteMilestone(campaignId, entry.id);
    await reload();
    setRemoved(entry);
    setGoing(null);
    focusIfLost(`${uid}-undo`);
  });

  const undo = useAsync(async (entry) => {
    /* Put back where it was, to the instant: the timeline places a milestone
       by its own date first, so writing `at` back as the date restores the
       row's place whether it had a date of its own before or took the
       session's. */
    const put = await createMilestone(campaignId, {
      title: entry.title,
      description: entry.line || null,
      session_id: entry.session_id || null,
      milestone_date: entry.at,
      icon: entry.mark || null,
    });
    await reload();
    setRemoved(null);
    toRow(put?.id);
  });

  // A timeline that couldn't be read again still has the row that just went.
  const rows = entries.filter((e) => (!only || e.kind === only) && e.id !== removed?.id);
  // The switch is offered once something has a place in the story.
  const hasWorld = entries.some((e) => e.world_sort != null);
  const inWorld = hasWorld && orderChoice === "world";
  const worldRows = inWorld ? worldOrder(rows) : null;
  const loaded = Array.isArray(timeline.result);
  const loading = !loaded && !timeline.failed && timeline.status !== "done";

  /* One line of the timeline: its edit form when it is being edited, else the
     row. In "In the world" order a session that follows another says how long
     after (#126). */
  const renderRow = (entry, i, list, withGaps) => {
    let gap = null;
    if (withGaps && entry.kind === "session" && entry.world_sort != null) {
      const before = list.slice(0, i).reverse().find((e) => e.kind === "session" && e.world_end_sort != null);
      if (before) gap = gapText(before.world_end_sort, entry.world_sort);
    }
    const row =
            entry.id === editingId ? (
              <li key={entry.id}>
                <div className="list__main">
                  {edit.failed && (
                    <Banner kind="warn" title="Wayside Table couldn’t save the milestone">
                      {whyItFailed(edit.error, "What you typed is still here — save again.")}
                    </Banner>
                  )}
                  <MilestoneForm
                    fields={fields}
                    setFields={setFields}
                    sessions={sessions}
                    busy={edit.busy}
                    submitLabel="Save"
                    onSubmit={() => edit.run(entry.id)}
                    onCancel={() => {
                      setEditingId(null);
                      toRow(entry.id);
                    }}
                  />
                </div>
              </li>
            ) : (
              <ListRow
                key={entry.id}
                leading={<Icon name={entry.mark || KIND_ICON[entry.kind]} />}
                title={entry.title || "Untitled"}
                sub={rowSubNode(entry)}
                end={
                  entry.editable ? (
                    <span className="hist__acts">
                      <Button size="sm" variant="ghost" id={editId(entry.id)} onClick={() => startEdit(entry)}>
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        busy={remove.busy && going === entry.id}
                        onClick={() => remove.run(entry)}
                      >
                        Remove
                      </Button>
                    </span>
                  ) : undefined
                }
              />
            );
    return gap ? (
      <Fragment key={entry.id}>
        <li className="qb-tl__gap faint">{gap}</li>
        {row}
      </Fragment>
    ) : (
      row
    );
  };

  const startAdd = () => {
    setFields(fieldsFrom(null));
    setEditingId(null);
    add.reset();
    setAdding(true);
  };
  const startEdit = (entry) => {
    setFields(fieldsFrom(entry));
    setAdding(false);
    edit.reset();
    setEditingId(entry.id);
  };

  return (
    <Section
      title={THE_TIMELINE}
      id={TIMELINE_ID}
      head={
        gm ? (
          <Button size="sm" id={`${uid}-add`} onClick={startAdd}>
            <Icon name="add" />
            Add a milestone
          </Button>
        ) : undefined
      }
    >
      {hasWorld && (
        <Segmented label="Order" options={ORDERS} value={orderChoice} onChange={pickOrder} className="qb-tl__order" />
      )}
      <div className="filters" role="group" aria-label="Show">
        {KINDS.map(([kind, label]) => (
          <ChipButton key={kind || "all"} pressed={only === kind} onClick={() => setOnly(kind)}>
            {label}
          </ChipButton>
        ))}
      </div>

      {adding && (
        <Card className="qb-tl__add">
          {add.failed && (
            <Banner kind="warn" title="Wayside Table couldn’t add the milestone">
              {whyItFailed(add.error, "What you typed is still here — add it again.")}
            </Banner>
          )}
          <MilestoneForm
            fields={fields}
            setFields={setFields}
            sessions={sessions}
            busy={add.busy}
            submitLabel="Add it"
            onSubmit={() => add.run()}
            onCancel={() => {
              setAdding(false);
              toAdd();
            }}
          />
        </Card>
      )}

      {loading && <Busy>Loading the timeline…</Busy>}

      {timeline.failed && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load the timeline"
          actions={
            <Button size="sm" onClick={timeline.retry}>
              Try again
            </Button>
          }
        >
          Nothing is lost.
        </Banner>
      )}

      {(loaded || timeline.status === "done") && entries.length === 0 && (
        <p className="muted">
          {gm
            ? "Nothing on the timeline yet. Sessions arrive here as they are played; milestones are yours to add."
            : "Nothing on the timeline yet. It fills as sessions are played."}
        </p>
      )}

      {entries.length > 0 && rows.length === 0 && (
        <p className="muted">Nothing on the timeline of that kind yet.</p>
      )}

      {inWorld && worldRows.dated.length > 0 && (
        <List>{worldRows.dated.map((entry, i) => renderRow(entry, i, worldRows.dated, true))}</List>
      )}

      {inWorld && worldRows.undated.length > 0 && (
        <>
          <h3 className="qb-tl__undated">No date in the story</h3>
          <List>{worldRows.undated.map((entry, i) => renderRow(entry, i, worldRows.undated, false))}</List>
        </>
      )}

      {!inWorld && rows.length > 0 && <List>{rows.map((entry, i) => renderRow(entry, i, rows, false))}</List>}

      {remove.failed && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t remove the milestone"
          actions={
            <Button size="sm" onClick={remove.retry}>
              Try again
            </Button>
          }
        >
          It is still on the timeline.
        </Banner>
      )}

      {removed && (
        <Banner
          kind="quiet"
          className="qb-tl__undo"
          title={`Removed “${removed.title}”`}
          actions={
            <Button size="sm" id={`${uid}-undo`} busy={undo.busy} onClick={() => undo.run(removed)}>
              Undo
            </Button>
          }
        >
          {undo.failed ? "Wayside Table couldn’t put it back. Try again." : null}
        </Banner>
      )}
    </Section>
  );
}
