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
 * - Rumours have no Confirm as quest / Not canon (IS-155): there is no route
 *   that changes a quest's status yet.
 * - The quest page's own facts — status, given by, reward, objectives, the
 *   quest editor (IS-100 to IS-104, PR-077) — have no read or write route
 *   beyond this list; a quest page is an ordinary article until they do.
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
import { createQuestPage, fetchQuestPages } from "../../api/planning.js";
import { fetchSessions } from "../../api/sessions.js";
import { QUESTS, WIKI } from "../../vocabulary.js";
import "./Quests.css";

const STATUS = {
  rumored: { label: "Rumour", kind: "warn" },
  active: { label: "Active", kind: "on" },
  completed: { label: "Completed", kind: "default" },
  failed: { label: "Failed", kind: "default" },
  abandoned: { label: "Abandoned", kind: "default" },
};
const ORDER = ["active", "rumored", "completed", "failed", "abandoned"];
const GROUP_TITLE = {
  active: "Active",
  rumored: "Rumours",
  completed: "Completed",
  failed: "Failed",
  abandoned: "Abandoned",
};

function sessionWord(id, sessions) {
  const s = id && sessions.find((x) => x.id === id);
  if (!s) return null;
  return s.number != null ? `Session ${s.number}` : s.title || "a session";
}

function QuestRow({ campaignId, quest, sessions }) {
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
      {create.failed && <InlineError onRetry={create.retry}>It did not save. {create.error?.message}</InlineError>}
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

  const load = useAsync(() => fetchQuestPages(campaignId));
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

  const newQuest = gm && (
    <Button size="sm" onClick={() => setAdding(true)}>
      + A new quest
    </Button>
  );

  return (
    <Doc className="qb qb-wiki" label={WIKI} title={QUESTS} meta={all.length > 0 ? newQuest : undefined}>
      {load.status === "idle" || load.busy ? (
        <Busy>Loading the quest log…</Busy>
      ) : load.failed ? (
        <Banner kind="warn" title="The quest log did not load" actions={<Button onClick={load.retry}>Try again</Button>}>
          The quests are all still there.
        </Banner>
      ) : all.length === 0 ? (
        <p className="muted">No quests yet. {newQuest}</p>
      ) : (
        <div className="qlog">
          {rumours.length > 0 && (
            <Section title={`Rumours waiting for the GM · ${rumours.length}`} first className="qlog__rumours">
              <ul className="qlist">
                {rumours.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} sessions={sessions} />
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
