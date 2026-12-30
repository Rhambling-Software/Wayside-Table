/**
 * The plan (D38, IS-328 to IS-330): the one tool that reads the whole sheet,
 * given a section of the sheet rather than a place in a palette.
 *
 * Its states, in the order a GM meets them:
 *
 * - **Nothing drafted yet**, with Draft the plan.
 * - **Drafting** from the sheet above, with the time it has taken; after a
 *   minute, **still drafting** — the worker writes the plan into the sheet
 *   itself, so closing the tab loses nothing, and it "will appear here".
 * - **It failed**, saying the sheet above is untouched, with Try again. An
 *   earlier plan stays underneath.
 * - **Drafted**, with when, Redraft and Edit; each scene, secret and NPC can go
 *   to the shelf on its own.
 * - **Stale**: what it was drafted from changed since. It says so and offers
 *   Redraft, and never redrafts by itself — the GM may have edited it.
 *
 * Editing is the GM's typing, so it saves with the rest of the sheet (D40);
 * the parts are edited one a line.
 */

import { useState } from "react";
import { Banner, Busy, Button, Icon, Section, Textarea } from "../../ui/index.js";
import { useSeconds } from "../../shell/usePoll.js";
import { AddToShelf } from "./AddToShelf.jsx";
import { clock, dayClock } from "./prepText.js";
import { planToText } from "./sheetState.js";

/** A plan run still drafting after this long is "late" (the drawing's minute). */
export const LATE_AFTER = 60_000;

function Drafting({ since }) {
  const now = useSeconds() * 1000;
  const late = now - Date.parse(since) > LATE_AFTER;
  if (late) return <Busy>Still drafting after a minute. It will appear here.</Busy>;
  return (
    <Busy since={Date.parse(since)} usually="usually under a minute">
      Drafting from the sheet above
    </Busy>
  );
}

const OnTheShelfInline = () => (
  <span className="plan__on">
    <Icon name="good" /> On the shelf
  </span>
);

function Part({ title, children }) {
  return (
    <div className="plan__part">
      <h3>{title}</h3>
      {children}
    </div>
  );
}

function PlanBody({ plan, editing, campaignId, scenes, busy, routed, onShelve, onNewScene }) {
  const shelf = (part, index, on, what) => {
    if (editing) return null;
    if (on) return <OnTheShelfInline />;
    return (
      <AddToShelf
        link
        what={what}
        scenes={scenes}
        busy={busy === `plan:${part}:${index}`}
        onAdd={(sceneId) => onShelve(part, index, sceneId)}
        onNewScene={onNewScene}
      />
    );
  };
  return (
    <div className="plan">
      <Part title="Strong start">
        <p className="plan__strong">{plan.strong_start || "—"}</p>
      </Part>
      <Part title="Scenes">
        <ol className="plan__list">
          {plan.scenes.map((s, i) => (
            <li key={i}>
              {s.text}
              {shelf("scenes", i, s.on_shelf, s.text)}
            </li>
          ))}
        </ol>
      </Part>
      <Part title="Secrets & clues">
        <ul className="plan__list">
          {plan.secrets.map((s, i) => (
            <li key={i}>
              {s.text}
              {shelf("secrets", i, s.on_shelf, s.text)}
            </li>
          ))}
        </ul>
      </Part>
      <Part title="NPCs">
        <ul className="plan__list">
          {plan.npcs.map((n, i) => (
            <li key={i}>
              {n.lore_entry_id ? (
                <a {...routed(`/campaigns/${campaignId}/wiki/${n.lore_entry_id}`)}>{n.name}</a>
              ) : (
                <>
                  {n.name} <span className="plan__on">not in the wiki</span>
                </>
              )}
              {n.note ? ` — ${n.note}` : null}
              {shelf("npcs", i, n.on_shelf, n.name)}
            </li>
          ))}
        </ul>
      </Part>
      <Part title="Loose ends">
        <ul className="plan__list">
          {plan.loose_ends.map((t, i) => (
            <li key={i}>{t}</li>
          ))}
        </ul>
      </Part>
    </div>
  );
}

