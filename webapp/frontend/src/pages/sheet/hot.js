/**
 * The hot half of a sheet at the table (lane 11 PR 11, #737; IS-412 to
 * IS-414, D74): hit points, tracks, conditions, spell slots, an expended
 * spell. Written at once through route #7 (or a rest, route #14), with **no
 * version** and no `expected_version`; every answer is the server's hot half,
 * laid over the sheet on screen (`editState`'s `hot`).
 *
 * While the page is open and visible it asks route #8 every few seconds
 * whether the hot half has moved (`since_rev`, a 304 when not), so the GM and
 * the player see each other's hit points without a reload.
 *
 * Nothing here rolls a die (D85): Cast spends a slot, a rest gives things back.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { fetchSheetResources, postSheetResources, takeSheetRest } from "../../api/sheets.js";

export const POLL_MS = 5000;

/** `{list path: Set(column)}`: the columns a rest resets are changed at the table (the server's `hot_columns`). */
export function hotColumns(definition) {
  const out = {};
  for (const rest of Object.values(definition?.rests ?? {})) {
    for (const op of rest?.ops ?? []) {
      if (op?.op === "rows" && op.path && op.column) (out[op.path] ??= new Set()).add(op.column);
    }
  }
  // Columns the definition names as changed at the table (#1513: a shield's `equipped`).
  for (const [path, columns] of Object.entries(definition?.hot_rows ?? {})) {
    if (Array.isArray(columns)) for (const c of columns) (out[path] ??= new Set()).add(c);
  }
  return out;
}

/** The rests a reader may take from the Rest… dialog: all but the session start's. */
export const restsOf = (definition) =>
  Object.entries(definition?.rests ?? {}).filter(([key, rest]) => key !== "session" && rest && typeof rest === "object");

/** A rest whose only op gives back one resource (Refocus): offered beside that resource too. */
export function quickRestFor(definition, path) {
  return restsOf(definition).find(([, rest]) => {
    const ops = rest.ops ?? [];
    return ops.length > 0 && ops.every((op) => op.op === "restore" && op.path === path);
  });
}

const CONDITION_REF = /@conditions\.([A-Za-z0-9_-]+)\.value/g;

/** A condition's slug as a sheet prints it: `off_guard` → "Off-guard". */
export const conditionName = (slug) => {
  const s = String(slug).replace(/_/g, "-");
  return s ? s[0].toUpperCase() + s.slice(1) : s;
};

/**
 * The conditions this definition knows, from its modifiers: `[{slug, name,
 * valued}]`. A condition whose own value is in a modifier's arithmetic
 * (Frightened 1 is −1) is valued; one that only switches a modifier on
 * (Off-guard) is not.
 */
export function knownConditions(definition) {
  const found = new Map();
  // The game's own list first: `slug: "Name"` (5e) or `slug: {name, valued}` (2e).
  // A modifier names the same condition with underscores ("off_guard"), so the
  // two meet under that spelling; the slug kept is the table's.
  for (const [slug, entry] of Object.entries(definition?.tables?.conditions ?? {})) {
    const name = typeof entry === "string" ? entry : entry?.name;
    if (!name) continue;
    found.set(slug.replace(/-/g, "_"), { slug, name, valued: Boolean(entry?.valued) });
  }
  const scan = (src, valued) => {
    if (typeof src !== "string") return;
    for (const match of src.matchAll(CONDITION_REF)) {
      const key = match[1].replace(/-/g, "_");
      const was = found.get(key);
      found.set(key, { slug: was?.slug ?? key, name: was?.name ?? conditionName(key), valued: Boolean(was?.valued) || valued });
    }
  };
  for (const m of definition?.modifiers ?? []) {
    scan(m?.value, true);
    scan(m?.when, false);
  }
  // A computed field's arithmetic counts too (Doomed shortens Dying).
  for (const spec of Object.values(definition?.fields ?? {})) scan(spec?.expr, true);
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** The table's steps for a pool: −5 / −1 / +1 / +5 for hit points, −1 / +1 for a small one. */
export const stepsFor = (max) => (max > 10 ? [-5, -1, 1, 5] : [-1, 1]);

/** A resource's current value: kept, else its max (a pool starts full). */
export function currentOf(raw, max) {
  if (raw === null || raw === undefined) return max;
  if (typeof raw !== "object") return raw;
  return raw.current ?? raw.value ?? max;
}

/**
 * The page's hand on the hot half: `apply(ops)`, `rest(key, body)`, `busy`
 * while a write is in flight, and the last `error` (the text of a refusal).
 * `onHot(answer)` lays each answer over the sheet. Polls while `enabled`, until
 * the sheet is gone or no longer this reader's (`onGone`).
 */
const isLockRefusal = (e) => e?.status === 403 && /locked by the GM/i.test(e?.message ?? "");

export function useHotHalf({ campaignId, sheetId, rev, onHot, onRefused, onGone, enabled = true }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const revRef = useRef(rev);
  useEffect(() => {
    revRef.current = rev;
  }, [rev]);

  const write = useCallback(
    async (call) => {
      setBusy(true);
      setError(null);
      try {
        const answer = await call();
        onHot(answer, true);
        return answer;
      } catch (e) {
        if (isLockRefusal(e) && onRefused) {
          // The GM's lock: said on the save line, and the hot half read again
          // so the page is the server's (and has the lock on it).
          onRefused(e.message);
          fetchSheetResources(campaignId, sheetId, { sinceRev: -1 })
            .then((answer) => answer && onHot(answer))
            .catch(() => {});
        } else {
          setError(e?.message || "That didn’t reach the server. Try again.");
        }
        return null;
      } finally {
        setBusy(false);
      }
    },
    [onHot, onRefused, campaignId, sheetId],
  );

  const apply = useCallback((ops) => write(() => postSheetResources(campaignId, sheetId, ops)), [write, campaignId, sheetId]);
  const rest = useCallback(
    (key, body = {}) => write(() => takeSheetRest(campaignId, sheetId, { rest: key, ...body })),
    [write, campaignId, sheetId],
  );

  useEffect(() => {
    if (!enabled || !sheetId) return undefined;
    let stopped = false;
    const tick = async () => {
      if (document.visibilityState === "hidden") return;
      try {
        const answer = await fetchSheetResources(campaignId, sheetId, { sinceRev: revRef.current });
        if (!stopped && answer) onHot(answer);
      } catch (e) {
        // A 304 is "nothing moved". Not theirs to read any more, or gone: the
        // page is told, and nothing asks again (#1753). Anything else, the
        // next tick asks again.
        if (stopped || (e?.status !== 403 && e?.status !== 404)) return;
        stop();
        onGone?.();
      }
    };
    const timer = setInterval(tick, POLL_MS);
    const onVisible = () => {
      if (document.visibilityState === "visible") tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    const stop = () => {
      stopped = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
    return stop;
  }, [enabled, campaignId, sheetId, onHot, onGone]);

  return { apply, rest, busy, error, clearError: () => setError(null) };
}
