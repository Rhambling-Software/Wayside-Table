/**
 * What a card says, by what it is (TB-087 to TB-097; the drawing's
 * `CARD_FORMATS`, lane 4's page).
 *
 * Each generator's output keeps its shape on the card: a rumour list stays a
 * list with its truth in a word as well as a colour, a random table stays
 * rolls and results, loot keeps how many and what it is worth, read-aloud
 * keeps its one-liner above the paragraph. A generated NPC gets the glance
 * face — a lead, the facts, a voice cue, and **no secret** until the card is
 * opened (TB-026, TB-095). A wiki card shows the page's summary and, when the
 * page has a sheet, its block (`Block`, lane 11 PR 12, IS-422) with the hit
 * points and conditions changed from the card (`CardHot`); a rules card keeps
 * its own (D207). An old stat envelope still reads as a list. Anything the
 * formatter does not know falls back to the flat text (TB-097), so a new
 * tool still shows something.
 *
 * `open` is the card's Show more; `hasMore` says whether there is anything
 * more to show.
 */

import { Icon } from "../../ui/index.js";
import { npcGlance } from "../../components/generationPreview.js";
import { statsOf, textOf } from "./cardKinds.js";
import { Block, isBlock } from "../sheet/Block.jsx";
import { CardHot } from "./CardHot.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { plainWikiText } from "../../wiki/plainWikiText.js";

/** A text longer than this is clamped on the glance, with Show more. */
const LONG = 160;
/** How many stat lines the glance keeps before Show more. */
const GLANCE_STATS = 3;
/** A read-aloud paragraph longer than this is three lines on the glance. */
const READ_GLANCE = 120;

const str = (v) => (typeof v === "string" ? v.trim() : v == null ? "" : String(v));

function statValue(v) {
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return str(v);
}

const humanKey = (key) => {
  const s = String(key).replace(/_/g, " ");
  return s.length <= 3 ? s.toUpperCase() : s.charAt(0).toUpperCase() + s.slice(1);
};

/** The shape a card's content has, or null for the flat-text fallback. */
function shapeOf(card) {
  const s = card?.snapshot ?? {};
  if (s.kind === "lore") return "lore";
  if (s.kind === "rule") return "rule";
  if (s.kind === "note") return "note";
  if (s.kind !== "generation") return null;
  const o = s.output && typeof s.output === "object" ? s.output : {};
  if (npcGlance(o)) return "npc";
  if (Array.isArray(o.rumors)) return "rumours";
  if (Array.isArray(o.entries)) return "table";
  if (Array.isArray(o.items)) return "loot";
  if (Array.isArray(o.cues)) return "cues";
  if (o.strong_start || o.scenes || o.secrets_and_clues || o.npcs || o.loose_ends) return "prep";
  if (o.one_liner || o.paragraph) return "read";
  if (o.flavor) return "flavour";
  return null;
}

function prepParts(o) {
  const parts = [];
  if (o.strong_start) parts.push(["Strong start", str(o.strong_start)]);
  if (o.scenes?.length) parts.push(["Scenes", o.scenes.map((x, i) => `${i + 1} ${str(x)}`).join(" · ")]);
  if (o.secrets_and_clues?.length) parts.push(["Secrets", o.secrets_and_clues.map(str).join(" · ")]);
  if (o.npcs?.length) {
    parts.push([
      "NPCs",
      o.npcs.map((n) => (typeof n === "string" ? n : `${str(n?.name)}${n?.note ? ` (${str(n.note)})` : ""}`)).join(" · "),
    ]);
  }
  if (o.loose_ends?.length) parts.push(["Loose ends", o.loose_ends.map(str).join(" · ")]);
  return parts;
}

/** A block card's Show more: its summary, or any line past the level and traits. */
const blockHasMore = (s) =>
  Boolean((s.summary || "").trim()) || (s.stats.block ?? []).some((l) => l.type !== "heading" && l.type !== "traits");

/** Whether Show more would show anything the glance does not. */
export function hasMore(card) {
  const shape = shapeOf(card);
  const s = card?.snapshot ?? {};
  const o = s.output ?? {};
  switch (shape) {
    case "npc": {
      const g = npcGlance(o);
      return Boolean(g?.secret || o.occupation || o.want);
    }
    case "prep":
      return prepParts(o).length > 2;
    case "read":
      return str(o.paragraph).length > READ_GLANCE;
    case "lore":
    case "rule":
      if (isBlock(s.stats)) return blockHasMore(s);
      return (s.summary || "").length > LONG || statsOf(card).length > GLANCE_STATS || Boolean(s.traits?.length);
    case "note":
      return (s.summary || "").length > LONG;
    case null:
      return textOf(card).length > LONG;
    default:
      return false;
  }
}

