/**
 * The versions of a sheet (lane 11 PR 10, #737; contract §3.8 routes #9 and
 * #10; D69, D74). Every save is a version, and hit points are not: a version
 * says who changed what and when, and any of them can be put back as a new
 * version on top, so putting one back can itself be put back.
 */

import { useEffect, useRef, useState } from "react";
import { Banner, Busy, Button, InlineError, Modal, useAsync } from "../../ui/index.js";
import { fetchSheetVersions } from "../../api/sheets.js";
import { focusSoon } from "../../utils/focusSoon.js";
import { PUT_BACK, VERSIONS } from "../../vocabulary.js";

const DAY = 24 * 60 * 60 * 1000;
const TIME = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "short" });
const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short" });

/** "Today 21:14", "Sun", "14 Sep": how the drawing dates a version. */
export function whenText(iso, now = new Date()) {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "";
  const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOfDay(now) - startOfDay(at)) / DAY);
  if (days <= 0) return `Today ${TIME.format(at)}`;
  if (days === 1) return `Yesterday ${TIME.format(at)}`;
  if (days < 7) return WEEKDAY.format(at);
  return DATE.format(at);
}

const KIND_WORD = {
  created: "made",
  restore: "put back",
  level: "levelled up",
  import: "imported",
  migration: "updated",
  save: "saved",
  conversion: "converted",
};

/** What a version says happened: the server's summary, else the kind of save. */
export const summaryOf = (v) => v.summary || KIND_WORD[v.kind] || "saved";

export function Versions({ campaignId, sheetId, version, onPutBack, onClose }) {
  // Kept while it reads again: "Put it back" is still there to return to when
  // its dialog closes (#1754).
  const load = useAsync(() => fetchSheetVersions(campaignId, sheetId), { keep: true });
  const { run } = load;
  // Read when it opens, and again whenever the sheet is saved or put back.
  useEffect(() => {
    run();
  }, [run, version]);

  // It opens far from the menu that asked for it, so the keyboard goes along.
  const heading = useRef(null);
  useEffect(() => {
    focusSoon(() => heading.current);
  }, []);

  const [asking, setAsking] = useState(null);
  const restore = useAsync(async (v) => onPutBack(v.id));
  const list = Array.isArray(load.result) ? load.result : [];

  return (
    <section className="csg cs__versions" aria-labelledby="cs-versions-t">
      <h2 className="csg__t">
        <span id="cs-versions-t" ref={heading} tabIndex={-1}>
          {VERSIONS}
        </span>
        <Button variant="ghost" size="sm" onClick={onClose}>
          Close
        </Button>
      </h2>
      {(load.status === "idle" || load.busy) && list.length === 0 && <Busy>Loading the versions…</Busy>}
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the versions" actions={<Button onClick={load.retry}>Try again</Button>}>
          The sheet is unchanged.
        </Banner>
      )}
      {list.length > 0 && (
        <ul className="skl">
          {list.map((v, i) => (
            <li key={v.id}>
              <span className="n">
                {[whenText(v.created_at), v.author?.name, summaryOf(v)].filter(Boolean).join(" · ")}
              </span>
              {i === 0 ? (
                <span className="rem">Now</span>
              ) : v.restorable === false ? (
                <span className="rem">{`Kept: written for ${v.system?.short_name ?? "another game"}`}</span>
              ) : (
                <Button variant="ghost" size="sm" onClick={() => setAsking(v)} aria-label={`${PUT_BACK}: ${whenText(v.created_at)}`}>
                  {PUT_BACK}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {restore.failed && <InlineError>{restore.error?.message || "Wayside Table couldn’t put that version back."}</InlineError>}
      <Modal
        open={Boolean(asking)}
        onClose={() => setAsking(null)}
        tier="confirm"
        title={asking ? `Put back the version from ${whenText(asking.created_at)}?` : ""}
        consequence="The sheet goes back to how it was then. How it is now is kept as a version, so this can be put back too."
        confirmLabel={PUT_BACK}
        busy={restore.busy}
        onConfirm={async () => {
          const done = await restore.run(asking);
          if (done !== undefined) setAsking(null);
        }}
      />
    </section>
  );
}
