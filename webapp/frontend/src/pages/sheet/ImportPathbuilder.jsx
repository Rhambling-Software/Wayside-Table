/**
 * Import from Pathbuilder (#958, D82; IS-429, the drawing's `pathbuilder`): a
 * character built in Pathbuilder 2e comes in as this page's sheet, and the sheet
 * is Wayside Table's afterwards. One dialog, two steps.
 *
 *  1. Choose how: a code (the default; the person's own browser fetches the build
 *     from Pathbuilder, whose server turns servers away), pasted JSON or a .json
 *     file, or the character sheet PDF Pathbuilder fills in.
 *  2. The preview, which saves nothing: what will happen (make the sheet, update
 *     it, or replace another character's, which asks first) and the report of
 *     what was read, what was not and why, which names matched the loaded content
 *     and which stayed text, and where Pathbuilder's own numbers differ from
 *     Wayside Table's. Import saves, against the version that was previewed.
 *
 * A code that cannot be fetched is not an error to dwell on: the dialog hands over
 * the link, switches to Paste, and keeps the code so the sheet records where it
 * came from.
 */

import { useEffect, useId, useRef, useState } from "react";
import { Button, Check, Field, Fold, InlineError, Modal, TabPanel, Tabs, Textarea } from "../../ui/index.js";
import {
  importPathbuilderCharacterJson,
  importPathbuilderCharacterPdf,
  importPathbuilderJson,
  importPathbuilderPdf,
} from "../../api/sheets.js";
import { cleanCode, fetchBuild, pathbuilderUrl } from "./pathbuilder.js";
import { newId } from "../../utils/newId.js";
import "./ImportPathbuilder.css";

export const IMPORT_FROM_PATHBUILDER = "Import from Pathbuilder";
/** The preview's line for a new character (#1388); `whose` is null when it is your own. */
export const newCharacterLine = (whose) =>
  whose
    ? `Importing makes a new character for ${whose}: a page in the wiki, and its sheet from this build.`
    : "Importing makes a new character for you: a page in the wiki, and its sheet from this build.";

const TABS = [
  { id: "code", label: "Code" },
  { id: "paste", label: "Paste or file" },
  { id: "pdf", label: "Character sheet PDF" },
];

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const show = (v) => (v === null || v === undefined || v === "" ? "nothing" : String(v));
/** The warning the server writes about the same numbers the Differences list shows. */
const isCheckWarning = (w) => /numbers Pathbuilder worked out differ/.test(w);

/**
 * With no `entryId` the build is a new character (#1388): `newFor` says whose
 * (`forUserId`, a GM's choice; `characterId`, a character of theirs with no page
 * yet; `whose`, their name for the preview, when it isn't you), and Import makes
 * the page, links it and makes the sheet. `onImported` gets `lore_entry_id`.
 */