function Stats({ card, label, glance }) {
  const rows = statsOf(card);
  if (!rows.length) return null;
  const entryType = card.snapshot?.entry_type ?? card.snapshot?.entry_kind;
  const name = (k) => (label ? label(entryType, k) : null) ?? humanKey(k);
  if (glance) {
    return (
      <p className="tc__line">
        {rows
          .slice(0, GLANCE_STATS)
          .map(([k, v]) => `${name(k)} ${statValue(v)}`)
          .join(" · ")}
      </p>
    );
  }
  return (
    <dl className="fc__stats" aria-label="Stat block">
      {rows.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <dt>{name(k)}</dt>
          <dd>{statValue(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function Line({ text, open, links }) {
  if (!text) return null;
  const clamp = !open && plainWikiText(text).length > LONG;
  return (
    <p className={clamp ? "tc__line tc__line--clamp" : "tc__line"}>
      <RecapText text={text} links={links} />
    </p>
  );
}

/**
 * @param card       the shelf card
 * @param open       Show more is on
 * @param stage      drawn on the stage: everything, except that an NPC keeps
 *                   the glance face — the stage is the screen the table can
 *                   see over the GM's shoulder, and its secret is Show more's
 * @param statLabel  (entryType, key) → the game system's label for a stat, or null
 */
export function CardFace({ card, open: asked = false, stage = false, statLabel }) {
  const s = card?.snapshot ?? {};
  const o = s.output && typeof s.output === "object" ? s.output : {};
  const shape = shapeOf(card);
  const open = asked || (stage && shape !== "npc");

  switch (shape) {
    case "npc": {
      const g = npcGlance(o);
      if (!open) {
        return (
          <>
            {g.lead && <p className="tc__lead">{g.lead}</p>}
            {g.facts.filter((f) => f !== o.pronouns).length > 0 && (
              <ul className="tc__facts">
                {g.facts
                  .filter((f) => f !== o.pronouns)
                  .map((f) => (
                    <li key={f}>{f}</li>
                  ))}
              </ul>
            )}
            {g.cue && (
              <p className="tc__voice">
                <Icon name="discussions" /> {g.cue}
              </p>
            )}
          </>
        );
      }
      return (
        <div className="fc__body">
          {(o.pronouns || o.occupation) && (
            <p>
              {o.pronouns && <b>{o.pronouns}</b>}
              {o.pronouns && o.occupation && " · "}
              {o.occupation}
            </p>
          )}
          {o.want && (
            <p>
              <b>Wants</b> {o.want}
            </p>
          )}
          {o.secret && (
            <p className="fc__secret">
              <b>Secret</b> {o.secret}
            </p>
          )}
          {o.look && (
            <p>
              <b>Looks</b> {o.look}
            </p>
          )}
          {o.voice_cue && (
            <p>
              <b>Voice</b> {o.voice_cue}
            </p>
          )}
        </div>
      );
    }
    case "rumours":
      return (
        <ul className="fc__list">
          {o.rumors.map((r, i) => {
            const text = typeof r === "string" ? r : str(r?.text);
            const truth = typeof r === "object" && r?.truth ? String(r.truth).toLowerCase() : null;
            return (
              <li key={i}>
                {text}
                {truth && <span className={`truth truth--${truth.replace(/[^a-z]/g, "")}`}>{truth}</span>}
              </li>
            );
          })}
        </ul>
      );
    case "table":
      return (
        <table className="fc__tbl">
          <tbody>
            {o.entries.map((e, i) => (
              <tr key={i}>
                <td>{str(e?.roll) || i + 1}</td>
                <td>{typeof e === "string" ? e : str(e?.text)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      );
    case "loot":
      return (
        <>
          {o.flavor && <p className="fc__flavour">{o.flavor}</p>}
          <ul className="fc__list">
            {o.items.map((it, i) => {
              const value = it?.est_value ? `${it.est_value}${it.currency ? ` ${it.currency}` : ""}` : null;
              return (
                <li key={i}>
                  {str(it?.name)}
                  {it?.qty ? ` × ${it.qty}` : ""}
                  {value && <span className="faint"> · {value}</span>}
                </li>
              );
            })}
          </ul>
        </>
      );
    case "cues":
      return (
        <ul className="fc__list">
          {o.cues.map((c, i) => (
            <li key={i}>{str(c)}</li>
          ))}
        </ul>
      );
    case "prep": {
      const parts = prepParts(o);
      return (
        <div className="fc__body">
          {(open ? parts : parts.slice(0, 2)).map(([label, text]) => (
            <p key={label}>
              <b>{label}</b> {text}
            </p>
          ))}
        </div>
      );
    }
    case "read":
      return (
        <>
          {o.one_liner && <p className="fc__flavour">{o.one_liner}</p>}
          {o.paragraph && (
            <p className={!open && str(o.paragraph).length > READ_GLANCE ? "fc__read fc__read--clamp" : "fc__read"}>
              {o.paragraph}
            </p>
          )}
        </>
      );
    case "flavour":
      return <p className="fc__flavour">{o.flavor}</p>;
    case "lore":
      if (isBlock(s.stats)) {
        // The card is the GM's side of the table. Its title is the name, so the
        // face is the level and traits on one wrapped row, then the hit points
        // and conditions (what the GM presses all evening); behind Show more,
        // the summary and every other line, marked for who reads it.
        return (
          <>
            <Block stats={s.stats} gm compact title={s.title} part="glance" />
            <CardHot card={card} readOnly={stage} />
            {open && <Line text={s.summary} links={card?.links} open />}
            {open && <Block stats={s.stats} gm compact title={s.title} part="rest" />}
          </>
        );
      }
      return (
        <>
          <Stats card={card} label={statLabel} glance={!open} />
          <Line text={s.summary} links={card?.links} open={open} />
        </>
      );
    case "rule":
      return (
        <>
          <Line text={s.summary} links={card?.links} open={open} />
          {open && s.traits?.length > 0 && <p className="tc__line">{s.traits.join(" · ")}</p>}
          <Stats card={card} label={statLabel} glance={!open} />
          <CardHot card={card} readOnly={stage} />
        </>
      );
    case "note":
      return <Line text={s.summary} links={card?.links} open={open} />;
    default:
      return <Line text={textOf(card)} open={open} />;
  }
}
