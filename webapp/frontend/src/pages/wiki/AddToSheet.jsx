/**
 * "Add to a sheet ▾" on an open rules result (WIKI-15, IS-433; lane 11 PR 14,
 * #737; D79). The drawing's "A rules result: Add to a sheet" (lane9.html).
 *
 * The menu lists the characters and blocks the reader may edit that have a
 * list taking this kind of record (route #13) — a player's own character, a
 * GM's every sheet — and choosing one appends the record with its provenance
 * (route #6), exactly as the sheet's own "Add from the loaded content" does.
 * A sheet with two lists that take it (Feats and Class features) offers each.
 * A reader with nothing to edit gets no menu at all (the row's state).
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Button, Icon, InlineError, Menu, MenuGroup, MenuItem } from "../../ui/index.js";
import { addSheetEntry, fetchEditableSheets } from "../../api/sheets.js";
import { ADD_TO_A_SHEET, OPEN_THE_SHEET } from "../../vocabulary.js";

/** One menu line per (sheet, list): the list named only when a sheet has several. */
function choicesOf(sheets) {
  return sheets.flatMap((s) =>
    (s.fields ?? []).map((f) => ({
      key: `${s.sheet_id}:${f.path}`,
      sheet: s,
      field: f,
      label: s.fields.length > 1 ? `${s.title} · ${f.label}` : s.title,
    })),
  );
}

export function AddToSheet({ campaignId, entry }) {
  const [sheets, setSheets] = useState(null);
  const [open, setOpen] = useState(false);
  const [state, setState] = useState({ busy: null, done: null, failed: null });

  useEffect(() => {
    const ctrl = new AbortController();
    fetchEditableSheets(campaignId, entry.kind, { signal: ctrl.signal })
      .then((list) => setSheets(Array.isArray(list) ? list : []))
      // A menu that could not be read is left out rather than shouted about:
      // the entry is still here to read, and nothing was lost.
      .catch((err) => {
        if (err?.name !== "AbortError") setSheets([]);
      });
    return () => ctrl.abort();
  }, [campaignId, entry.kind]);

  const choices = choicesOf(sheets ?? []);
  if (choices.length === 0) return null;

  const add = async (choice) => {
    setState({ busy: choice.key, done: null, failed: null });
    try {
      await addSheetEntry(campaignId, choice.sheet.sheet_id, { field: choice.field.path, ref: { entry_id: entry.id } });
      setState({ busy: null, done: choice, failed: null });
    } catch (err) {
      setState({ busy: null, done: null, failed: { choice, why: err?.message } });
    }
  };

  const { done, failed } = state;
  return (
    <div className="rule-open__add">
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => setOpen(false)}
        label={ADD_TO_A_SHEET}
        align="left"
        trigger={({ ref, props }) => (
          <Button ref={ref} {...props} size="sm" variant="primary" busy={Boolean(state.busy)}>
            {ADD_TO_A_SHEET} <span aria-hidden="true">▾</span>
          </Button>
        )}
      >
        <MenuGroup last>
          {choices.map((c) => (
            <MenuItem key={c.key} onSelect={() => add(c)}>
              {c.label}
              {c.sheet.entity_kind === "creature" && <span className="faint">&nbsp;· block</span>}
            </MenuItem>
          ))}
        </MenuGroup>
      </Menu>
      {done && (
        <span className="rule-open__added" role="status">
          <Icon name="good" /> {entry.name} is on {done.sheet.title}’s {done.sheet.entity_kind === "creature" ? "block" : "sheet"}.{" "}
          <Link to={`/campaigns/${campaignId}/wiki/${done.sheet.lore_entry_id}/sheet`}>{OPEN_THE_SHEET}</Link>
        </span>
      )}
      {failed && (
        <InlineError onRetry={() => add(failed.choice)}>
          {failed.why ? `Not added: ${failed.why.replace(/\.?\s*$/, ".")}` : `Wayside Table couldn’t add it to ${failed.choice.sheet.title}.`}
        </InlineError>
      )}
    </div>
  );
}
