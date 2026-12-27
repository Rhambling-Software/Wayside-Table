/**
 * HistoryCompare — what changed between any two versions (#1825, lane 6m,
 * D419). One column on every screen. Each change carries a word and a mark,
 * never colour alone; the paragraphs that didn't change fold away in place.
 *
 * The server works the comparison out from this reader's own copies of the two
 * versions, so what they can't see is neither here nor hinted at.
 */

import { useEffect, useId, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Busy, Button, Chip, Doc, Select, audienceText, useAsync } from "../../ui/index.js";
import { comparePageVersions } from "../../api/campaigns.js";
import { fetchCalendar } from "../../api/worldCalendar.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { plainWikiText } from "../../wiki/plainWikiText.js";
import { worldText } from "../../wiki/TimelineWorld.jsx";
import { asideLabel } from "../../wiki/wikiText.js";
import { plural } from "../../utils/when.js";
import { BackToHistory, HistoryFailed, RestoreFailed, useRestore } from "./historyShared.jsx";
import { versionHref, versionName, versionWhen } from "./historyWords.js";

const MARKS = { added: "+ Added", removed: "− Removed", changed: "± Changed" };

const Gone = ({ children }) => (
  <del className="hist-w">
    <span className="sr-only">removed: </span>
    {children}
  </del>
);
const Come = ({ children }) => (
  <ins className="hist-w">
    <span className="sr-only">added: </span>
    {children}
  </ins>
);

/** One value for another. */
function Swap({ was, now }) {
  if ((was || "") === (now || "")) return now || "";
  return (
    <>
      {was && <Gone>{was}</Gone>}
      {was && now && " "}
      {now && <Come>{now}</Come>}
    </>
  );
}

function Change({ op, block, children }) {
  const gm = block?.kind === "gm" || block?.kind === "unknown";
  return (
    <div className={`hist-ch hist-ch--${op}${gm ? " hist-ch--gm" : ""}`}>
      <span className="hist-ch__k">{MARKS[op]}</span>{" "}
      <div className="hist-ch__t">
        {block && <Chip kind={gm ? "gm" : undefined}>{blockLabel(block)}</Chip>} {children}
      </div>
    </div>
  );
}

const blockLabel = (block) => (!block ? "Everyone who can read the page" : block.kind === "gm" || block.kind === "unknown" ? "GMs only" : asideLabel(block));
const sameBlock = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

function Unchanged({ paragraphs }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <button type="button" className="hist-fold" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>
        <span aria-hidden="true">{open ? "▾" : "▸"}</span> {plural(paragraphs.length, "unchanged paragraph")}
      </button>
      {open && (
        <div id={id} className="hist-same">
          {paragraphs.map((p, i) => (
            <p key={i}>
              {p.block && <Chip kind={p.block.kind === "gm" ? "gm" : undefined}>{blockLabel(p.block)}</Chip>} {p.text}
            </p>
          ))}
        </div>
      )}
    </>
  );
}

function TextChange({ step }) {
  if (step.op === "same") return <Unchanged paragraphs={step.paragraphs} />;
  if (step.op !== "changed") {
    return (
      <Change op={step.op} block={step.block}>
        {step.text}
      </Change>
    );
  }
  return (
    <Change op="changed" block={step.block}>
      {step.words.map((w, i) => (
        <span key={i}>
          {i > 0 && " "}
          {w.op === "same" ? w.text : w.op === "added" ? <Come>{w.text}</Come> : <Gone>{w.text}</Gone>}
        </span>
      ))}
      {!sameBlock(step.block, step.was_block) && <WhoSees was={blockLabel(step.was_block)} now={blockLabel(step.block)} />}
    </Change>
  );
}

function WhoSees({ was, now }) {
  return (
    <p className="hist-ch__more">
      Who can see it: <Swap was={was} now={now} />
    </p>
  );
}

/** A fact or a timeline event that was added, removed or changed. `says` is its words. */
function RowChange({ change, name, says }) {
  const { op, was, now } = change;
  const row = now ?? was;
  const audience = row.audience?.kind === "gm" ? { kind: "gm" } : null;
  if (op !== "changed") {
    return (
      <Change op={op} block={audience}>
        <b>
          {name(row)}
          {says(row) && ":"}
        </b>{" "}
        {says(row)}
      </Change>
    );
  }
  const seen = [was, now].map((r) => audienceText(r.audience));
  return (
    <Change op="changed" block={audience}>
      <b>
        <Swap was={name(was)} now={name(now)} />
        {(says(was) || says(now)) && ":"}
      </b>{" "}
      <Swap was={says(was)} now={says(now)} />
      {seen[0] !== seen[1] && <WhoSees was={seen[0]} now={seen[1]} />}
      {change.only_details && seen[0] === seen[1] && <p className="hist-ch__more">What it links to changed.</p>}
    </Change>
  );
}

