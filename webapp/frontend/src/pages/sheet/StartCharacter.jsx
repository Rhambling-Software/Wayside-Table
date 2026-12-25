/**
 * Start a character (lane 11 PR 15, #737; WIKI-19; IS-403, IS-416, IS-417;
 * contract §3.8 routes #22–25, §3.9; lane9.html's "Start a character").
 *
 * `/campaigns/:id/characters/new` starts one (route #22: for yourself, or a GM
 * for a player with `?for=`; for a character already on Members with
 * `?character=`) and goes on to `/campaigns/:id/sheets/:sheetId/start`, which
 * is also where Members' "Carry on with …" goes (owner answer Q7).
 *
 * The system's own steps, in its order (`definition.steps`), one at a time
 * under a StepStrip. Each step draws its fields from the definition: a
 * generator its method (boosts, the standard array, point buy, a roll, a fixed
 * value — `Generators.jsx`), content it names through the loaded content (an
 * ancestry, a class; typed by hand when none is loaded, Q8), the rest as the
 * sheet's own inputs. It saves itself as the sheet does (`useSheetEditor`,
 * D40); nothing is a version until it is finished.
 *
 * Next is there when the step is done, and says why when it is not (the
 * server's `blocking`, worked out here as it is chosen: `creation.js`).
 * Finish is route #24: the page is made then (D202), and the character is
 * linked to it or made; the Finished screen opens the sheet or the page.
 */

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  InlineError,
  KV,
  Modal,
  Picker,
  SaveState,
  StepStrip,
  useAsync,
} from "../../ui/index.js";
import {
  deleteStartedCharacter,
  fetchCreation,
  fetchSheetDefinition,
  fetchSheetPicker,
  patchSheet,
  finishCharacter,
  startCharacter,
} from "../../api/sheets.js";
import {
  CHOOSE_FROM_THE_LOADED_CONTENT,
  FINISH_THE_CHARACTER,
  MEMBERS,
  NEW_CHARACTER,
  OPEN_THE_SHEET,
  START_A_CHARACTER,
  THROW_IT_AWAY,
  WRITE_THE_PAGE,
} from "../../vocabulary.js";
import { rowPlace } from "../../utils/focusSoon.js";
import { AddFromContent, cardLines } from "./AddFromContent.jsx";
import { RowsEditor, SourceField, isEditable } from "./EditFields.jsx";
import { BoostGrid, FixedMethod, MethodChoice, PointBuy, RollMethod, StandardArray } from "./Generators.jsx";
import {
  chooseText,
  creationOf,
  fieldForKind,
  finishedLines,
  readReached,
  writeReached,
  forgetReached,
  generatorOfStep,
  methodId,
  methodOf,
  pageSections,
  stepWhy,
  stepsOf,
  stripSteps,
  valuesFromContent,
} from "./creation.js";
import { makeEd } from "./ed.js";
import { capitalise, makeModel, rowName } from "./model.js";
import { useSheetEditor } from "./useSheetEditor.js";
import { newId } from "../../utils/newId.js";
import "./Sheet.css";

const shell = "qb charsheet sc";

/* ── /characters/new: start one, then carry on with it ───────────────────── */

export function NewCharacter() {
  const { id: campaignId } = useParams();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const body = useMemo(() => {
    const out = {};
    if (search.get("for")) out.for_user_id = search.get("for");
    if (search.get("character")) out.character_id = search.get("character");
    if (search.get("page")) out.lore_entry_id = search.get("page");
    if (search.get("name")) out.name = search.get("name");
    return out;
  }, [search]);
  // One id for every try: a repeat after a lost answer carries on the character
  // the first one made, rather than starting another (#1753).
  const [requestId] = useState(newId);
  const start = useAsync(() => startCharacter(campaignId, { ...body, request_id: requestId }));
  const { run, retry } = start;
  const go = useCallback(
    (found) => {
      if (found?.sheet?.id) navigate(`/campaigns/${campaignId}/sheets/${found.sheet.id}/start`, { replace: true });
    },
    [campaignId, navigate],
  );
  // Once: a second POST (a remount in development) would start a second character.
  const asked = useRef(false);
  useEffect(() => {
    if (asked.current) return;
    asked.current = true;
    run().then(go);
  }, [run, go]);

  return (
    <Doc className={shell} label={`${MEMBERS} · ${NEW_CHARACTER}`} title={START_A_CHARACTER}>
      {start.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t start the character" actions={<Button onClick={() => retry().then(go)}>Try again</Button>}>
          {start.error?.message ?? "Try again in a moment."}
        </Banner>
      ) : (
        <Busy>Starting a character…</Busy>
      )}
      <Link className="btn btn--ghost btn--sm" to={`/campaigns/${campaignId}/members`}>
        Back to {MEMBERS}
      </Link>
    </Doc>
  );
}