export function ImportPathbuilder({ campaignId, entryId = null, newFor = null, onBeforeCommit, onStale, onImported, onClose }) {
  const isNew = !entryId;
  /** Preview `src` (no `opts`) or save it (`opts` says how). */
  const send = (src, opts) => {
    const body = src.kind === "pdf" ? { file: src.file, code: src.code } : { json: src.json, code: src.code };
    if (isNew) {
      const who = { forUserId: newFor?.forUserId ?? null, characterId: newFor?.characterId ?? null };
      if (opts?.commit) who.requestId = requestId.current;
      const call = src.kind === "pdf" ? importPathbuilderCharacterPdf : importPathbuilderCharacterJson;
      return call(campaignId, body, { ...opts, ...who });
    }
    const call = src.kind === "pdf" ? importPathbuilderPdf : importPathbuilderJson;
    return opts ? call(campaignId, entryId, body, opts) : call(campaignId, entryId, body);
  };
  const [tab, setTab] = useState("code");
  const [code, setCode] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [fallback, setFallback] = useState(null); // the code that could not be fetched
  const [problem, setProblem] = useState(null);
  const [retry, setRetry] = useState(null);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState("choose");
  const [preview, setPreview] = useState(null);
  const [source, setSource] = useState(null);
  const [confirmed, setConfirmed] = useState(false);
  const [staleNote, setStaleNote] = useState(false);
  const prefix = useId();
  const headingRef = useRef(null);
  const problemRef = useRef(null);
  const fallbackRef = useRef(null);
  const aborter = useRef(null);
  // One id for each build read: saving it again after a lost answer finds the
  // character the first try made, rather than making another (#1753).
  const requestId = useRef(null);

  useEffect(() => () => aborter.current?.abort(), []);
  // The preview's heading takes focus when it arrives; a problem or the fallback, when they appear.
  useEffect(() => {
    if (step === "preview") headingRef.current?.focus();
  }, [step, preview]);
  useEffect(() => {
    if (problem) problemRef.current?.focus();
  }, [problem]);
  useEffect(() => {
    if (fallback) fallbackRef.current?.focus();
  }, [fallback]);

  const fail = (message, again = null) => {
    setProblem(message);
    setRetry(() => again);
  };

  /** Ask the server what the build would do. `src` is what to send; nothing is saved. */
  const previewFrom = async (src) => {
    const answer = await send(src);
    if (src !== source) requestId.current = newId();
    setSource(src);
    setPreview(answer);
    setConfirmed(false);
    setStep("preview");
    return answer;
  };

  const readIt = async () => {
    setProblem(null);
    setRetry(null);
    let src;
    if (tab === "code") {
      const clean = cleanCode(code);
      if (!clean) return fail("Enter the code as digits only, like 484225.");
      setBusy(true);
      aborter.current = new AbortController();
      try {
        const data = await fetchBuild(clean, { signal: aborter.current.signal });
        src = { kind: "json", json: data, code: clean };
      } catch {
        // Network, CORS, a challenge page, no such code: one answer for all of them.
        setBusy(false);
        setFallback(clean);
        setTab("paste");
        return undefined;
      }
    } else if (tab === "paste") {
      if (!text.trim()) return fail("Paste the JSON first.");
      let json;
      try {
        json = JSON.parse(text);
      } catch {
        return fail("That isn’t valid JSON. Paste all of it, from the first { to the last }.");
      }
      src = { kind: "json", json, code: fallback };
      setBusy(true);
    } else {
      if (!file) return fail("Choose the PDF first.");
      src = { kind: "pdf", file, code: null };
      setBusy(true);
    }
    try {
      await previewFrom(src);
    } catch (e) {
      fail(e?.message || "Wayside Table couldn’t read that. Try again.", () => readIt());
    } finally {
      setBusy(false);
    }
    return undefined;
  };

  const onFile = async (e, kind) => {
    const f = e.target.files?.[0] ?? null;
    setProblem(null);
    if (kind === "pdf") {
      setFile(f);
      return;
    }
    if (!f) return;
    try {
      setText(await f.text());
    } catch {
      fail("Wayside Table couldn’t read that file. Choose it again, or paste its text.");
    }
  };

  const save = async () => {
    setProblem(null);
    setRetry(null);
    setBusy(true);
    try {
      let version = preview.version;
      if (preview.mode !== "create" && onBeforeCommit) version = (await onBeforeCommit()) ?? version;
      const opts = isNew
        ? { commit: true }
        : { commit: true, expectedVersion: version, replace: preview.mode === "replace" && confirmed };
      const answer = await send(source, opts);
      onImported(answer);
    } catch (e) {
      if (e?.status === 409 && e.body?.current) {
        // The sheet moved on while this was open: show the page what it is now, and the preview against it.
        onStale?.(e.body.current);
        try {
          await previewFrom(source);
          setStaleNote(true);
        } catch (e2) {
          fail(e2?.message || "Wayside Table couldn’t read that. Try again.");
        }
      } else if (e?.status === 409) {
        setConfirmed(false);
        fail(e.message);
      } else if (e?.status === 503) {
        fail("Wayside Table is busy reading other files. Try again in a moment.", save);
      } else {
        fail(e?.message || "The import didn’t save. Try again.", save);
      }
    } finally {
      setBusy(false);
    }
  };

  const back = () => {
    setStep("choose");
    setPreview(null);
    setProblem(null);
    setStaleNote(false);
  };

  const needsConfirm = preview?.mode === "replace";
  const actions =
    step === "choose" ? (
      <>
        <Button onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button variant="primary" busy={busy} onClick={readIt}>
          Read it
        </Button>
      </>
    ) : (
      <>
        <Button onClick={back} disabled={busy}>
          Back
        </Button>
        <Button
          variant="primary"
          busy={busy}
          why={needsConfirm && !confirmed ? "Confirm replacing the sheet first." : undefined}
          onClick={save}
        >
          {needsConfirm ? "Replace the sheet" : preview?.mode === "update" ? "Update the sheet" : "Import"}
        </Button>
      </>
    );

  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      title={IMPORT_FROM_PATHBUILDER}
      className="pbi"
      stickyFoot
      actions={actions}
    >
      <div role="status" className="sr-only">
        {busy ? "Reading…" : ""}
      </div>
      {step === "choose" ? (
        <>
          <Tabs idPrefix={prefix} label="How to import" tabs={TABS} active={tab} onChange={(t) => (setTab(t), setProblem(null))} />
          <TabPanel idPrefix={prefix} id="code" active={tab === "code"} className="pbi__panel">
            <Field
              label="Pathbuilder code"
              hint="In Pathbuilder: Menu, Export, Export JSON. It gives a 6-digit code."
              value={code}
              inputMode="numeric"
              autoComplete="off"
              maxLength={12}
              onChange={(e) => setCode(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") readIt();
              }}
            />
          </TabPanel>
          <TabPanel idPrefix={prefix} id="paste" active={tab === "paste"} className="pbi__panel">
            {fallback && (
              <p className="pbi__fallback" role="status" tabIndex={-1} ref={fallbackRef}>
                Couldn’t fetch it from Pathbuilder. Open{" "}
                <a href={pathbuilderUrl(fallback)} target="_blank" rel="noopener noreferrer">
                  this link
                </a>
                , then paste what it shows.
              </p>
            )}
            <Textarea
              label="Paste the JSON"
              rows={6}
              spellCheck={false}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <Field
              label="Or choose a .json file"
              type="file"
              accept=".json,application/json,text/plain"
              onChange={(e) => onFile(e, "json")}
            />
          </TabPanel>
          <TabPanel idPrefix={prefix} id="pdf" active={tab === "pdf"} className="pbi__panel">
            <Field
              label="Character sheet PDF"
              hint="The PDF Pathbuilder fills in for the official Pathfinder 2e sheet."
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => onFile(e, "pdf")}
            />
          </TabPanel>
        </>
      ) : (
        <Preview
          preview={preview}
          whose={isNew ? (newFor?.whose ?? null) : undefined}
          headingRef={headingRef}
          staleNote={staleNote}
          confirmed={confirmed}
          onConfirm={setConfirmed}
        />
      )}
      {problem && (
        <InlineError ref={problemRef} tabIndex={-1} onRetry={retry ?? undefined}>
          {problem}
        </InlineError>
      )}
    </Modal>
  );
}

