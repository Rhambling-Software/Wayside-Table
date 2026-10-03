/**
 * Level up (lane 11 PR 16, #737; WIKI-19; IS-418, IS-437, IS-462; contract §3.8
 * routes #26–28, §3.9; lane9.html's "Levelling up").
 *
 * `/campaigns/:id/wiki/:entryId/sheet/level-up`, from the sheet's header ("Level
 * 7 is waiting", or a GM's Level up). The level's steps are the server's, in the
 * definition's order with the class's own over it (route #27): Hit points, the
 * class's features, each choice — a feat from the loaded content, a skill
 * increase, attribute boosts, an improvement or a feat — and What changes last.
 * A step with nothing to choose is done as it stands; an option the rules don't
 * allow yet is shown, disabled, with why.
 *
 * Nothing is saved while the steps are walked: every choice asks the server for
 * the level as it would be (route #27), and What changes is its answer. The one
 * exception is a hit-point roll (D85): the server rolls, keeps every die, and
 * the roll stands. Reach level n (route #28) keeps the sheet as it was as a
 * version first, applies the level, and adds the milestone (D210).
 */

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Check,
  Chip,
  Choices,
  Dice,
  Doc,
  InlineError,
  KV,
  Picker,
  Segmented,
  StepStrip,
  WhatChanges,
  useAsync,
} from "../../ui/index.js";
import {
  applyLevelUp,
  fetchLevelOptions,
  fetchSheet,
  previewLevelUp,
  rollForSheet,
} from "../../api/sheets.js";
import { LEVEL_UP, OPEN_THE_SHEET, WHAT_CHANGES, WIKI, reachLevel } from "../../vocabulary.js";
import { cardLines } from "./AddFromContent.jsx";
import { stripSteps } from "./creation.js";
import { capitalise } from "./model.js";
import "./Sheet.css";

const shell = "qb qb-wiki charsheet sc lu";
const signed = (n) => (n >= 0 ? `+${n}` : `−${Math.abs(n)}`);
const CANT_LEVEL = "This character can't level up now.";

/* ── Hit points (IS-418) ──────────────────────────────────────────────────── */

const hitPoints = (n) => `${n} Hit Point${n === 1 ? "" : "s"}`;

function HpStep({ campaignId, sheetId, step, toLevel, hp, onHp }) {
  const roll = useAsync(async (method) => {
    const answer = await rollForSheet(campaignId, sheetId, {
      generator: step.generator,
      method: method.id,
      level: toLevel,
      step: "hp",
    });
    onHp({ method: method.id, roll_id: answer.roll.id });
    return answer;
  });
  if (step.mode === "none") return <p className="muted">This level brings no hit points of its own.</p>;
  // The figures are the server's, and What changes' own: the sheet's Hit Points
  // before the level and after all of it, this level's boosts included.
  const moved = step.before != null && step.after != null ? `Max HP ${step.before} → ${step.after}` : null;
  if (step.mode === "formula") {
    const sum = [moved, step.why].filter(Boolean).join(": ");
    return (
      <p className="muted">
        {typeof step.gain === "number" ? `Level ${toLevel} brings ${hitPoints(step.gain)}.` : `Level ${toLevel} brings its Hit Points.`}
        {sum ? ` ${sum}.` : ""} Nothing to choose.
      </p>
    );
  }
  const methods = step.methods ?? [];
  const rolling = methods.find((m) => m.kind === "roll");
  const fixed = methods.find((m) => m.kind === "fixed");
  const die = rolling?.die ? `d${rolling.die}` : "die";
  const rolled = step.rolled ?? null;
  const dice = rolled?.results?.[0]?.dice ?? [];
  const total = rolled?.results?.[0]?.total;
  return (
    <div className="lu__hp">
      <p className="muted">
        Hit points for the new level: {rolling ? `roll the ${die}` : null}
        {rolling && fixed ? ", or " : null}
        {fixed ? `take the fixed ${fixed.value ?? "value"}` : null}. Constitution adds on top either way.
      </p>
      {rolled ? (
        // One die is its own total: the picture is the die, and the words say
        // it once ("7 rolled"). Several dice are each read out, then the total.
        <p className="lu__rolled">
          <Dice dice={dice} aria-hidden={dice.length === 1 ? "true" : undefined} />
          <span>
            <b>{total}</b> rolled
          </span>
        </p>
      ) : (
        <div className="row-wrap">
          {rolling && (
            <Button variant={hp?.method === fixed?.id ? "default" : "primary"} busy={roll.busy} onClick={() => roll.run(rolling)}>
              Roll the {die}
            </Button>
          )}
          {fixed && (
            <Button
              variant="ghost"
              aria-pressed={hp?.method === fixed.id}
              onClick={() => onHp({ method: fixed.id })}
            >
              Take {fixed.value ?? "the fixed value"}
            </Button>
          )}
        </div>
      )}
      {roll.failed && <InlineError>{roll.error?.message ?? "The die was not rolled."}</InlineError>}
      {step.done && (
        <p className="form__hint" role="status">
          {step.method === rolling?.id ? "Rolled" : "Taken"}: {signed(typeof step.gain === "number" ? step.gain : step.value)} HP.
          {moved ? ` ${moved}.` : ""}
          {rolled ? " The die is kept with the sheet, and the roll stands." : ""}
        </p>
      )}
    </div>
  );
}