function Part({ title, children }) {
  return (
    <section className="hist-part">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

/** The calendar's words for an event's date, once a dated event is among the changes. */
function useWorldWhen(campaignId, timeline) {
  const dated = timeline.some((c) => c.was?.world_date || c.now?.world_date);
  const { run, result } = useAsync(() => fetchCalendar(campaignId), { keep: true });
  useEffect(() => {
    if (dated) run();
  }, [dated, run, campaignId]);
  return (event) => worldText(result?.definition ?? null, event)?.text;
}

function Changes({ campaignId, c }) {
  const when = useWorldWhen(campaignId, c.timeline);
  const typeName = (t) => ENTRY_TYPE_LABELS[t] ?? t;
  return (
    <>
      {c.name && (
        <Part title="Name">
          <Change op="changed">
            <Swap {...c.name} />
          </Change>
        </Part>
      )}
      {c.kind && (
        <Part title="Kind of page">
          <Change op="changed">
            <Swap was={typeName(c.kind.was)} now={typeName(c.kind.now)} />
          </Change>
        </Part>
      )}
      {c.pronouns && (
        <Part title="Pronouns">
          <Change op={!c.pronouns.was ? "added" : !c.pronouns.now ? "removed" : "changed"}>
            <Swap {...c.pronouns} />
          </Change>
        </Part>
      )}
      {c.text.length > 0 && (
        <Part title="Text">
          {c.text.map((step, i) => (
            <TextChange key={i} step={step} />
          ))}
        </Part>
      )}
      {c.spacing && (
        <Part title="Text">
          <p>The words are the same. Only the spacing changed.</p>
        </Part>
      )}
      {(c.facts.length > 0 || c.facts_reordered) && (
        <Part title="Facts">
          {c.facts.map((f, i) => (
            <RowChange key={i} change={f} name={(r) => r.label} says={(r) => plainWikiText(r.value)} />
          ))}
          {c.facts_reordered && <p>The same facts, in another order.</p>}
        </Part>
      )}
      {(c.timeline.length > 0 || c.timeline_reordered) && (
        <Part title="Timeline">
          {c.timeline.map((e, i) => (
            <RowChange key={i} change={e} name={(r) => r.title} says={(r) => [when(r), plainWikiText(r.details)].filter(Boolean).join(" · ")} />
          ))}
          {c.timeline_reordered && <p>The same events, in another order.</p>}
        </Part>
      )}
      {c.stats && (
        <Part title="Stat block">
          <p>The stat block changed.</p>
        </Part>
      )}
    </>
  );
}

export default function HistoryCompare() {
  const { id: campaignId, entryId } = useParams();
  const [params, setParams] = useSearchParams();
  const from = params.get("from") ?? "now";
  const to = params.get("to") ?? "now";
  // Kept while the next two are read, so the list that was changed keeps the keyboard.
  const load = useAsync(() => comparePageVersions(campaignId, entryId, from, to), { keep: true });
  const restore = useRestore({ campaignId, entryId });
  const { run } = load;
  const { reset } = restore;
  useEffect(() => {
    reset();
    run();
  }, [run, reset, campaignId, entryId, from, to]);

  if (load.failed) {
    return <HistoryFailed error={load.error} campaignId={campaignId} entryId={entryId} what="the comparison" onRetry={load.retry} />;
  }
  const c = load.result;
  if (!c) {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Comparing…</Busy>
      </Doc>
    );
  }

  const again = () => {
    reset();
    run();
  };
  const options = c.versions.map((v) => ({ value: v.id, label: versionName(v) }));
  const pick = (which) => (e) => setParams({ from, to, [which]: e.target.value }, { replace: true });
  // The older of the two, unless that is the page now.
  const old = c.before.is_now ? c.after : c.before;

  return (
    <Doc className="qb qb-wiki" label={WIKI} title={`Changes to ${c.title}`} before={<BackToHistory campaignId={campaignId} entryId={entryId} />}>
      <div className="hist-pick">
        <Select label="From" value={c.before.id} options={options} onChange={pick("from")} />
        <Select label="To" value={c.after.id} options={options} onChange={pick("to")} />
      </div>
      <div aria-busy={load.busy || undefined}>
        {c.same ? (
          <p role="status">These two versions are the same.</p>
        ) : (
          <>
            <p className="hist-key">
              <span>
                <del className="hist-w">Struck through</del> was removed
              </span>
              <span>
                <ins className="hist-w">Underlined</ins> was added
              </span>
            </p>
            <div className="row-wrap">
              {c.can_restore && (
                <Button size="sm" busy={restore.busy} onClick={() => restore.run(old, c.version_id)}>
                  {old.saved_at ? `Restore ${versionWhen(old)}` : "Restore the earlier version"}
                </Button>
              )}
              <Link className="btn btn--ghost btn--sm" to={versionHref(campaignId, entryId, old.id)}>
                {c.can_restore ? "Read it" : "Read the earlier version"}
              </Link>
            </div>
            <RestoreFailed restore={restore} campaignId={campaignId} entryId={entryId} versionId={old.id} onCompare={again} />
            <Changes key={`${c.before.id} ${c.after.id}`} campaignId={campaignId} c={c} />
          </>
        )}
      </div>
    </Doc>
  );
}
