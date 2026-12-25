/**
 * Update to version n (#958, D83, IS-423): a sheet made under an older version
 * of its system's definition reads as it is, and the GM is offered the newer
 * one with what would change, when they are ready. Never forced, never
 * automatic: nothing here runs until "Update to version n" is confirmed.
 *
 * Shown only when a newer version exists, the viewer may apply it
 * (`access.can_upgrade`: the GM) and the server has a way to update from this
 * sheet's version (the preview answers 422 when it has not, and then nothing
 * is shown: there is nothing to offer).
 */

import { useEffect, useState } from "react";
import { Banner, Button, InlineError, Modal, WhatChanges, useAsync } from "../../ui/index.js";
import { previewSheetUpgrade } from "../../api/sheets.js";
import {
  NOTHING_TO_CHANGE,
  UPDATE_STAYS_READABLE,
  WHAT_CHANGES,
  savedAgainstVersion,
  updateToVersion,
} from "../../vocabulary.js";

const clip = (text, n = 60) => (text.length > n ? `${text.slice(0, n - 1)}…` : text);

/** A stored value, in a cell. */
export function valueText(value) {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "string" || typeof value === "number") return clip(String(value));
  if (Array.isArray(value)) return `${value.length} ${value.length === 1 ? "row" : "rows"}`;
  return clip(JSON.stringify(value));
}

const rowsText = (n, label) => `${n} ${n === 1 ? "row" : "rows"} in ${label}`;

/** One change from the server, as a row of the What changes table. */
export function changeRow(c, from, to) {
  const note = c.note ? ` ${c.note}.` : "";
  if (c.dropped) {
    return {
      label: c.label,
      before: c.rows ? rowsText(c.rows, c.label) : valueText(c.before),
      after: "Dropped",
      why: `It isn’t on version ${to}. It stays in the version the update is made from.${note}`,
    };
  }
  if (c.op === "rename" || c.op === "move") {
    const same = c.rows
      ? { before: rowsText(c.rows, c.from_label), after: rowsText(c.rows, c.label) }
      : { before: valueText(c.before), after: valueText(c.after) };
    return {
      label: c.label,
      ...same,
      why: `${c.op === "rename" ? "Renamed from" : "Moved from"} ${c.from_label}.${note}`,
    };
  }
  if (c.op === "default") {
    return { label: c.label, before: "", after: valueText(c.after), why: `Version ${to} starts it here.${note}` };
  }
  return {
    label: c.label,
    before: valueText(c.before),
    after: valueText(c.after),
    why: `Worked out from the sheet.${note}`,
  };
}

/** "What changes" for a preview: the table, or the plain fact that nothing does. */
export function Changes({ preview, caption }) {
  const rows = (preview.changes ?? []).map((c) => changeRow(c, preview.from_version, preview.to_version));
  if (!rows.length) return <p className="muted">{NOTHING_TO_CHANGE}</p>;
  const dropped = (preview.dropped ?? []).length;
  return (
    <>
      <WhatChanges
        rows={rows}
        beforeLabel={`Version ${preview.from_version}`}
        afterLabel={`Version ${preview.to_version}`}
        caption={caption}
      />
      {dropped > 0 && (
        <p className="form__hint">
          {dropped === 1 ? "The dropped value stays" : "The dropped values stay"} in the sheet’s history, under Versions,
          and can be put back.
        </p>
      )}
    </>
  );
}

/**
 * `sheet` is the SheetOut. `onUpdate(to)` does it (the page saves what is
 * typed first, then applies, then reads the sheet again) and rejects with the
 * server's sentence if it can't.
 */
export function UpdateToVersion({ campaignId, sheet, onUpdate }) {
  const have = sheet.definition?.version;
  const latest = sheet.definition?.latest_version;
  const offered = Boolean(sheet.access?.can_upgrade) && sheet.status !== "creating" && latest > have;

  // Kept while asking again (every autosave), so an open dialog stays open.
  const load = useAsync(() => previewSheetUpgrade(campaignId, sheet.id, latest), { keep: true });
  const { run } = load;
  useEffect(() => {
    if (offered) run();
  }, [offered, run, campaignId, sheet.id, sheet.version, latest]);

  const [showing, setShowing] = useState(false);
  const [asking, setAsking] = useState(false);
  const apply = useAsync(async () => onUpdate(latest));

  if (!offered) return null;
  // No way to update from here (422), or the version went away (404): nothing to offer.
  if (load.failed && (load.error?.status === 404 || load.error?.status === 422)) return null;
  if (load.failed && !load.result) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t check the update" actions={<Button onClick={load.retry}>Try again</Button>}>
        The sheet is unchanged and reads as it is.
      </Banner>
    );
  }
  if (!load.result) return null;
  const preview = load.result;
  const hasChanges = (preview.changes ?? []).length > 0;
  const system = sheet.system?.short_name ?? "rules";
  const dropped = (preview.dropped ?? []).length;

  return (
    <>
      <Banner
        kind="warn"
        title={savedAgainstVersion(have, system)}
        actions={
          <>
            <Button variant="primary" size="sm" onClick={() => setAsking(true)}>
              {updateToVersion(latest)}
            </Button>
            {hasChanges && (
              <Button variant="ghost" size="sm" aria-expanded={showing} aria-controls="cs-update-changes" onClick={() => setShowing((v) => !v)}>
                {WHAT_CHANGES}
              </Button>
            )}
          </>
        }
      >
        {hasChanges
          ? `Version ${latest} is ready. It would change: ${preview.summary}. ${UPDATE_STAYS_READABLE}`
          : `Version ${latest} is ready. ${NOTHING_TO_CHANGE}`}
      </Banner>
      {showing && hasChanges && (
        // A plain box: the table inside is already a region named by its
        // caption, and a second region of the same name is axe's
        // landmark-unique (the #1364 render check).
        <div id="cs-update-changes" className="csg">
          <Changes preview={preview} caption={`${WHAT_CHANGES} in version ${latest}`} />
        </div>
      )}
      <Modal
        open={asking}
        onClose={() => {
          setAsking(false);
          apply.reset();
        }}
        tier="confirm"
        title={`${updateToVersion(latest)}?`}
        consequence={
          `The sheet moves onto version ${latest}.` +
          (hasChanges ? ` ${preview.summary}.` : "") +
          ` How it is now is kept as a version first${dropped ? `, with ${dropped === 1 ? "the value that is dropped" : "the values that are dropped"}` : ""}, so this can be put back from Versions.`
        }
        confirmLabel={updateToVersion(latest)}
        busy={apply.busy}
        onConfirm={async () => {
          const done = await apply.run();
          if (done !== undefined) setAsking(false);
        }}
      >
        {apply.failed && <InlineError>{apply.error?.message || "Wayside Table couldn’t update the sheet. It’s unchanged."}</InlineError>}
      </Modal>
    </>
  );
}
