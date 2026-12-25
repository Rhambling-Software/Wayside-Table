/**
 * Add to the sheet, from the loaded content (lane 11 PR 11, #737; IS-401,
 * IS-409; the drawing's "Add to the sheet" still). The search, the results
 * with their kind, the entry's card beside them — damage, traits, category,
 * bulk, price, and where it is from with its licence — then the row's own
 * quantity and where it is, and "Add the longsword".
 *
 * The rules records are route #12's (the campaign's system, the packs this
 * campaign may use); adding is route #6, a save with a version of its own. The
 * sheet on screen becomes the server's answer, with anything still being
 * typed kept.
 */

import { useId, useState } from "react";
import { Button, Chip, InlineError, KV, Modal, Picker } from "../../ui/index.js";
import { addSheetEntry, fetchSheetPicker } from "../../api/sheets.js";
import { ADD_TO_THE_SHEET } from "../../vocabulary.js";
import { ValueControl } from "./EditFields.jsx";
import { FitControls, FitPager, useFitSearch } from "./fitFilters.jsx";
import { hotColumns } from "./hot.js";
import { bulkText, capitalise, plain, traitText } from "./model.js";

const SEARCH_WAIT = 250;

const damageText = (d) => {
  if (!d || typeof d !== "object") return typeof d === "string" ? d : null;
  const dice = typeof d.dice === "number" && d.die ? `${d.dice}${d.die}` : (d.dice ?? "");
  return [dice, d.type].filter(Boolean).join(" ") || null;
};

const priceText = (f) => {
  if (typeof f.price === "string") return f.price;
  if (f.price && typeof f.price === "object") {
    const parts = ["pp", "gp", "sp", "cp"].filter((d) => typeof f.price[d] === "number" && f.price[d] > 0).map((d) => `${plain(f.price[d])} ${d}`);
    if (parts.length) return parts.join(", ");
  }
  if (typeof f.price === "number") return `${plain(f.price)} gp`;
  if (typeof f.cost_cp === "number") {
    const cp = f.cost_cp;
    if (cp % 100 === 0) return `${plain(cp / 100)} gp`;
    if (cp % 10 === 0) return `${plain(cp / 10)} sp`;
    return `${plain(cp)} cp`;
  }
  return null;
};

/** The entry's numbers as a card prints them: `[[term, text]]`, only what it has. */
export function cardLines(result) {
  const f = result.fields ?? {};
  const weapon = f.weapon ?? {};
  const armor = f.armor ?? {};
  const traits = [...(result.traits ?? []), ...(weapon.traits ?? []), ...(weapon.properties ?? [])];
  const category = [weapon.category ?? armor.category, f.group ?? weapon.group, f.category]
    .filter(Boolean)
    .map((c) => String(c).replace(/_/g, " "));
  const lines = [
    ["Level", typeof result.level === "number" && result.kind !== "item" ? plain(result.level) : null],
    ["Damage", damageText(weapon.damage ?? f.damage)],
    ["Traits", traits.length ? [...new Set(traits)].map(traitText).join(", ") : null],
    ["Category", category.length ? capitalise([...new Set(category)].join(" · ")) : null],
    ["AC", typeof armor.ac_bonus === "number" ? `+${plain(armor.ac_bonus)}` : typeof armor.base_ac === "number" ? plain(armor.base_ac) : null],
    ["Bulk", f.bulk !== undefined && f.bulk !== null ? bulkText(f.bulk) : null],
    ["Weight", typeof f.weight_lb === "number" ? `${plain(f.weight_lb)} lb` : null],
    ["Price", priceText(f)],
  ];
  const licence = result.source?.licence;
  const licenceName = licence?.name ?? (licence?.id ? String(licence.id).toUpperCase() : null);
  const from = [result.source?.pack_name, licenceName].filter(Boolean).join(", ");
  if (from) lines.push(["From", from]);
  return lines.filter(([, v]) => v !== null && v !== undefined && v !== "");
}

function EntryCard({ result }) {
  return (
    <>
      <h4>
        {result.name} <Chip>{capitalise(result.kind)}</Chip>
      </h4>
      <KV rows={cardLines(result)} />
      {result.summary ? <p className="rem cs__cardsum">{result.summary}</p> : null}
    </>
  );
}

/** The row's own fields a person sets when adding (quantity, where), from the definition. */
function rowFieldsFor(definition, kind) {
  const row = definition?.entries?.[kind]?.row ?? {};
  const hot = new Set(Object.values(hotColumns(definition)).flatMap((s) => [...s]));
  return Object.entries(row).filter(([k, spec]) => !hot.has(k) && ["int", "enum"].includes(spec?.type) && (k === "qty" || spec.type === "enum"));
}