function Preview({ preview, whose, headingRef, staleNote, confirmed, onConfirm }) {
  const { report, mode } = preview;
  const counts = report.counts;
  const cls = preview.data?.class;
  const level = preview.data?.level;
  const who = [preview.name || "This character", [cls, level].filter((x) => x != null && x !== "").join(" ")]
    .filter(Boolean)
    .join(", ");
  const off = report.checks.filter((c) => !c.ok);
  const warnings = report.warnings.filter((w) => !isCheckWarning(w));
  const kept = report.entries.filter((e) => e.status === "text");
  return (
    <div className="pbi__preview">
      <h4 className="pbi__who" tabIndex={-1} ref={headingRef}>
        {who}
      </h4>
      {staleNote && (
        <p className="pbi__note" role="status">
          The sheet changed while you were looking. This is what the import would change now.
        </p>
      )}
      <p>
        {mode === "create" &&
          whose === undefined &&
          "This page has no sheet yet. Importing makes it from this build."}
        {mode === "create" && whose !== undefined && newCharacterLine(whose)}
        {mode === "update" && "This sheet came from this Pathbuilder character. Importing updates it; the earlier state stays in its history."}
        {mode === "replace" &&
          "This page’s sheet didn’t come from this Pathbuilder character. Importing replaces what the build covers; the earlier state stays in the sheet’s history."}
      </p>
      {mode === "replace" && (
        <Check label="Replace this page’s sheet" checked={confirmed} onChange={onConfirm} />
      )}

      {report.not_read.length > 0 && (
        <section className="pbi__sec" aria-labelledby="pbi-notread">
          <h5 id="pbi-notread">Not read ({counts.not_read})</h5>
          <ul className="pbi__list">
            {report.not_read.map((n, i) => (
              <li key={i}>
                <b>{n.source}</b>
                {n.value !== null && n.value !== undefined && n.value !== "" ? `: ${n.value}` : ""} <span className="muted">— {n.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {warnings.length > 0 && (
        <section className="pbi__sec" aria-labelledby="pbi-warn">
          <h5 id="pbi-warn">{warnings.length === 1 ? "Warning" : "Warnings"}</h5>
          <ul className="pbi__list">
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </section>
      )}

      {off.length > 0 && (
        <section className="pbi__sec" aria-labelledby="pbi-diff">
          <h5 id="pbi-diff">Numbers that differ</h5>
          <ul className="pbi__list">
            {off.map((c) => (
              <li key={c.path}>
                {c.label}: Pathbuilder {show(c.theirs)}, Wayside Table {show(c.ours)}
              </li>
            ))}
          </ul>
          <p className="form__hint">Differences usually mean rules content Wayside Table doesn’t have.</p>
        </section>
      )}

      {mode !== "create" && preview.changes.length > 0 && (
        <section className="pbi__sec" aria-labelledby="pbi-changes">
          <h5 id="pbi-changes">What changes ({preview.changes.length})</h5>
          <ul className="pbi__list">
            {preview.changes.map((c) => (
              <li key={c.path}>
                {c.label}: {show(c.from)} → {show(c.to)}
              </li>
            ))}
          </ul>
        </section>
      )}

      {report.entries.length > 0 && (
        <section className="pbi__sec" aria-labelledby="pbi-entries">
          <h5 id="pbi-entries">Feats, items and spells</h5>
          <p>
            {counts.matched} matched to the loaded content, {kept.length} kept as text.
          </p>
          <Fold summary={`See all ${report.entries.length}`} className="pbi__fold">
            <ul className="pbi__list">
              {report.entries.map((e, i) => (
                <li key={i}>
                  {e.label}: {e.name} <span className="muted">{e.status === "matched" ? "matched" : "kept as text"}</span>
                </li>
              ))}
            </ul>
          </Fold>
        </section>
      )}

      <Fold summary={`Read: ${plural(counts.read, "field", "fields")}`} className="pbi__fold">
        <ul className="pbi__list">
          {report.read.map((r) => (
            <li key={r.path}>
              {r.label}: {show(r.value)}
            </li>
          ))}
        </ul>
      </Fold>
    </div>
  );
}
