/**
 * Hit points and conditions on a table card (lane 11 PR 12, #737; IS-414,
 * IS-422, D207; the drawing's "Find, with the block in the preview": "HP 44 /
 * 58 −5 −1 +", "Frightened 1", "+ Condition").
 *
 * The controls are the sheet's own (PR 11): `ui/Resource` for the hit points
 * and `Conditions` from the sheet's hot half, fed a small stand-in for the
 * sheet model. Each press is a hot write — no version, no dice (D85):
 *
 * - a **wiki card** whose page has a sheet writes to that sheet (route #7):
 *   the page's hit points are the creature's, wherever it is drawn;
 * - a **rules card** keeps its own (route #19, D207): a monster from the rules
 *   has no page, so the fight's damage lives on this card, this session.
 *
 * The GM's table gives the card its hand through `TableHotContext`; without
 * one (the stage, a test) the hit points are read, not pressed.
 */

import { createContext, useContext, useEffect, useState } from "react";
import { InlineError, Resource } from "../../ui/index.js";
import { fetchCampaignSheetDefinitions, fetchSheetDefinition, postSheetResources } from "../../api/sheets.js";
import { postShelfCardResources } from "../../api/shelf.js";
import { Conditions } from "../sheet/Hot.jsx";
import { stepsFor } from "../sheet/hot.js";
import { isBlock } from "../sheet/Block.jsx";

/** `{campaignId, sessionId, onCardResources(cardId, resources)}` — the GM's table. */
export const TableHotContext = createContext(null);

const HP_KEYS = ["hp.max", "hit_points", "hp"];

/** A rules card's maximum hit points, from the record's stats (the server's `rule_hp_max`). */
export function ruleHpMax(snapshot) {
  const values = snapshot?.stats?.values ?? {};
  for (const key of HP_KEYS) {
    let v = values[key];
    if (v && typeof v === "object") v = v.max;
    if (typeof v === "number" && v > 0) return Math.trunc(v);
  }
  return null;
}

/** `[{slug, name, value, until}]` → the hot half's `{slug: {value, until, ref: {name}}}`. */
function conditionMap(list) {
  const out = {};
  for (const c of list ?? []) out[c.slug] = { value: c.value ?? null, until: c.until, ref: { name: c.name } };
  return out;
}

/** What the card shows now: `{hp: {current, max, temp} | null, conditions: {slug: …}}`. */
function hotOf(card) {
  const s = card?.snapshot ?? {};
  if (s.kind === "lore" && isBlock(s.stats)) {
    const hot = s.stats.hot ?? {};
    return {
      hp: hot.hp ? { current: hot.hp.current ?? hot.hp.max, max: hot.hp.max, temp: hot.hp.temp ?? 0 } : null,
      conditions: conditionMap(hot.conditions),
    };
  }
  if (s.kind === "rule") {
    const max = ruleHpMax(s);
    const res = card.resources ?? {};
    return {
      hp: max ? { current: res.hp?.current ?? max, max, temp: res.hp?.temp ?? 0 } : null,
      conditions: res.conditions ?? {},
    };
  }
  return null;
}

/** The definition whose conditions the Add a condition list offers. */
function useDefinition(campaignId, definitionId, wanted) {
  const [doc, setDoc] = useState(null);
  useEffect(() => {
    if (!wanted || !campaignId) return undefined;
    let live = true;
    const id = definitionId
      ? Promise.resolve(definitionId)
      : fetchCampaignSheetDefinitions(campaignId).then((d) => d?.creature?.id ?? null);
    id.then((found) => (found ? fetchSheetDefinition(found) : null))
      .then((d) => live && d && setDoc(d.definition ?? null))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [campaignId, definitionId, wanted]);
  return doc;
}

/**
 * @param card      the shelf card (or a preview's `{snapshot}`)
 * @param readOnly  drawn, not pressed (the stage)
 */
export function CardHot({ card, readOnly = false }) {
  const table = useContext(TableHotContext);
  const s = card?.snapshot ?? {};
  const base = hotOf(card);
  const [kept, setKept] = useState({ stamp: null, hot: null });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [adding, setAdding] = useState(false);

  // What the last write answered, until a fresh read of the card (the
  // table's refresh) is the truth again.
  const stamp = `${s.stats?.computed_at ?? ""}|${JSON.stringify(card?.resources ?? null)}`;
  const mine = kept.stamp === stamp ? kept.hot : null;
  const setMine = (hot) => setKept({ stamp, hot });

  const isLore = s.kind === "lore";
  const sheetId = isLore ? s.stats?.sheet_id : null;
  const canWrite = Boolean(table && !readOnly && (isLore ? sheetId : s.kind === "rule" && card?.id));
  const definition = useDefinition(table?.campaignId, isLore ? s.stats?.definition_id : null, canWrite && adding);

  if (!base) return null;
  const shown = mine ?? base;
  if (!shown.hp && !Object.keys(shown.conditions ?? {}).length && !canWrite) return null;

  const apply = async (ops) => {
    setBusy(true);
    setError(null);
    try {
      if (isLore) {
        const answer = await postSheetResources(table.campaignId, sheetId, ops);
        const max = answer.values?.["hp.max"] ?? shown.hp?.max;
        const raw = answer.resources?.hp;
        const hp = shown.hp
          ? { current: (raw && typeof raw === "object" ? raw.current : raw) ?? max, max, temp: raw?.temp ?? 0 }
          : null;
        setMine({ hp, conditions: answer.resources?.conditions ?? {} });
        return answer;
      }
      const answer = await postShelfCardResources(table.sessionId, card.id, ops);
      const res = answer.resources ?? {};
      const max = answer.hp_max ?? shown.hp?.max;
      setMine({
        hp: max ? { current: res.hp?.current ?? max, max, temp: res.hp?.temp ?? 0 } : null,
        conditions: res.conditions ?? {},
      });
      table.onCardResources?.(card.id, answer.resources);
      return answer;
    } catch (e) {
      setError(e?.message || "That didn’t reach Wayside Table. Try again.");
      return null;
    } finally {
      setBusy(false);
    }
  };

  // The sheet's Conditions, over a stand-in for its model: the conditions, the
  // definition that names them, and the sheet it may search the content of.
  const model = {
    resources: { conditions: shown.conditions ?? {} },
    definition,
    sheet: { campaign_id: table?.campaignId, id: sheetId, access: { can_edit: Boolean(sheetId) } },
  };
  const hand = canWrite
    ? {
        apply: async (ops) => {
          // The Add a condition dialog asks for the definition's list only once opened.
          setAdding(true);
          return apply(ops);
        },
        busy,
        error,
        isLocked: () => false,
      }
    : null;

  return (
    <div className="card-hot" onFocusCapture={() => canWrite && setAdding(true)}>
      {shown.hp && (
        <div className="card-hot__hp">
          <span className="rem">HP</span>
          <Resource
            current={shown.hp.current}
            max={shown.hp.max}
            label="HP"
            steps={stepsFor(shown.hp.max)}
            busy={busy}
            onChange={canWrite ? (_next, step) => apply([{ path: "hp", op: "add", value: step }]) : undefined}
            onFull={canWrite ? (full) => apply([{ path: "hp", op: "set", value: full }]) : undefined}
          />
          {shown.hp.temp > 0 && <span className="rem">temp {shown.hp.temp}</span>}
        </div>
      )}
      <Conditions model={model} hot={hand} />
      {error && <InlineError>{error}</InlineError>}
    </div>
  );
}
