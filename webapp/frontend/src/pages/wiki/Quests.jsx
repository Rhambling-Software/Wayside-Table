/**
 * Quests — the wiki's quest log (WIKI-13, lane 8 PR P5, #734; the drawing is
 * lane6d `quests`). Redraws the old read-only `QuestLog.jsx` over the new
 * server (`GET/POST …/lore/quests`, lane 8 PR 4): a quest is a wiki page now,
 * and its audience (D166/D167) does what `player_visible` used to.
 *
 * **The order is the server's** (`quest_service.list_quests_for_viewer`:
 * open before closed, then by age). The page groups it the way the drawing's
 * log does: **Rumours waiting for the GM** first (a GM's alone — a player
 * reads a rumoured quest with the others, marked Rumour), then each status.
 *
 * A quest opens as its own wiki page (WIKI-3), and a new one is a new page:
 * "A new quest" creates it through the quick add and goes straight to its
 * editor (PR-079).
 *
 * **Departures, for want of a server (say so rather than add one):**
 * - The log is grouped by status, not "one arc to a chapter, main quests
 *   first": `QuestPageResponse` carries neither the arc nor main/side.
 *
 * A GM's rumours carry Confirm as quest and Not canon (IS-155, D242): the
 * first sets the quest active, the second deletes the page (it waits in
 * Deleted articles). A quest's own facts and objectives, and the GM's quest
 * editor, are on its page (`QuestFacts.jsx`, #925).
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Form,
  FormActions,
  InlineError,
  Modal,
  Section,
  Select,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { createQuestPage, fetchQuestPages, updateQuestDetails } from "../../api/planning.js";
import { deleteLoreEntry } from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { QUESTS, WIKI } from "../../vocabulary.js";
import { rowPlace } from "../../utils/focusSoon.js";
import "./Quests.css";

const STATUS = {
  rumored: { label: "Rumor", kind: "warn" },
  active: { label: "Active", kind: "on" },
  completed: { label: "Completed", kind: "default" },
  failed: { label: "Failed", kind: "default" },
  abandoned: { label: "Abandoned", kind: "default" },
};
const ORDER = ["active", "rumored", "completed", "failed", "abandoned"];
const GROUP_TITLE = {
  active: "Active",
  rumored: "Rumors",
  completed: "Completed",
  failed: "Failed",
  abandoned: "Abandoned",
};

const NEW_QUEST = "quest-new";

function sessionWord(id, sessions) {
  const s = id && sessions.find((x) => x.id === id);
  if (!s) return null;
  return s.number != null ? `Session ${s.number}` : s.title || "a session";
}

function QuestRow({ campaignId, quest, sessions, actions }) {
  const started = sessionWord(quest.introduced_session_id, sessions);
  const ended = sessionWord(quest.resolved_session_id, sessions);
  const st = STATUS[quest.status] ?? { label: quest.status, kind: "default" };
  return (
    <li className={`qrow qrow--${quest.status}`}>
      <span className="qrow__dot" aria-hidden="true" />
      <span className="qrow__main">
        <Link className="qrow__title" to={`/campaigns/${campaignId}/wiki/${quest.id}`}>
          {quest.title}
        </Link>
        {quest.player_summary && <span className="qrow__sum">{quest.player_summary}</span>}
      </span>
      <span className="qrow__end">
        <Chip kind={st.kind}>{st.label}</Chip>
        {quest.audience_kind === "gm" && <Chip kind="gm">GMs only</Chip>}
        {started && (
          <span className="faint">
            Started: {started}
            {ended && ended !== started ? ` · ended: ${ended}` : ""}
          </span>
        )}
        {actions}
      </span>
    </li>
  );
}

function NewQuestForm({ campaignId, onDone, onCancel }) {
  const [title, setTitle] = useState("");
  const [audience, setAudience] = useState("gm");
  const create = useAsync(async () => {
    const quest = await createQuestPage(campaignId, { title: title.trim(), audience_kind: audience });
    onDone(quest);
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (title.trim()) create.run();
      }}
    >
      <Field label="Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
      <Select
        label="Who sees the quest"
        value={audience}
        onChange={(e) => setAudience(e.target.value)}
        options={[
          { value: "gm", label: "GMs only, for now" },
          { value: "table", label: "The whole table" },
        ]}
      />
      {create.failed && <InlineError onRetry={create.retry}>It didn’t save. {create.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={create.busy} why={!title.trim() ? "Give it a title." : undefined}>
          Make it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

export default function Quests() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { gm } = useIsGm(campaignId);
  const [adding, setAdding] = useState(false);
  const [sessions, setSessions] = useState([]);
  const [acting, setActing] = useState(null); // the rumour being confirmed or dropped
  const [dropping, setDropping] = useState(null); // asking "Not canon?": { q, moveOn }
  const [problem, setProblem] = useState(null);

  const load = useAsync(() => fetchQuestPages(campaignId), { keep: true });
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);
  useEffect(() => {
    let alive = true;
    fetchSessions(campaignId)
      .then((list) => alive && setSessions(Array.isArray(list) ? list : []))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [campaignId]);

  const all = useMemo(() => load.result ?? [], [load.result]);
  const rumours = gm ? all.filter((q) => q.status === "rumored") : [];
  const groups = ORDER.map((st) => ({
    st,
    quests: all.filter((q) => q.status === st && !(gm && st === "rumored")),
  })).filter((g) => g.quests.length > 0);

  // IS-155: a rumour becomes a quest, or goes (a page deleted is in Deleted
  // articles, so "Not canon" can be undone there).
  const confirm = async (q, moveOn) => {
    setActing(q.id);
    setProblem(null);
    try {
      await updateQuestDetails(campaignId, q.id, { status: "active" });
      await run();
      moveOn();
    } catch {
      setProblem(`${q.title} is still a rumor. Try again.`);
    } finally {
      setActing(null);
    }
  };
  const drop = async ({ q, moveOn }) => {
    setDropping(null);
    setActing(q.id);
    setProblem(null);
    try {
      await deleteLoreEntry(campaignId, q.id);
      await run();
    } catch {
      setProblem(`${q.title} wasn’t removed. Try again.`);
    } finally {
      setActing(null);
      // Either way: the button that asked was off meanwhile, and lost the focus.
      moveOn();
    }
  };
  const rumourActions = (q) => (
    <span className="row-wrap qrow__acts">
      <Button
        size="sm"
        variant="primary"
        data-rowact="confirm"
        busy={acting === q.id}
        disabled={acting != null && acting !== q.id}
        onClick={(e) => confirm(q, rowPlace(e.currentTarget, NEW_QUEST))}
      >
        Confirm as quest
      </Button>
      <Button
        size="sm"
        variant="ghost"
        data-rowact="drop"
        disabled={acting != null}
        onClick={(e) => setDropping({ q, moveOn: rowPlace(e.currentTarget, NEW_QUEST) })}
      >
        Not canon
      </Button>
    </span>
  );

  const newQuest = gm && (
    <Button size="sm" id={NEW_QUEST} onClick={() => setAdding(true)}>
      + A new quest
    </Button>
  );

  return (
    <Doc className="qb qb-wiki" label={WIKI} title={QUESTS} meta={all.length > 0 ? newQuest : undefined}>
      {load.failed && (
        <Banner kind="warn" title="The quest log didn’t load" actions={<Button onClick={load.retry}>Try again</Button>}>
          The quests are all still there.
        </Banner>
      )}
      {!load.result ? (
        !load.failed && <Busy>Loading the quest log…</Busy>
      ) : all.length === 0 ? (
        <p className="muted">No quests yet. {newQuest}</p>
      ) : (
        <div className="qlog">
          {problem && (
            <Banner kind="warn" title={problem} actions={<Button onClick={() => setProblem(null)}>Close</Button>} />
          )}
          {rumours.length > 0 && (
            <Section title={`Rumors waiting for the GM · ${rumours.length}`} first className="qlog__rumours">
              <ul className="qlist">
                {rumours.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} sessions={sessions} actions={rumourActions(q)} />
                ))}
              </ul>
            </Section>
          )}
          {groups.map((g, i) => (
            <Section key={g.st} title={`${GROUP_TITLE[g.st]} · ${g.quests.length}`} first={i === 0 && rumours.length === 0}>
              <ul className="qlist">
                {g.quests.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} sessions={sessions} />
                ))}
              </ul>
            </Section>
          ))}
        </div>
      )}
      <Modal
        open={dropping != null}
        onClose={() => setDropping(null)}
        tier="confirm"
        title={dropping ? `${dropping.q.title} isn’t canon?` : "Not canon?"}
        consequence="The rumor goes from the quest log. It’s kept in Deleted articles, where you can put it back."
        confirmLabel="Not canon"
        confirmVariant="danger"
        onConfirm={() => dropping && drop(dropping)}
      />
      <Modal open={adding} onClose={() => setAdding(false)} title="A new quest">
        {adding && (
          <NewQuestForm
            campaignId={campaignId}
            onDone={(quest) => {
              setAdding(false);
              if (quest?.id) navigate(`/campaigns/${campaignId}/wiki/${quest.id}/edit`);
              else run();
            }}
            onCancel={() => setAdding(false)}
          />
        )}
      </Modal>
    </Doc>
  );
}
