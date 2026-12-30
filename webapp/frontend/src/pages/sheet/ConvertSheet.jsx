/**
 * Convert a sheet saved for another game (#958; IS-424, D5 as amended by lane 9;
 * the drawing's `otherSystem`).
 *
 * A sheet is saved for the system its definition belongs to. When the
 * campaign plays another, the sheet page says so (`ConvertNotice`) and offers
 * "Convert into <game>, as a draft" or "Keep it as it is" (remembered on this
 * device, as "Not yet" is for a level; the page's More menu still offers it).
 * Only a reader who may edit the sheet is told (the server says:
 * `sheet.other_system`), and with no AI set up the button says why it is off.
 *
 * The draft (`ConvertDraft`) is asked for when it opens: the campaign's AI
 * reads the old sheet and the new definition and answers values and entries,
 * each with how sure it was and why. Nothing is saved. What the new sheet
 * refused is listed under "Not converted" with the reason, and the person
 * may edit a value or leave a line out before "Convert the sheet", which
 * posts the draft back: the server checks it all again and does not ask the
 * AI a second time. The AI never decides anything but the proposal.
 */

import { useCallback, useEffect, useState } from "react";
import { Banner, Busy, Button, Chip, Fold, InlineError, Modal, useAsync } from "../../ui/index.js";
import { applySheetConversion, draftSheetConversion, fetchSheetConvertOffer } from "../../api/sheets.js";
import { reasonText } from "../../hooks/useCampaignAi.js";
import "./ConvertSheet.css";
import {
  ASKING_THE_AI,
  CONVERTED,
  CONVERT_THE_SHEET,
  KEEP_IT_AS_IT_IS,
  KEPT_AS_TEXT,
  LEFT_AS_LOCKED,
  LEFT_OUT,
  NOTHING_TO_CONVERT,
  NOT_CONVERTED,
  convertBody,
  convertConsequence,
  stayHidden,
  convertHeading,
  convertInto,
  convertTitle,
} from "../../vocabulary.js";

const keepKey = (sheetId) => `qb.convert.keep.${sheetId}`;
function readKept(sheetId) {
  try {
    return window.localStorage.getItem(keepKey(sheetId)) === "1";
  } catch {
    return false;
  }
}

/** The offer for this page's sheet, asked only when the sheet is for another system. */
export function useConvertOffer(campaignId, entryId, sheet) {
  const other = sheet?.other_system?.campaign_system?.id ?? null;
  const sheetId = sheet?.id ?? null;
  // The answer is kept with what it was asked about, so a sheet that has
  // changed (converted, or another page) is never shown the last one's.
  const key = other && sheetId ? `${campaignId}:${entryId}:${sheetId}:${other}` : null;
  const [found, setFound] = useState({ key: null, offer: null });
  useEffect(() => {
    if (!key) return undefined;
    let alive = true;
    fetchSheetConvertOffer(campaignId, entryId)
      .then((offer) => alive && setFound({ key, offer }))
      .catch(() => alive && setFound({ key, offer: null }));
    return () => {
      alive = false;
    };
  }, [key, campaignId, entryId]);
  return found.key === key && found.offer?.offered ? found.offer : null;
}

/** "This sheet is for D&D 5e": with Convert and Keep it as it is. */
export function ConvertNotice({ sheet, offer, onConvert, needs = null }) {
  const [kept, setKept] = useState(() => (sheet ? readKept(sheet.id) : false));
  if (!sheet || !offer || kept) return null;
  const off = !offer.ai_configured ? offer.detail : needs ? reasonText(needs) : undefined;
  return (
    <Banner
      kind="warn"
      icon="warning"
      title={convertTitle(offer.from.short_name)}
      actions={
        <>
          <Button variant="primary" size="sm" why={off} onClick={onConvert}>
            {convertInto(offer.to.short_name)}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              try {
                window.localStorage.setItem(keepKey(sheet.id), "1");
              } catch {
                // Not remembered: it asks again next time.
              }
              setKept(true);
            }}
          >
            {KEEP_IT_AS_IT_IS}
          </Button>
        </>
      }
    >
      {convertBody(offer.to.short_name)}
    </Banner>
  );
}

const NUMBER_TYPES = new Set(["int", "modifier", "dots", "number", "quantity", "percentile"]);

