/**
 * The scene bar (TB-015, TB-016, IS-319, IS-320; the drawing's `sceneBar`).
 *
 * Scenes are the campaign's now (D33), so the bar lists every live scene —
 * an empty one included, made in prep for later tonight, and dashed rather
 * than greyed because it is waiting to be filled, not unavailable (IS-319).
 * "Everything" first; "Unfiled" only while some card is in no scene. Picking
 * one filters the board and never moves a card (IS-320).
 *
 * The counts are tonight's cards, counted from the shelf on screen, so filing
 * a card moves its count at once. There is no bar until the campaign has a
 * scene: a card's menu is where the first one is made.
 *
 * "Scenes…" (rename, delete with undo, IS-318) is the next PR's, with the
 * canvas; it is not drawn until it works (D36).
 */

import { cx } from "../../ui/index.js";

export const EVERYTHING = null;
export const UNFILED = "unfiled";

export function matchesScene(card, active, liveIds) {
  if (active === EVERYTHING) return true;
  const filed = card.scene_id && liveIds.has(card.scene_id) ? card.scene_id : null;
  if (active === UNFILED) return !filed;
  return filed === active;
}

export function SceneBar({ scenes, cards, active, onPick }) {
  if (!scenes.length) return null;
  const liveIds = new Set(scenes.map((s) => s.id));
  const count = (id) => cards.filter((c) => c.scene_id === id).length;
  const unfiled = cards.filter((c) => !c.scene_id || !liveIds.has(c.scene_id)).length;

  const chip = (key, label, n, empty = false) => (
    <button
      key={key ?? "everything"}
      type="button"
      role="tab"
      aria-selected={active === key}
      className={cx("sb__chip", empty && "sb__chip--empty")}
      onClick={() => onPick(key)}
    >
      {label} <span className="sb__n">{empty ? "empty" : n}</span>
    </button>
  );

  return (
    <div className="sb" role="tablist" aria-label="Scenes">
      {chip(EVERYTHING, "Everything", cards.length)}
      {scenes.map((s) => {
        const n = count(s.id);
        return chip(s.id, s.name, n, n === 0);
      })}
      {unfiled > 0 && chip(UNFILED, "Unfiled", unfiled)}
    </div>
  );
}