/* ── Content a step names (an ancestry, a class, a background) ───────────── */

function ChooseContent({ campaignId, sheetId, field, label, filter = null, onChosen, onClose }) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(null);
  const search = useAsync((q) => fetchSheetPicker(campaignId, sheetId, { q, field, ...filter?.params, limit: 30 }));
  const { run } = search;
  useEffect(() => {
    const t = setTimeout(() => run(query.trim()), query ? 250 : 0);
    return () => clearTimeout(t);
  }, [run, query]);
  // The last answer stays in the list while the next is asked for, as Level
  // up's feat picker does (#1030): a list that empties for the length of each
  // request takes a row out from under whoever had just reached it.
  const [found, setFound] = useState([]);
  const answer = search.result?.results;
  if (answer && answer !== found) setFound(answer);
  const results = found.map((r) => ({ id: r.entry_id, name: r.name, kind: capitalise(r.kind), note: r.source?.pack_name ?? undefined }));
  const chosen = found.find((r) => r.entry_id === selected) ?? null;
  const none = filter?.none && search.result && !found.length && !query.trim();
  return (
    <Modal
      open
      onClose={onClose}
      title={`${label}: ${CHOOSE_FROM_THE_LOADED_CONTENT.toLowerCase()}`}
      className="cs__addmodal"
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            why={chosen ? undefined : "Choose one from the list first."}
            onClick={() => {
              onChosen(chosen);
              onClose();
            }}
          >
            {chosen ? `Choose ${chosen.name}` : "Choose it"}
          </Button>
        </>
      }
    >
      {none && <p className="faint">{filter.none}</p>}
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
              <KV rows={full ? cardLines(full) : []} />
              {full?.summary ? <p className="rem cs__cardsum">{full.summary}</p> : null}
            </>
          );
        }}
      />
      {search.failed && <InlineError onRetry={search.retry}>{search.error?.message ?? "The search didn’t answer."}</InlineError>}
    </Modal>
  );
}

/**
 * A step has one "Choose from the loaded content" for each thing it chooses
 * (Ancestry, Heritage and an ancestry feat on one screen), so each says which
 * it is for: the words on the button first, then what it chooses.
 */
const chooseFor = (what) => `${CHOOSE_FROM_THE_LOADED_CONTENT}: ${what}`;

/** A choice from the loaded content (an `enum` with `from`): the field typed, or chosen from the content. */
function ContentField({ model, path, ed, onChoose }) {
  const spec = model.spec(path);
  return (
    <div className="sc__content">
      <SourceField model={model} path={path} ed={ed} />
      <Button size="sm" variant="ghost" aria-label={chooseFor(spec.label ?? path)} onClick={() => onChoose(path, spec.label ?? path)}>
        {CHOOSE_FROM_THE_LOADED_CONTENT}
      </Button>
    </div>
  );
}

/** Take a row off, and leave the keyboard on the next one, else on *fallback* (#1754). */
function removeRow(e, ed, row, fallback) {
  const next = rowPlace(e.currentTarget, fallback);
  ed.removeEntry(row.id);
  next();
}

/**
 * Rows on the sheet from a kind of content (a 5e class, species, feats): the
 * names, Remove, a name typed by hand (D250: a choice from content also takes
 * free text, kept as a name), and Choose from the loaded content.
 */