/** The control a value is edited with, or null when it is only shown (a rank, a list). */
function Edit({ row, onChange }) {
  const { spec, label } = row;
  const common = { "aria-label": label, disabled: !row.include };
  if (NUMBER_TYPES.has(spec.type)) {
    return (
      <input
        {...common}
        type="number"
        step="any"
        className="cs__cv-in"
        value={row.value}
        onChange={(e) => onChange(e.target.value === "" ? "" : Number(e.target.value))}
      />
    );
  }
  if (spec.type === "bool") {
    return <input {...common} type="checkbox" checked={Boolean(row.value)} onChange={(e) => onChange(e.target.checked)} />;
  }
  if (spec.type === "enum" && spec.choices && !spec.free && !spec.from) {
    return (
      <select {...common} className="cs__cv-in" value={String(row.value)} onChange={(e) => onChange(e.target.value)}>
        {spec.choices.map((c) => (
          <option key={c} value={c}>
            {c}
          </option>
        ))}
      </select>
    );
  }
  if (spec.type === "str" || spec.type === "text" || spec.type === "enum") {
    const text = String(row.value);
    // A long value is a textarea, so the whole of what is being accepted can be
    // read (the #1365 render check found one cut off at "Guild artisan with a…").
    if (spec.type === "text" || text.length > 40) {
      return (
        <textarea
          {...common}
          className="cs__cv-in cs__cv-in--long"
          rows={Math.min(4, Math.max(2, Math.ceil(text.length / 40)))}
          value={text}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    }
    return <input {...common} type="text" className="cs__cv-in" value={text} onChange={(e) => onChange(e.target.value)} />;
  }
  return <span>{row.display}</span>;
}

const SURE = { high: "sure", medium: "fairly sure", low: "a guess" };

function Sure({ row }) {
  if (!row.confidence) return null;
  return (
    <Chip kind={row.confidence === "low" ? "warn" : "default"}>
      {SURE[row.confidence]}
    </Chip>
  );
}

function Why({ row }) {
  const parts = [];
  if (row.from?.length) parts.push(`from ${row.from.join(", ")}`);
  if (row.note && row.confidence !== "high") parts.push(row.note);
  return parts.length ? <span className="rem">{parts.join(" · ")}</span> : null;
}

/**
 * The draft, in a dialog: asked for on open, reviewed, then accepted or not.
 * `flush` saves what is typed first (the draft is of the saved sheet).
 */
export function ConvertDraft({ campaignId, entryId, name, offer, flush, onConverted, onClose }) {
  const [rows, setRows] = useState(null);
  const [entries, setEntries] = useState([]);
  const ask = useAsync(async () => {
    const saved = await flush?.();
    if (saved && (saved.status === "failed" || saved.status === "conflict")) {
      throw new Error("What you typed isn’t saved yet. Save it first, then convert.");
    }
    const draft = await draftSheetConversion(campaignId, entryId);
    setRows(draft.report.converted.map((c) => ({ ...c, include: true, display: c.display })));
    setEntries(draft.report.entries.map((e) => ({ ...e, include: true })));
    return draft;
  });
  const { run } = ask;
  useEffect(() => {
    run();
  }, [run]);

  const draft = ask.status === "done" ? ask.result : null;
  const apply = useAsync(async () => {
    const data = {};
    // What each value was made from goes back too, so it stays as private as that was.
    const sources = {};
    for (const r of rows) {
      if (!r.include || r.value === "") continue;
      data[r.path] = r.value;
      sources[r.path] = r.from_keys ?? [];
    }
    const chosen = entries
      .filter((e) => e.include)
      .map((e) => ({ field: e.field, kind: e.kind, name: e.name, fields: e.fields ?? {}, from_keys: e.from_keys ?? [] }));
    return applySheetConversion(campaignId, entryId, {
      data,
      sources,
      entries: chosen,
      expected_version: draft.version,
      replace: true,
    });
  });
  const locks = draft?.report.locks;
  const nothing = draft && !rows?.some((r) => r.include && r.value !== "") && !entries.some((e) => e.include);
  const why = locks?.blocked ? locks.detail : nothing ? NOTHING_TO_CONVERT : undefined;
  const set = (i, patch) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const setEntry = (i, patch) => setEntries((es) => es.map((e, j) => (j === i ? { ...e, ...patch } : e)));
  const from = offer.from.short_name;
  const to = offer.to.short_name;
  const close = useCallback(() => {
    if (!apply.busy) onClose();
  }, [apply.busy, onClose]);

  return (
    <Modal
      open
      onClose={close}
      title={convertHeading(name, to)}
      className="cs__convert"
      stickyFoot
      actions={
        <>
          <Button onClick={close} disabled={apply.busy}>
            Cancel
          </Button>
          <Button
            variant="primary"
            busy={apply.busy}
            why={!draft ? "Wait for the draft." : why}
            onClick={async () => {
              const done = await apply.run();
              if (done !== undefined) onConverted(done);
            }}
          >
            {CONVERT_THE_SHEET}
          </Button>
        </>
      }
    >
      {(ask.status === "idle" || ask.busy) && <Busy>{ASKING_THE_AI}</Busy>}
      {ask.failed && (
        <InlineError onRetry={ask.retry}>{ask.error?.message || "The AI couldn’t convert this sheet. Try again."}</InlineError>
      )}
      {draft && (
        <div className="cs__cv">
          <p style={{ margin: 0 }}>{convertConsequence(from, to)}</p>
          {locks?.blocked && (
            <Banner kind="warn" title="Ask your GM">
              {locks.detail}
            </Banner>
          )}
          {draft.report.hidden?.length > 0 && <p className="rem">{stayHidden(draft.report.hidden)}</p>}
          {draft.report.warnings.map((w) => (
            <p key={w} className="rem">
              {w}
            </p>
          ))}

          <section aria-labelledby="cv-done">
            <h3 id="cv-done" className="csg__t">
              {CONVERTED} ({rows.length})
            </h3>
            {rows.length === 0 && <p className="muted">{NOTHING_TO_CONVERT}</p>}
            <ul className="skl">
              {rows.map((r, i) => (
                <li key={r.path}>
                  <span className="n">
                    <b>{r.label}</b> <Edit row={r} onChange={(value) => set(i, { value })} /> <Sure row={r} /> <Why row={r} />
                  </span>
                  <label className="rem">
                    <input
                      type="checkbox"
                      checked={!r.include}
                      aria-label={`${LEFT_OUT}: ${r.label}`}
                      onChange={(e) => set(i, { include: !e.target.checked })}
                    />{" "}
                    {LEFT_OUT}
                  </label>
                </li>
              ))}
            </ul>
          </section>

          {entries.length > 0 && (
            <section aria-labelledby="cv-entries">
              <h3 id="cv-entries" className="csg__t">
                Feats, spells and items ({entries.length})
              </h3>
              <ul className="skl">
                {entries.map((e, i) => (
                  <li key={`${e.field}:${e.name}`}>
                    <span className="n">
                      <b>{e.name}</b> <span className="rem">{e.label}</span>{" "}
                      {e.status === "matched" ? (
                        <Chip kind="on">in the rules{e.match?.pack_name ? `: ${e.match.pack_name}` : ""}</Chip>
                      ) : (
                        <Chip>{KEPT_AS_TEXT}</Chip>
                      )}{" "}
                      <Sure row={e} /> <Why row={e} />
                    </span>
                    <label className="rem">
                      <input
                        type="checkbox"
                        checked={!e.include}
                        aria-label={`${LEFT_OUT}: ${e.name}`}
                        onChange={(ev) => setEntry(i, { include: !ev.target.checked })}
                      />{" "}
                      {LEFT_OUT}
                    </label>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {draft.report.kept.length > 0 && (
            <section aria-labelledby="cv-kept">
              <h3 id="cv-kept" className="csg__t">
                {LEFT_AS_LOCKED}
              </h3>
              <ul className="skl">
                {draft.report.kept.map((k) => (
                  <li key={k.path}>
                    <span className="n">
                      <b>{k.label}</b> {String(k.value)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {draft.report.not_converted.length > 0 && (
            <Fold summary={`${NOT_CONVERTED} (${draft.report.not_converted.length})`}>
              <ul className="skl">
                {draft.report.not_converted.map((n, i) => (
                  <li key={`${n.source}:${i}`}>
                    <span className="n">
                      <span>
                        <b>{n.source}</b>
                        {n.value !== null && n.value !== undefined && n.value !== "" ? `: ${String(n.value)}` : ""}
                      </span>{" "}
                      <span className="rem">{n.reason}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </Fold>
          )}
        </div>
      )}
      {apply.failed && (
        <InlineError>{apply.error?.message || "Wayside Table couldn’t convert the sheet. Nothing has changed. Try again."}</InlineError>
      )}
    </Modal>
  );
}
