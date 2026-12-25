/**
 * useFill — Fill it in's state for the editor's facts (#1328, D327, D328).
 *
 * The rows themselves stay in the editor's draft (`draft.sidebarFields`);
 * this holds what is in flight and what to say about it. Every change to the
 * rows is a functional `setDraft`, so a roll that lands after the writer typed
 * something else puts nothing back.
 */

import { useCallback, useEffect, useState } from "react";
import { rollFill, saveFill } from "../../api/fill.js";
import { isLinkFact } from "../../wiki/fillData.js";
import {
  applyRolled,
  bundleOf,
  chooseExisting,
  chooseNew,
  discardRolled,
  dropped,
  filledMap,
  keptCount,
  knownLabels,
  rollError,
  saveBody,
} from "../../wiki/fillRows.js";

const norm = (s) => String(s ?? "").trim().toLowerCase();
const emptyLinks = (rows) => rows.filter((r) => !String(r.value ?? "").trim() && isLinkFact(r.label)).map((r) => r.label.trim());

/**
 * `valuesOnly`: a player suggesting a change to a page. A suggestion can't
 * carry new pages, so nothing here rolls or keeps one (#1717).
 */
export function useFill({ campaignId, draft, setDraft, draftRef, valuesOnly = false }) {
  const [busy, setBusy] = useState(null); // a row id, or "rest"
  const [error, setError] = useState(null);
  const [said, setSaid] = useState("");
  const [focus, ask] = useState(null); // {name: "<row id>:<what>" | "rest"}, a new object per request
  const setFocus = (name) => ask({ name });

  const rows = draft?.sidebarFields ?? [];
  const bundle = valuesOnly ? [] : bundleOf(rows);
  const kept = valuesOnly ? 0 : keptCount(rows);

  // Put the focus where the control that was pressed has gone.
  useEffect(() => {
    if (!focus) return;
    document.querySelector(`[data-fill="${focus.name}"]`)?.focus();
  }, [focus]);

  const mapRows = useCallback((fn) => setDraft((d) => ({ ...d, sidebarFields: fn(d.sidebarFields) })), [setDraft]);

  const announce = (facts) => {
    const parts = facts.map((f) => `${f.label}: ${f.kind === "page" ? (f.new?.title ?? "") : f.value}`);
    setSaid(parts.length ? `${parts.join("; ")}. Rolled, not saved yet` : "");
  };

  const roll = async (rowId) => {
    const current = draftRef.current;
    const row = current?.sidebarFields.find((r) => r.id === rowId);
    if (!row || busy) return;
    setBusy(rowId);
    setError(null);
    try {
      const others = current.sidebarFields.filter((r) => r.id !== rowId);
      const res = await rollFill(campaignId, {
        entryType: current.entryType,
        fact: row.label.trim(),
        filled: filledMap(others),
        known: knownLabels(others),
        title: current.title.trim() || null,
      });
      const fact = (res?.facts ?? []).find((f) => norm(f.label) === norm(row.label)) ?? res?.facts?.[0];
      if (!fact) return;
      if (draftRef.current?.entryType !== current.entryType) return;
      // Typed in, or removed, while the die was rolling: the writer's own stays.
      const now = draftRef.current.sidebarFields.find((r) => r.id === rowId);
      if (!now || now.value !== row.value || now.label !== row.label) return;
      mapRows((rs) => applyRolled(rs, fact, rowId));
      announce([fact]);
      setFocus(`${rowId}:again`);
    } catch (err) {
      setError(rollError(err));
    } finally {
      setBusy(null);
    }
  };

  const rollRest = async () => {
    const current = draftRef.current;
    if (!current || busy) return;
    setBusy("rest");
    setError(null);
    try {
      const res = await rollFill(campaignId, {
        entryType: current.entryType,
        fact: null,
        filled: filledMap(current.sidebarFields),
        known: [...knownLabels(current.sidebarFields), ...(valuesOnly ? emptyLinks(current.sidebarFields) : [])],
        title: current.title.trim() || null,
      });
      if (draftRef.current?.entryType !== current.entryType) return;
      const facts = (res?.facts ?? []).filter((f) => !valuesOnly || f.kind !== "page");
      mapRows((rs) =>
        facts.reduce((acc, f) => {
          // Only an empty row takes a roll: whatever the writer filled in since is left alone.
          const row = acc.find((r) => norm(r.label) === norm(f.label));
          return row && !String(row.value ?? "").trim() ? applyRolled(acc, f) : acc;
        }, rs),
      );
      announce(facts);
    } catch (err) {
      setError(rollError(err));
    } finally {
      setBusy(null);
    }
  };

  const edit = (rowId, fn, what) => {
    mapRows((rs) => rs.map((r) => (r.id === rowId ? fn(r) : r)));
    if (what) setFocus(`${rowId}:${what}`);
  };

  const pickExisting = (rowId, page) => {
    edit(rowId, (r) => chooseExisting(r, page), "have");
    setSaid(`${page.title}. Rolled, not saved yet`);
  };
  const useNew = (rowId) => edit(rowId, chooseNew, "again");
  const drop = (rowId) => edit(rowId, dropped);
  const keep = (rowId) => edit(rowId, chooseNew);
  const discard = () => {
    mapRows(discardRolled);
    setError(null);
    setFocus("rest");
  };

  // A name clash on Save (409): what the writer chooses for each page.
  const rollAgain = async (rowId) => {
    await roll(rowId);
    setFocus(`${rowId}:keep`);
  };
  const useTheOneYouHave = (rowId) => {
    const row = draftRef.current?.sidebarFields.find((r) => r.id === rowId);
    const clash = row?._fill?.clash;
    if (!clash?.existing_id) return;
    edit(rowId, (r) => chooseExisting(r, { id: clash.existing_id, title: clash.title }), "have");
  };

  /**
   * `POST .../fill/save`. Returns the answer, or `{clashed: true, page}` after
   * putting each clash on its row (`page` is the editor's own name, if it is
   * one of them). Any other failure is thrown for the caller's own wording.
   */
  const save = async ({ page, only }) => {
    const { body, keyRows } = saveBody({ rows: draftRef.current.sidebarFields, page, only });
    try {
      return await saveFill(campaignId, body);
    } catch (err) {
      const clashes = err?.status === 409 ? err.body?.clashes : null;
      if (!Array.isArray(clashes)) throw err;
      mapRows((rs) =>
        rs.map((r) => {
          const hit = clashes.find((c) => keyRows[c.key] === r.id);
          return hit ? { ...r, _fill: { ...r._fill, clash: { title: hit.title, existing_id: hit.existing_id ?? null } } } : r;
        }),
      );
      return { clashed: true, page: clashes.find((c) => c.key === "page") ?? null };
    }
  };

  return {
    busy,
    error,
    said,
    setError,
    setSaid,
    bundle,
    kept,
    roll,
    rollRest,
    pickExisting,
    useNew,
    drop,
    keep,
    discard,
    rollAgain,
    useTheOneYouHave,
    save,
  };
}