function EntriesField({ model, path, ed, onAddNamed }) {
  const spec = model.spec(path);
  const rows = model.entriesOf(path);
  const [text, setText] = useState("");
  const add = useAsync(async () => {
    const name = text.trim();
    if (!name) return;
    await onAddNamed(path, name);
    setText("");
  });
  const inputId = useId();
  const errId = `${inputId}-e`;
  const label = spec.label ?? path;
  return (
    <div className="csf sc__entries">
      <div className="csf__head">
        <span className="csf__l" id={`${inputId}-l`}>
          {label}
        </span>
      </div>
      {rows.length > 0 ? (
        <ul className="sc__rows" aria-labelledby={`${inputId}-l`}>
          {rows.map((r) => (
            <li key={r.id}>
              <span>{rowName(r)}</span>
              <Button size="sm" variant="ghost" aria-label={`Remove ${rowName(r)}`} data-rowact="remove" onClick={(e) => removeRow(e, ed, r, inputId)}>
                Remove
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="faint sc__none">None yet.</p>
      )}
      <form
        className="sc__typed"
        onSubmit={(e) => {
          e.preventDefault();
          add.run();
        }}
      >
        <input
          id={inputId}
          className="field field--sm"
          type="text"
          maxLength={200}
          value={text}
          aria-label={`${label}, by name`}
          aria-describedby={add.failed ? errId : undefined}
          aria-invalid={add.failed ? true : undefined}
          autoComplete="off"
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" size="sm" busy={add.busy} disabled={!text.trim()}>
          Add
        </Button>
      </form>
      {add.failed && (
        <InlineError id={errId}>{add.error?.message ?? "Wayside Table couldn’t add it. Try again."}</InlineError>
      )}
      <Button size="sm" variant="ghost" className="sc__choosebtn" aria-label={chooseFor(label)} onClick={() => ed.addFrom(path)}>
        {CHOOSE_FROM_THE_LOADED_CONTENT}
      </Button>
    </div>
  );
}

/* ── One step ─────────────────────────────────────────────────────────────── */

function GeneratorStep({ campaignId, step, definition, model, creation, editor }) {
  const found = generatorOfStep(step, definition, model);
  if (!found) return null;
  const { generator, paths } = found;
  const chosen = creation.methods?.[generator] ?? null;
  const method = methodOf(definition, generator, chosen);
  const choose = (id) => {
    if (id === (method ? methodId(method) : null)) return;
    editor.choose("methods", generator, id);
    // A different method starts from nothing: what the last one assigned is cleared.
    for (const p of paths) if (model.sheet?.data?.[p] != null) editor.edit(p, null);
  };
  const props = {
    campaignId,
    definition,
    generator,
    paths,
    method,
    model,
    stepId: step.id,
    onScore: editor.edit,
    onRolled: editor.rolled,
  };
  return (
    <div className="sc__gen">
      <MethodChoice definition={definition} generator={generator} value={method ? methodId(method) : null} onChange={choose} />
      {method?.kind === "boosts" && (
        <BoostGrid
          {...props}
          grid={creation.boosts?.[generator] ?? {}}
          picked={creation.picked ?? {}}
          onGrid={(grid) => editor.choose("boosts", generator, grid)}
        />
      )}
      {method?.kind === "array" && <StandardArray {...props} />}
      {method?.kind === "point_buy" && <PointBuy {...props} />}
      {method?.kind === "roll" && <RollMethod {...props} />}
      {method?.kind === "fixed" && <FixedMethod {...props} />}
    </div>
  );
}

/** The rows on the sheet that a step's `choose` counts: its kind, and its category when it names one. */
function chosenRows(rows, from) {
  return rows.filter((r) => {
    if (r.kind !== from.kind) return false;
    const category = r.entry?.fields?.category ?? r.snapshot?.fields?.category ?? r.fields?.slot;
    return !from.category || !category || category === from.category;
  });
}

/** The entry chosen for *path* (an ancestry, a class) while it is still the name on the sheet: a name typed by hand has none (D250). */
function pickedFor(path, model, creation) {
  const picked = creation.picked?.[path];
  const value = model.value(path);
  const same = typeof value === "string" && value.trim().toLowerCase() === String(picked?.name ?? "").trim().toLowerCase();
  return picked?.entry_id && same ? picked : null;
}

/**
 * What the picker narrows to for a step's feat choice (D291): its category and
 * level, and the character's ancestry or class when it came from the content.
 * `none` is the line for an empty answer.
 */
function ownerFilter(from, model, creation) {
  const params = {};
  if (from.category) params.category = from.category;
  if (from.level_max !== undefined) params.level_max = from.level_max;
  const path = from.category === "class" ? "class" : from.category === "ancestry" ? "ancestry" : null;
  const owner = path ? pickedFor(path, model, creation) : null;
  if (owner) params[`${path}_id`] = owner.entry_id;
  const who = owner ? `${owner.name.toLowerCase()} ` : "";
  return { params, none: `No ${who}${from.category ? `${from.category} ` : ""}${from.kind}s in the loaded content.` };
}

/** A heritage is narrowed to the chosen ancestry's (D291). */
function heritageFilter(path, model, creation) {
  if (model.spec(path)?.from !== "heritage") return null;
  const owner = pickedFor("ancestry", model, creation);
  if (!owner) return null;
  return { params: { ancestry_id: owner.entry_id }, none: `No ${owner.name.toLowerCase()} heritages in the loaded content.` };
}

function StepBody({ campaignId, step, definition, model, creation, editor, ed, onChoose, onAddNamed, onAddFrom }) {
  const listId = useId();
  const gen = generatorOfStep(step, definition, model);
  const genPaths = new Set(gen?.paths ?? []);
  const paths = (step.fields ?? []).flatMap((pattern) => model.expand(pattern)).filter((p) => !genPaths.has(p));
  return (
    <div className="sc__body">
      {step.hint && <p className="muted">{step.hint}</p>}
      {gen && <GeneratorStep campaignId={campaignId} step={step} definition={definition} model={model} creation={creation} editor={editor} />}
      <div className="sc__fields">
        {paths.map((p) => {
          const spec = model.spec(p);
          if (!spec || model.absent.has(p)) return null;
          if (spec.type === "entries") return <EntriesField key={p} model={model} path={p} ed={ed} onAddNamed={onAddNamed} />;
          if (spec.type === "rows") return <RowsEditor key={p} model={model} path={p} ed={ed} />;
          if (spec.type === "enum" && typeof spec.from === "string") return <ContentField key={p} model={model} path={p} ed={ed} onChoose={onChoose} />;
          if (!isEditable(spec)) return null;
          return <SourceField key={p} model={model} path={p} ed={ed} />;
        })}
      </div>
      {(step.choose ?? []).map((c, i) => {
        const text = chooseText(c, model);
        const field = c.from && typeof c.from === "object" ? fieldForKind(model, c.from.kind) : null;
        if (!text) return null;
        // The count is the live sheet's: the definition's steps carry none.
        const live = editor.live?.creation?.steps?.find((x) => x.id === step.id)?.choose?.[i]?.chosen;
        const count = typeof live === "number" ? live : c.chosen;
        const rows = field ? chosenRows(model.entriesOf(field), c.from) : [];
        const met = field && typeof count === "number" && count >= (c.choose ?? 1);
        const what = [c.from?.category, c.from?.kind].filter(Boolean).join(" ");
        return (
          <div key={i} className="csf sc__choose">
            <div className="csf__head">
              <span className="csf__l" id={`${listId}-${i}`} tabIndex={-1}>
                {text}
                {typeof count === "number" ? <span className="rem"> · {count} on the sheet</span> : null}
              </span>
            </div>
            {rows.length > 0 && (
              <ul className="sc__rows" aria-label={`Chosen: ${what}`}>
                {rows.map((r) => (
                  <li key={r.id}>
                    <span>{rowName(r)}</span>
                    <Button size="sm" variant="ghost" aria-label={`Remove ${rowName(r)}`} data-rowact="remove" onClick={(e) => removeRow(e, ed, r, `${listId}-${i}`)}>
                      Remove
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            {field && !met && (
              <Button size="sm" variant="ghost" aria-label={chooseFor(what)} onClick={() => onAddFrom(field, ownerFilter(c.from, model, creation))}>
                {CHOOSE_FROM_THE_LOADED_CONTENT}
              </Button>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* ── Finished ─────────────────────────────────────────────────────────────── */

/** The heading a step or the end lands on: focus moves to it when *key* changes, not when the page first opens. */
function useHeadingFocus(key) {
  const ref = useRef(null);
  const before = useRef(key);
  useEffect(() => {
    // Where it opens is not a change of step; only going from one step to another is.
    const was = before.current;
    before.current = key;
    if (was !== null && was !== key) ref.current?.focus();
  }, [key]);
  return ref;
}

function Finished({ campaignId, sheet, definition, madePage, label }) {
  const headingRef = useRef(null);
  useEffect(() => {
    headingRef.current?.focus();
  }, []);
  const values = sheet.values ?? {};
  const data = sheet.data ?? {};
  const name = String(data.name ?? values.name ?? "The character");
  const goldPath = Object.keys(definition?.fields ?? {}).find((p) => /(^|\.)gp$/.test(p));
  const gold = goldPath ? (values[goldPath] ?? data[goldPath]) : null;
  const level = values.level ?? data.level;
  const { title, lines } = finishedLines({ name, sections: pageSections(definition), level, gold, madePage });
  const page = `/campaigns/${campaignId}/wiki/${sheet.lore_entry_id}`;
  return (
    <Doc className={shell} label={label}>
      <div className="card sc__done">
        <h1 ref={headingRef} tabIndex={-1}>
          {title}
        </h1>
        {lines.map((l) => (
          <p key={l} className="muted">
            {l}
          </p>
        ))}
        <div className="row-wrap">
          <Link className="btn btn--primary" to={`${page}/sheet`}>
            {OPEN_THE_SHEET}
          </Link>
          <Link className="btn btn--ghost" to={`${page}/edit`}>
            {WRITE_THE_PAGE}
          </Link>
        </div>
      </div>
    </Doc>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

function StartCharacterPage() {
  const { id: campaignId, sheetId } = useParams();
  const navigate = useNavigate();

  const load = useAsync(async () => {
    const { sheet } = await fetchCreation(campaignId, sheetId);
    const found = await fetchSheetDefinition(sheet.definition.id, sheet.definition.digest);
    return { sheet, definition: found.definition };
  });
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId, sheetId]);

  const loaded = load.status === "done" ? load.result : null;
  const definition = loaded?.definition ?? null;
  const reread = useCallback(async () => (await fetchCreation(campaignId, sheetId)).sheet, [campaignId, sheetId]);
  const [done, setDone] = useState(null);
  const editor = useSheetEditor({ campaignId, entryId: null, result: loaded, reread, enabled: !done });
  const model = useMemo(
    () => (editor.live && definition ? makeModel(editor.live, definition) : null),
    [editor.live, definition],
  );
  const creation = useMemo(() => creationOf(editor.live, editor.state.draft.creation), [editor.live, editor.state.draft.creation]);
  const steps = useMemo(() => stepsOf(definition), [definition]);
  const whyOf = useCallback(
    (step) => (model ? stepWhy(step, { definition, model, creation }) : null),
    [model, definition, creation],
  );
  const [current, setCurrent] = useState(null);
  const [adding, setAdding] = useState(null);
  const [choosing, setChoosing] = useState(null);
  const [dropping, setDropping] = useState(false);
  // Where it opens is worked out once: the first step for a new character, the
  // furthest one reached on this device for one carried on. Choosing on a step
  // must not carry the person off to another.
  const [start, setStart] = useState(null);
  if (model && start === null && steps.length) setStart(steps[Math.min(readReached(sheetId), steps.length - 1)].id);
  const here = current ?? start;
  const index = steps.findIndex((s) => s.id === here);
  // The furthest step reached: the strip's ticks stop there.
  const [reached, setReached] = useState(0);
  if (index > reached) setReached(index);
  useEffect(() => {
    if (reached > 0) writeReached(sheetId, reached);
  }, [sheetId, reached]);
  const step = steps[index] ?? null;
  const headingRef = useHeadingFocus(here);

  const ed = useMemo(
    () =>
      model
        ? makeEd({
            campaignId,
            // A character being started has no GM's locks or audiences to set.
            sheet: { ...editor.live, access: { ...editor.live.access, can_lock: false } },
            definition,
            state: editor.state,
            actions: {
              edit: editor.edit,
              setLock: editor.setLock,
              setAudience: editor.setAudience,
              editEntry: editor.editEntry,
              removeEntry: editor.removeEntry,
              addFrom: (field) => setAdding({ field }),
            },
            roster: null,
          })
        : null,
    [model, campaignId, editor.live, definition, editor.state, editor.edit, editor.setLock, editor.setAudience, editor.editEntry, editor.removeEntry],
  );

  const finish = useAsync(async () => {
    const { status, version } = await editor.flush();
    if (status === "failed" || status === "conflict") throw new Error("What you chose isn’t saved yet. Save it first, then finish.");
    if (status === "saving") throw new Error("What you chose is still being saved. Try again in a moment.");
    const sheet = await finishCharacter(campaignId, sheetId, version);
    forgetReached(sheetId);
    setDone({ sheet, madePage: !loaded?.sheet?.lore_entry_id });
    return sheet;
  });
  // A name typed for a choice from content (D250): saved with the draft first, then added as a row.
  const addNamed = async (path, name) => {
    const { status, version } = await editor.flush();
    if (status === "failed" || status === "conflict" || status === "saving") {
      throw new Error("What you chose isn’t saved yet. Try again in a moment.");
    }
    const kind = model.spec(path)?.kinds?.[0];
    const sheet = await patchSheet(campaignId, sheetId, {
      expected_version: version,
      entries: { add: [{ field: path, name, ...(kind ? { kind } : {}) }] },
    });
    editor.adoptKeeping(sheet);
  };
  const drop = useAsync(async () => {
    await deleteStartedCharacter(campaignId, sheetId);
    forgetReached(sheetId);
    navigate(`/campaigns/${campaignId}/members`);
  });

  const members = `/campaigns/${campaignId}/members`;
  const name = model?.value("name");
  const label = `${MEMBERS} · ${typeof name === "string" && name ? name : NEW_CHARACTER}`;

  if (done) {
    return <Finished campaignId={campaignId} sheet={done.sheet} definition={definition} madePage={done.madePage} label={label} />;
  }

  if (load.status === "idle" || load.busy) {
    return (
      <Doc className={shell} label={label} title={START_A_CHARACTER}>
        <Busy>Loading the character…</Busy>
      </Doc>
    );
  }

  if (load.failed || !model) {
    const status = load.error?.status;
    const gone = status === 404;
    const finished = status === 409;
    return (
      <Doc className={shell} label={label} title={START_A_CHARACTER}>
        {gone ? (
          <p className="muted">This character isn’t here. It may have been finished, thrown away, or cleared after 30 days untouched.</p>
        ) : finished ? (
          <p className="muted">This character is already finished. Its sheet is on its page.</p>
        ) : (
          <Banner kind="warn" title="Wayside Table couldn’t load the character" actions={<Button onClick={load.retry}>Try again</Button>} />
        )}
        <Link className="btn btn--ghost btn--sm" to={members}>
          Back to {MEMBERS}
        </Link>
      </Doc>
    );
  }

  const why = step ? whyOf(step) : null;
  const next = steps[index + 1] ?? null;
  const last = !next;
  const allDone = steps.every((s) => !whyOf(s));
  const unfinished = steps.filter((s) => whyOf(s)).map((s) => s.label);
  const save = editor.state.save;

  return (
    <Doc className={shell} label={label}>
      <div className="cs__titlerow">
        <h1 id="sc-step-h" ref={headingRef} tabIndex={-1}>
          {step?.label ?? START_A_CHARACTER}
        </h1>
        <SaveState
          blank
          state={editor.state.refusal ? "failed" : save}
          note={editor.state.refusal ? "Not saved. That part of the sheet is the GM’s to change." : undefined}
          at={editor.state.savedAt ?? undefined}
          onRetry={editor.retry}
        />
      </div>
      <StepStrip
        label="Steps"
        steps={stripSteps(steps, here, (s) => !whyOf(s), reached)}
        onStep={(id) => setCurrent(id)}
      />
      {editor.state.message && save === "failed" && <InlineError onRetry={editor.retry}>{editor.state.message}</InlineError>}
      {save === "conflict" && (
        <Banner kind="warn" title="Somebody else changed this character" actions={<Button onClick={editor.takeTheirs}>Take theirs</Button>}>
          <Button variant="ghost" onClick={editor.keepMine}>
            Keep mine
          </Button>
        </Banner>
      )}
      {step && (
        <section className="sc__step" aria-labelledby="sc-step-h">
          <StepBody
            campaignId={campaignId}
            step={step}
            definition={definition}
            model={model}
            creation={creation}
            editor={editor}
            ed={ed}
            onChoose={(path, fieldLabel) => setChoosing({ path, label: fieldLabel })}
            onAddNamed={addNamed}
            onAddFrom={(field, filter) => setAdding({ field, filter })}
          />
        </section>
      )}
      <div className="row-wrap sc__nav">
        {index > 0 && <Button onClick={() => setCurrent(steps[index - 1].id)}>Back</Button>}
        {next && (
          <Button variant="primary" why={why ?? undefined} onClick={() => setCurrent(next.id)}>
            Next: {next.label.toLowerCase()}
          </Button>
        )}
        {last && (
          <Button
            variant="primary"
            busy={finish.busy}
            why={allDone ? undefined : `Still to do: ${unfinished.join(", ")}.`}
            {...(finish.failed ? { "aria-describedby": "sc-finish-err" } : {})}
            onClick={() => finish.run()}
          >
            {FINISH_THE_CHARACTER}
          </Button>
        )}
      </div>
      {finish.failed && (
        <InlineError id="sc-finish-err" onRetry={finish.retry}>
          {finish.error?.message ?? "Wayside Table couldn’t finish it."}
          {Array.isArray(finish.error?.body?.errors)
            ? ` ${finish.error.body.errors.map((e) => e.message).join(" ")}`
            : ""}
        </InlineError>
      )}
      <p className="sc__drop">
        <Button size="sm" variant="ghost" onClick={() => setDropping(true)}>
          {THROW_IT_AWAY}
        </Button>
      </p>
      {dropping && (
        <Modal
          open
          tier="confirm"
          title={`${THROW_IT_AWAY}?`}
          consequence="Everything chosen for this character so far goes, and the rolls with it."
          confirmLabel={THROW_IT_AWAY}
          confirmVariant="danger"
          busy={drop.busy}
          onConfirm={() => drop.run()}
          onClose={() => setDropping(false)}
        >
          {drop.failed && <InlineError>{drop.error?.message ?? "Wayside Table couldn’t throw it away."}</InlineError>}
        </Modal>
      )}
      {adding && (
        <AddFromContent
          campaignId={campaignId}
          sheetId={sheetId}
          definition={definition}
          field={adding.field}
          filter={adding.filter}
          onBeforeAdd={async () => {
            await editor.flush();
          }}
          onAdded={(sheet) => editor.adoptKeeping(sheet)}
          onClose={() => setAdding(null)}
        />
      )}
      {choosing && (
        <ChooseContent
          campaignId={campaignId}
          sheetId={sheetId}
          field={choosing.path}
          label={choosing.label}
          filter={heritageFilter(choosing.path, model, creation)}
          onChosen={(result) => {
            if (!result) return;
            editor.edit(choosing.path, result.name);
            for (const [p, v] of Object.entries(valuesFromContent(choosing.path, result, model))) editor.edit(p, v);
            editor.choose("picked", choosing.path, {
              entry_id: result.entry_id,
              name: result.name,
              kind: result.kind,
              fields: { boosts: result.fields?.boosts, flaws: result.fields?.flaws, key_attribute: result.fields?.key_attribute },
            });
          }}
          onClose={() => setChoosing(null)}
        />
      )}
    </Doc>
  );
}

/** One character's steps: a different sheet in the address starts them afresh. */
export default function StartCharacter() {
  const { sheetId } = useParams();
  return <StartCharacterPage key={sheetId} />;
}