/* ── The class's own ──────────────────────────────────────────────────────── */

function GrantsStep({ step, toLevel }) {
  const names = (step.grants ?? []).map((g) => g.name);
  return (
    <p className="muted">
      Level {toLevel} brings {step.source ? `the ${step.source}’s own` : "the class’s own"}, with nothing to choose:{" "}
      {names.map((n, i) => (
        <span key={n}>
          <b>{n}</b>
          {i < names.length - 2 ? ", " : i === names.length - 2 ? " and " : "."}
        </span>
      ))}
    </p>
  );
}

/* ── A feat from the loaded content ───────────────────────────────────────── */

function FeatPicker({ campaignId, sheetId, step, toLevel, value, onChoose }) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(value?.entry_id ?? null);
  const [typed, setTyped] = useState("");
  const search = useAsync((q) => fetchLevelOptions(campaignId, sheetId, { step: step.id, level: toLevel, q }));
  const { run } = search;
  useEffect(() => {
    const t = setTimeout(() => run(query.trim()), query ? 250 : 0);
    return () => clearTimeout(t);
  }, [run, query]);
  // The last answer stays in the list while the next is asked for (#1030).
  // `useAsync` holds no result while it is busy, and reading it straight
  // emptied the list on every search: "Nothing matches" was announced for the
  // length of the request, and a row somebody had just reached was taken out
  // from under them and put back, losing its focus and the key pressed on it.
  const [found, setFound] = useState([]);
  if (search.result && search.result !== found) setFound(search.result);
  const results = found.map((r) => ({
    id: r.entry_id,
    name: r.name,
    kind: capitalise(String(r.fields?.category ?? r.kind).replace(/_/g, " ")),
    note: r.eligible ? undefined : r.other_class ? "another class" : "not yet",
  }));
  const chosen = found.find((r) => r.entry_id === selected) ?? null;
  const typedId = useId();
  const current = step.chosen?.name ?? null;
  return (
    <div className="lu__feat">
      {current && (
        <p className="lu__chosen">
          Chosen: <b>{current}</b>
        </p>
      )}
      <Picker
        label="Search the loaded content"
        query={query}
        onQuery={setQuery}
        results={results}
        selected={selected}
        onSelect={setSelected}
        renderCard={(r) => {
          const full = found.find((x) => x.entry_id === r.id);
          return (
            <>
              <h4>
                {r.name} <Chip>{r.kind}</Chip>
              </h4>
              {full?.summary ? <p className="cs__cardsum">{full.summary}</p> : null}
              <KV rows={full ? cardLines(full) : []} />
              {full && !full.eligible && <p className="rem">{full.why}</p>}
            </>
          );
        }}
        footer={
          chosen ? (
            <Button
              variant="primary"
              why={chosen.eligible ? undefined : chosen.why}
              aria-pressed={value?.entry_id === chosen.entry_id}
              onClick={() => onChoose({ entry_id: chosen.entry_id })}
            >
              {value?.entry_id === chosen.entry_id ? `${chosen.name} is chosen` : `Choose ${chosen.name}`}
            </Button>
          ) : null
        }
      />
      {search.failed && <InlineError onRetry={search.retry}>{search.error?.message ?? "The search did not answer."}</InlineError>}
      <form
        className="sc__typed"
        onSubmit={(e) => {
          e.preventDefault();
          if (typed.trim()) onChoose({ name: typed.trim() });
        }}
      >
        <label htmlFor={typedId} className="rem">
          Not in the loaded content? Its name:
        </label>
        <input
          id={typedId}
          className="field field--sm"
          type="text"
          maxLength={200}
          value={typed}
          autoComplete="off"
          onChange={(e) => setTyped(e.target.value)}
        />
        <Button type="submit" size="sm" disabled={!typed.trim()}>
          Use this name
        </Button>
      </form>
    </div>
  );
}

