/**
 * A Pathfinder action's cost, drawn the way the sheet prints it and its legend
 * says it ("◆ one action · ◆◆ two actions · ◆◆◆ three actions · ◇ free action
 * · ↺ reaction"), named for a screen reader. The sheet page's `Cost` and the
 * block's lines (whose server text carries the same glyphs) share it (lane 11
 * PR 12), so a cost is never a bare word or number.
 */

import { capitalise } from "./model.js";

/** The glyph and its words, by the stored cost: a word, or a number of actions. */
export const COST = {
  one: ["◆", "one action"],
  two: ["◆◆", "two actions"],
  three: ["◆◆◆", "three actions"],
  free: ["◇", "free action"],
  reaction: ["↺", "reaction"],
  0: ["◇", "free action"],
  1: ["◆", "one action"],
  2: ["◆◆", "two actions"],
  3: ["◆◆◆", "three actions"],
};

const BY_GLYPH = Object.fromEntries(Object.values(COST).map(([glyph, words]) => [glyph, words]));
const GLYPHS = /(◆◆◆|◆◆|◆|◇|↺)/;

/** An action's cost: the glyph a Pathfinder sheet prints, named for a screen reader. */
export function Cost({ cost }) {
  if (cost === null || cost === undefined || cost === "") return null;
  const known = COST[typeof cost === "string" ? cost.trim().toLowerCase() : cost];
  if (!known) return <span>{capitalise(String(cost).replace(/_/g, " "))}</span>;
  return (
    <span role="img" aria-label={known[1]} title={known[1]}>
      {known[0]}
    </span>
  );
}

/** A line of block text with each cost glyph in it named: `["Whisper", <◆>, " Odile turns…"]`. */
export function withCosts(text) {
  if (typeof text !== "string" || !GLYPHS.test(text)) return text;
  return text.split(GLYPHS).map((part, i) => {
    const words = BY_GLYPH[part];
    return words ? (
      // eslint-disable-next-line react/no-array-index-key
      <span key={i} role="img" aria-label={words} title={words}>
        {part}
      </span>
    ) : (
      part
    );
  });
}
