/**
 * Quests — the wiki's own quest log (WIKI-13, lane 8 PR P5, #734,
 * lane6d:619-635). Redraws `QuestLog.jsx` over the new server
 * (`GET/POST /lore/quests`, lane 8 PR 4, `app/services/quest_service.py`):
 * a quest is a wiki page now, not a `plot_threads` row, and its audience
 * (D166/D167) does what `player_visible` used to.
 *
 * **Open quests lead, rumours first (`quest_service.list_quests_for_viewer`'s
 * own order).** This page keeps that order rather than re-sorting: "Rumours
 * waiting for the GM" is the GM-only rumoured ones, drawn apart because
 * they are the one status a GM acts on differently (IS-155 — confirming one
 * as a real quest, or marking it not canon — is drawn but has no endpoint
 * yet, so this page lists them without that control and says so below).
 *
 * **Departure from the drawing:** a quest's own page (status, chapter, given
 * by, reward, objectives, on the map, timeline — `questEdit()` in the
 * prototype) has no backend support beyond `status` and `player_summary`,
 * both only on this list endpoint (`QuestPageResponse`), not on the article
 * read (`LoreArticleResponse`). A quest opens as an ordinary wiki article
 * (P2) until that lands; full quest editing stays on Prep's Quest Tracker
 * for now.
 */

import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Doc,
  Field,
  Form,
  FormActions,
  InlineError,
  List,
  Modal,
  Section,
  Select,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { createQuestPage, fetchQuestPages } from "../../api/planning.js";
import { QUESTS } from "../../vocabulary.js";

const STATUS_LABEL = {
  rumored: "Rumoured",
  active: "Active",
  completed: "Completed",
  failed: "Failed",
  abandoned: "Abandoned",
};

const OPEN = new Set(["rumored", "active"]);

function QuestRow({ campaignId, quest }) {
  return (
    <li>
      <div className="list__main">
        <div className="list__title">
          <Link to={`/campaigns/${campaignId}/wiki/${quest.id}`}>{quest.title}</Link>
        </div>
        {quest.player_summary && <div className="list__sub">{quest.player_summary}</div>}
      </div>
      <span className="list__end">
        <span className={`chip${quest.status === "failed" ? " chip--warn" : ""}`}>
          {STATUS_LABEL[quest.status] ?? quest.status}
        </span>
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
        create.run();
      }}
    >
      <Field label="Title" required value={title} onChange={(e) => setTitle(e.target.value)} />
      <Select
        label="Who sees it"
        value={audience}
        onChange={(e) => setAudience(e.target.value)}
        options={[
          { value: "gm", label: "You alone, for now" },
          { value: "table", label: "The whole table" },
        ]}
      />
      {create.failed && <InlineError onRetry={create.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={create.busy} why={!title.trim() ? "Give it a title." : undefined}>
          Add it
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

  const load = useAsync(() => fetchQuestPages(campaignId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);

  const all = load.result ?? [];
  const rumours = gm ? all.filter((q) => q.status === "rumored") : [];
  const open = all.filter((q) => OPEN.has(q.status) && !(gm && q.status === "rumored"));
  const closed = all.filter((q) => !OPEN.has(q.status));

  return (
    <Doc
      className="qb qb-wiki"
      label="The wiki"
      title={QUESTS}
      lead="One arc to a chapter, main quests first."
      meta={
        gm && (
          <Button size="sm" onClick={() => setAdding(true)}>
            + A new quest
          </Button>
        )
      }
    >
      {load.status === "idle" || load.busy ? (
        <Busy>Loading…</Busy>
      ) : load.failed ? (
        <Banner kind="warn" title="The quest log could not be loaded" actions={<Button onClick={load.retry}>Try again</Button>}>
          The quests are all still there.
        </Banner>
      ) : all.length === 0 ? (
        <p className="muted">
          No quests yet.{" "}
          {gm && (
            <Button size="sm" onClick={() => setAdding(true)}>
              + A new quest
            </Button>
          )}
        </p>
      ) : (
        <>
          {rumours.length > 0 && (
            <Section title="Rumours waiting for the GM" first>
              <List>
                {rumours.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} />
                ))}
              </List>
            </Section>
          )}
          {open.length > 0 && (
            <Section title="Open" first={rumours.length === 0}>
              <List>
                {open.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} />
                ))}
              </List>
            </Section>
          )}
          {closed.length > 0 && (
            <Section title="Concluded">
              <List>
                {closed.map((q) => (
                  <QuestRow key={q.id} campaignId={campaignId} quest={q} />
                ))}
              </List>
            </Section>
          )}
        </>
      )}
      <Modal open={adding} onClose={() => setAdding(false)} title="A new quest">
        <NewQuestForm
          campaignId={campaignId}
          onDone={(quest) => {
            setAdding(false);
            run();
            if (quest?.id) navigate(`/campaigns/${campaignId}/wiki/${quest.id}/edit`);
          }}
          onCancel={() => setAdding(false)}
        />
      </Modal>
    </Doc>
  );
}