/* ── A skill increase ─────────────────────────────────────────────────────── */

function SkillStep({ step, value, onChoose }) {
  const lower = (s) => String(s ?? "").toLowerCase();
  return (
    <>
      <p className="muted">
        One skill goes up a rank{step.max_rank ? `, as far as ${lower(step.max_rank)} at this level` : ""}.
      </p>
      <Choices
        legend="Which skill"
        name={`lu-${step.id}`}
        value={value ?? null}
        onChange={onChoose}
        options={(step.options ?? []).map((o) => ({
          value: o.key,
          title: o.label,
          description: o.to ? `${lower(o.from)} to ${lower(o.to)}${o.why ? ` · ${o.why}` : ""}` : o.why,
          disabled: !o.eligible,
        }))}
      />
    </>
  );
}

/* ── Attribute boosts (PF2e) ──────────────────────────────────────────────── */

function BoostStep({ step, value, onChoose }) {
  const picked = Array.isArray(value) ? value : [];
  const full = picked.length >= step.count;
  const toggle = (key, on) => onChoose(on ? [...picked, key] : picked.filter((k) => k !== key));
  return (
    <fieldset className="choices lu__boosts">
      <legend className="form__lab">
        {step.count} boosts, each to a different attribute. {picked.length} of {step.count} chosen.
      </legend>
      <div className="choices">
        {(step.options ?? []).map((o) => {
          const on = picked.includes(o.key);
          const hint = o.partial ? `${signed(o.from)}, a partial boost: two make one` : `${signed(o.from)} to ${signed(o.to)}`;
          return (
            <Check
              key={o.key}
              label={o.label}
              hint={!on && full ? `${hint} · ${step.count} chosen already` : hint}
              checked={on}
              disabled={!on && full}
              className={!on && full ? "choice--off" : undefined}
              onChange={(value) => toggle(o.key, value)}
            />
          );
        })}
      </div>
    </fieldset>
  );
}

/* ── An improvement, or a feat (5e) ───────────────────────────────────────── */