/** The plan as five fields, one part a line (D38: the GM may edit it). */
function PlanEditor({ text, onChange, onDone }) {
  const set = (key) => (e) => onChange({ ...text, [key]: e.target.value });
  const box = (key, label, hint, rows = 3) => (
    <Textarea
      label={label}
      hint={hint}
      rows={rows}
      className="plan__edit"
      value={text[key]}
      onChange={set(key)}
    />
  );
  return (
    <div className="plan plan--edit">
      {box("strong_start", "Strong start", null, 2)}
      {box("scenes", "Scenes", "1 per line.")}
      {box("secrets", "Secrets & clues", "1 per line.", 4)}
      {box("npcs", "NPCs", "1 per line: a name, then “ — ” and a note.")}
      {box("loose_ends", "Loose ends", "1 per line.")}
      <div className="row-wrap">
        <Button variant="primary" size="sm" onClick={onDone}>
          Finish editing
        </Button>
      </div>
    </div>
  );
}

export function PlanSection({
  sheet,
  plan,
  localText,
  campaignId,
  scenes,
  busy,
  routed,
  failure,
  onDraft,
  onEdit,
  onShelve,
  onNewScene,
  notice,
  ai = { on: true },
}) {
  const [editing, setEditing] = useState(false);
  const run = sheet.plan_run;
  const pending = run?.status === "pending";
  const failed = Boolean(failure) || run?.status === "failed";
  const drafted = Boolean(plan);
  const drafting = busy === "draft";

  const redraft = ai.on && (
    <Button size="sm" variant="ghost" busy={drafting} disabled={Boolean(ai.writing)} onClick={onDraft}>
      Redraft
    </Button>
  );

  const head =
    drafted && !pending ? (
      <span className="plan__meta">
        {sheet.plan_drafted_at && <span className="faint">Drafted {dayClock(sheet.plan_drafted_at)}</span>}
        {!sheet.plan_stale && !editing && redraft}
        {!editing && (
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
            <Icon name="edit" /> Edit
          </Button>
        )}
      </span>
    ) : null;

  // AI writes it, so without AI there is only one made before (#1857).
  if (!ai.on && !drafted) return null;

  return (
    <Section id="p-plan" title="The plan" head={head}>
      {notice}
      {pending && <Drafting since={run.created_at} />}

      {!pending && failed && ai.on && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t draft the plan"
          actions={
            <Button size="sm" busy={drafting} onClick={onDraft}>
              Try again
            </Button>
          }
        >
          {failure || "The model didn’t answer."} The sheet above is untouched.
        </Banner>
      )}

      {!pending && !failed && !drafted && (
        <div className="plan__empty">
          <span>Nothing drafted yet.</span>
          <Button variant="primary" busy={drafting} disabled={Boolean(ai.writing)} onClick={onDraft}>
            <Icon name="prep" /> Draft the plan
          </Button>
        </div>
      )}

      {!pending && drafted && sheet.plan_stale && (
        <div className="plan__stale" role="status">
          <Icon name="warning" />
          <span>
            The beats or what you want changed
            {sheet.inputs_changed_at ? ` at ${clock(sheet.inputs_changed_at)}` : ""}, after this was drafted.
          </span>
          {redraft}
        </div>
      )}

      {drafted &&
        (editing ? (
          <PlanEditor
            text={localText ?? planToText(plan)}
            onChange={onEdit}
            onDone={() => setEditing(false)}
          />
        ) : (
          <PlanBody
            plan={plan}
            editing={false}
            campaignId={campaignId}
            scenes={scenes}
            busy={busy}
            routed={routed}
            onShelve={onShelve}
            onNewScene={onNewScene}
          />
        ))}
    </Section>
  );
}