export function AddFromContent({ campaignId, sheetId, definition, field = null, filter = null, onAdded, onBeforeAdd, onClose }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [selected, setSelected] = useState(null);
  const [values, setValues] = useState({});
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState(null);
  const formId = useId();

  const searchKey = JSON.stringify({ q: query.trim(), kind, field, extra: filter?.params ?? {} });
  const fit = useFitSearch({
    extraKey: searchKey,
    wait: query ? SEARCH_WAIT : 0,
    ask: (fitParams, options) => {
      const { q, kind: k, field: f, extra } = JSON.parse(searchKey);
      return fetchSheetPicker(campaignId, sheetId, { q, kind: k, field: f, ...extra, limit: 20, ...fitParams }, options);
    },
  });
  const found = {
    key: fit.loaded ? searchKey : null,
    accepts: fit.resp?.accepts ?? [],
    results: fit.list,
    error: fit.error ? (fit.error.message ?? "The search didn’t answer.") : null,
  };

  const results = found.results.map((r) => ({ ...r, id: r.entry_id, note: r.eligible === false && r.why ? r.why : (r.source?.pack_name ?? undefined), muted: r.eligible === false, kind: capitalise(r.kind), rawKind: r.kind }));
  const chosen = found.results.find((r) => r.entry_id === selected) ?? null;
  const kinds = found.accepts.length > 1 ? [{ value: "", label: "Any" }, ...found.accepts.map((k) => ({ value: k, label: capitalise(k) }))] : null;
  const rowFields = chosen ? rowFieldsFor(definition, chosen.kind) : [];

  const add = async () => {
    if (!chosen) return;
    setBusy(true);
    setRefused(null);
    try {
      await onBeforeAdd?.();
      const fields = {};
      for (const [k] of rowFields) if (values[k] !== undefined && values[k] !== null && values[k] !== "") fields[k] = values[k];
      const sheet = await addSheetEntry(campaignId, sheetId, {
        ...(field ? { field } : {}),
        ref: { entry_id: chosen.entry_id },
        ...(Object.keys(fields).length ? { fields } : {}),
      });
      onAdded(sheet);
      onClose();
    } catch (e) {
      setRefused(e?.body?.errors?.[0]?.message ? `${e.message} ${capitalise(e.body.errors[0].message)}.` : (e?.message ?? "Wayside Table couldn’t add it. Try again."));
    } finally {
      setBusy(false);
    }
  };

  const footer = chosen ? (
    <div className="cs__addfoot" id={formId}>
      {rowFields.length > 0 && (
        <div className="form__two">
          {rowFields.map(([k, spec]) => {
            const label = k === "qty" ? "Quantity" : (spec.label ?? capitalise(k));
            const value = values[k] ?? spec.default ?? (k === "qty" ? 1 : null);
            const id = `${formId}-${k}`;
            return (
              <div key={k} className="form__row">
                <label className="form__lab" htmlFor={id}>
                  {label}
                </label>
                <ValueControl
                  id={id}
                  spec={spec}
                  path={k}
                  value={value}
                  label={label}
                  onChange={(v) => setValues((was) => ({ ...was, [k]: v }))}
                />
              </div>
            );
          })}
        </div>
      )}
      {refused && <InlineError>{refused}</InlineError>}
    </div>
  ) : null;

  return (
    <Modal
      open
      onClose={onClose}
      title={ADD_TO_THE_SHEET}
      className="cs__addmodal"
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" busy={busy} why={chosen ? (chosen.eligible === false ? (chosen.why ?? "This one can’t be added.") : undefined) : "Choose one from the list first."} onClick={add}>
            {chosen ? `Add the ${chosen.name.toLowerCase()}` : "Add it"}
          </Button>
        </>
      }
    >
      {filter?.none && found.key !== null && !found.error && !found.results.length && !query.trim() && <p className="faint">{filter.none}</p>}
      <FitControls fit={fit} title={kind || (found.accepts.length === 1 ? found.accepts[0] : "")} />
      <Picker
        label="Search the loaded content"
        pending={!fit.loaded}
        query={query}
        onQuery={(q) => setQuery(q)}
        kinds={kinds}
        kind={kind}
        onKind={(k) => {
          setKind(k);
          setSelected(null);
        }}
        results={results}
        selected={selected}
        onSelect={(id) => {
          setSelected(id);
          setValues({});
          setRefused(null);
        }}
        renderCard={(r) => <EntryCard result={found.results.find((x) => x.entry_id === r.id) ?? r} />}
        footer={footer}
      />
      <FitPager fit={fit} />
      {found.error && <InlineError>{found.error}</InlineError>}
    </Modal>
  );
}