function AsiStep({ campaignId, sheetId, step, toLevel, value, onChoose }) {
  const mode = value?.mode ?? "asi";
  const plus = value?.plus ?? {};
  const total = Object.values(plus).reduce((a, b) => a + b, 0);
  const set = (key, n) => {
    const next = { ...plus, [key]: n };
    if (!n) delete next[key];
    onChoose({ mode: "asi", plus: next });
  };
  return (
    <>
      <Segmented
        label="An improvement, or a feat"
        value={mode}
        onChange={(m) => onChoose(m === "asi" ? { mode: "asi", plus: {} } : { mode: "feat" })}
        options={[
          { value: "asi", label: "+2 to one, or +1 to two" },
          { value: "feat", label: "A feat from the loaded content" },
        ]}
      />
      {mode === "asi" ? (
        <>
          <ul className="lu__abil">
            {(step.options ?? []).map((o) => {
              const n = plus[o.key] ?? 0;
              const score = o.score ?? 0;
              const upWhy =
                total >= 2 ? "Both points are placed." : n >= 2 ? "+2 is the most one score takes." : score + n >= o.max ? `No score may pass ${o.max}.` : undefined;
              return (
                <li key={o.key} className={n ? "is-on" : undefined}>
                  <span className="lu__abil-l">{o.label}</span>
                  <b>{score + n}</b>
                  <span className="rem">{n ? `${score} → ${score + n}` : " "}</span>
                  <span className="row-wrap">
                    <Button size="sm" variant="ghost" aria-label={`Lower ${o.label}`} disabled={!n} onClick={() => set(o.key, n - 1)}>
                      −
                    </Button>
                    <Button size="sm" variant="ghost" aria-label={`Raise ${o.label}`} why={upWhy} onClick={() => set(o.key, n + 1)}>
                      +
                    </Button>
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      ) : (
        <FeatPicker
          campaignId={campaignId}
          sheetId={sheetId}
          step={step}
          toLevel={toLevel}
          value={value}
          onChoose={(v) => onChoose({ mode: "feat", ...v })}
        />
      )}
    </>
  );
}

/* ── What changes ─────────────────────────────────────────────────────────── */

function Review({ preview, heading }) {
  const rows = (preview.changes ?? []).map((c) => ({ label: c.label, before: c.before, after: c.after, why: c.why }));
  return (
    <>
      {rows.length ? (
        <WhatChanges
          rows={rows}
          beforeLabel={`Level ${preview.from_level}`}
          afterLabel={`Level ${preview.to_level}`}
          caption={`${WHAT_CHANGES} for ${heading}`}
        />
      ) : (
        <p className="muted">No number on the sheet moves with this level.</p>
      )}
      <p className="form__hint">
        The sheet at level {preview.from_level} is kept as a version first. Reaching level {preview.to_level} adds a
        milestone to the campaign’s history.
      </p>
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function useHeadingFocus(key) {
  const ref = useRef(null);
  const before = useRef(key);
  useEffect(() => {
    const was = before.current;
    before.current = key;
    if (was !== null && was !== key) ref.current?.focus();
  }, [key]);
  return ref;
}

export default function LevelUp() {
  const { id: campaignId, entryId } = useParams();
  const sheetUrl = `/campaigns/${campaignId}/wiki/${entryId}/sheet`;
  const load = useAsync(() => fetchSheet(campaignId, entryId));
  const { run: runLoad } = load;
  useEffect(() => {
    runLoad();
  }, [runLoad, campaignId, entryId]);
  const sheet = load.status === "done" ? load.result : null;

  const [choices, setChoices] = useState({});
  const [hp, setHp] = useState(null);
  const [preview, setPreview] = useState(null);
  const [current, setCurrent] = useState(null);
  const [reached, setReached] = useState(0);
  const [done, setDone] = useState(null);

  // Every choice asks the server what the level would be; only the latest answer
  // counts (useAsync drops an overtaken one), and the last answer stays on
  // screen while the next is asked for.
  const sheetId = sheet?.id ?? null;
  const asking = useAsync((body) => previewLevelUp(campaignId, sheetId, body));
  const { run: runAsk, retry: retryAsk } = asking;
  const body = useMemo(() => ({ choices, ...(hp ? { hp } : {}) }), [choices, hp]);
  // A reader the sheet already says can't level it is told why from the sheet
  // (`advancement.level_why`), and the server is not asked to refuse.
  const barred = sheet?.access?.can_level === false;
  useEffect(() => {
    if (!sheetId || barred) return;
    runAsk(body).then((answer) => {
      if (answer) setPreview(answer);
    });
  }, [runAsk, sheetId, barred, body]);
  const ask = useCallback(
    () =>
      retryAsk().then((answer) => {
        if (answer) setPreview(answer);
      }),
    [retryAsk],
  );
  const previewError = asking.failed ? asking.error : null;

  const steps = useMemo(() => preview?.steps ?? [], [preview]);
  const here = current ?? steps[0]?.id ?? null;
  const index = Math.max(0, steps.findIndex((s) => s.id === here));
  if (index > reached) setReached(index);
  const step = steps[index] ?? null;
  const headingRef = useHeadingFocus(here);

  const apply = useAsync(async () => {
    const out = await applyLevelUp(campaignId, sheet.id, {
      expected_version: sheet.version,
      choices,
      ...(hp ? { hp } : {}),
    });
    setDone(out);
    return out;
  });

  const heading = sheet?.data?.name ?? "The character";
  const label = `${WIKI} · ${heading} · ${LEVEL_UP}`;

  if (done) {
    return (
      <Doc className={shell} label={label}>
        <div className="sc__done">
          <DoneHeading>{done.milestone?.title ?? `${heading} reached level ${done.data?.level}`}</DoneHeading>
          <p className="muted">
            The sheet at level {preview?.from_level} is kept as a version.
            {done.milestone?.session_title ? ` The milestone is on ${done.milestone.session_title}.` : ""}
          </p>
          <div className="row-wrap">
            <Link className="btn btn--primary" to={sheetUrl}>
              {OPEN_THE_SHEET}
            </Link>
          </div>
        </div>
      </Doc>
    );
  }

  if (barred) {
    return (
      <Doc className={shell} label={label} title={LEVEL_UP}>
        <p className="muted">{sheet.advancement?.level_why ?? CANT_LEVEL}</p>
        <Link className="btn btn--ghost btn--sm" to={sheetUrl}>
          Back to the sheet
        </Link>
      </Doc>
    );
  }

  if (load.status === "idle" || load.busy || (sheet && !preview && !previewError)) {
    return (
      <Doc className={shell} label={label} title={LEVEL_UP}>
        <Busy>Working out the level…</Busy>
      </Doc>
    );
  }

  if (load.failed || (!preview && previewError)) {
    const error = load.error ?? previewError;
    const refused = error?.status === 403 || error?.status === 409;
    return (
      <Doc className={shell} label={label} title={LEVEL_UP}>
        {refused ? (
          <p className="muted">{error?.message ?? CANT_LEVEL}</p>
        ) : (
          <Banner kind="warn" title="The level would not load" actions={<Button onClick={() => (load.failed ? load.retry() : ask())}>Try again</Button>}>
            The sheet is as it was. Try again in a moment.
          </Banner>
        )}
        <Link className="btn btn--ghost btn--sm" to={sheetUrl}>
          Back to the sheet
        </Link>
      </Doc>
    );
  }

  const choose = (id) => (value) => setChoices((c) => ({ ...c, [id]: value }));
  const next = steps[index + 1] ?? null;
  const why = step?.done === false ? step.blocking : null;
  const unfinished = steps.filter((s) => s.done === false).map((s) => s.label);
  const problem = (preview.problems ?? [])[0]?.message ?? null;

  return (
    <Doc className={shell} label={label}>
      <span className="label">
        {heading} · Level {preview.to_level}
      </span>
      <div className="cs__titlerow">
        <h1 id="lu-step-h" ref={headingRef} tabIndex={-1}>
          {step?.label ?? LEVEL_UP}
        </h1>
      </div>
      <StepStrip
        label="Steps"
        steps={stripSteps(steps, here, (s) => s.done !== false, reached)}
        onStep={(id) => setCurrent(id)}
      />
      {previewError && (
        <InlineError onRetry={ask}>{previewError.message ?? "The level was not worked out. Try again."}</InlineError>
      )}
      {step && (
        <section className="sc__step" aria-labelledby="lu-step-h">
          <div className="sc__body">
            {step.kind === "hp" && (
              <HpStep campaignId={campaignId} sheetId={sheet.id} step={step} toLevel={preview.to_level} hp={hp} onHp={setHp} />
            )}
            {step.kind === "grants" && <GrantsStep step={step} toLevel={preview.to_level} />}
            {step.kind === "feat" && (
              <FeatPicker
                key={step.id}
                campaignId={campaignId}
                sheetId={sheet.id}
                step={step}
                toLevel={preview.to_level}
                value={choices[step.id]}
                onChoose={choose(step.id)}
              />
            )}
            {step.kind === "skill_increase" && <SkillStep step={step} value={choices[step.id]} onChoose={choose(step.id)} />}
            {step.kind === "boost" && <BoostStep step={step} value={choices[step.id]} onChoose={choose(step.id)} />}
            {step.kind === "asi_or_feat" && (
              <AsiStep
                key={step.id}
                campaignId={campaignId}
                sheetId={sheet.id}
                step={step}
                toLevel={preview.to_level}
                value={choices[step.id]}
                onChoose={choose(step.id)}
              />
            )}
            {step.kind === "review" && <Review preview={preview} heading={heading} />}
            {!["hp", "grants", "feat", "skill_increase", "boost", "asi_or_feat", "review"].includes(step.kind) && (
              <p className="muted">{step.hint ?? "Nothing to choose here."}</p>
            )}
            {step.kind !== "review" && step.done === false && step.blocking && step.chosen != null && (
              <p className="rem">{step.blocking}</p>
            )}
          </div>
        </section>
      )}
      <div className="row-wrap sc__nav">
        {index > 0 ? (
          <Button onClick={() => setCurrent(steps[index - 1].id)}>Back</Button>
        ) : (
          <Link className="btn" to={sheetUrl}>
            Back to the sheet
          </Link>
        )}
        {next && (
          <Button variant="primary" why={why ?? undefined} onClick={() => setCurrent(next.id)}>
            Next: {next.label.toLowerCase()}
          </Button>
        )}
        {!next && (
          <Button
            variant="primary"
            busy={apply.busy}
            why={preview.valid ? undefined : unfinished.length ? `Still to do: ${unfinished.join(", ")}.` : (problem ?? "Not ready yet.")}
            {...(apply.failed ? { "aria-describedby": "lu-apply-err" } : {})}
            onClick={() => apply.run()}
          >
            {reachLevel(preview.to_level)}
          </Button>
        )}
      </div>
      {problem && step?.kind === "hp" && <InlineError>{problem}</InlineError>}
      {apply.failed && (
        <InlineError id="lu-apply-err" onRetry={apply.error?.status === 409 ? undefined : apply.retry}>
          {apply.error?.status === 409
            ? "This sheet changed somewhere else since you opened it. Nothing was changed: open the sheet again, then level up."
            : (apply.error?.message ?? "The level was not reached.")}
        </InlineError>
      )}
    </Doc>
  );
}

function DoneHeading({ children }) {
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1}>
      {children}
    </h1>
  );
}
