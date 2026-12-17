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
 * a card moves its count at once. **Scenes…** at the end opens the campaign's
 * scenes — make, rename, reorder, delete with Undo (IS-318) — and is there
 * even before the first scene exists, since that is where one is made in
 * prep; the chips come with the first scene.
 *
 * A scene paired with a Foundry map carries the map mark (#689, D383).
 */

import { Button, Icon, cx } from "../../ui/index.js";

export const EVERYTHING = null;
export const UNFILED = "unfiled";

export function matchesScene(card, active, liveIds) {
  if (active === EVERYTHING) return true;
  const filed = card.scene_id && liveIds.has(card.scene_id) ? card.scene_id : null;
  if (active === UNFILED) return !filed;
  return filed === active;
}

/**
 * Where a card added now is filed (D130): into the scene being shown, or into
 * none when that is Everything or Unfiled. The one rule for every way a card
 * is added at the table — a note written, and Find's "Add to the shelf".
 */
export function sceneToAddInto(active) {
  return active !== EVERYTHING && active !== UNFILED ? active : null;
}

/** Tonight's cards in each live scene, by id. */
export function sceneCounts(scenes, cards) {
  const counts = new Map(scenes.map((s) => [s.id, 0]));
  for (const c of cards) if (counts.has(c.scene_id)) counts.set(c.scene_id, counts.get(c.scene_id) + 1);
  return counts;
}

export function SceneBar({ scenes, cards, active, onPick, onManage }) {
  const liveIds = new Set(scenes.map((s) => s.id));
  const counts = sceneCounts(scenes, cards);
  const unfiled = cards.filter((c) => !c.scene_id || !liveIds.has(c.scene_id)).length;

  const chip = (key, label, n, empty = false, mapped = false) => (
    <button
      key={key ?? "everything"}
      type="button"
      role="tab"
      aria-selected={active === key}
      className={cx("sb__chip", empty && "sb__chip--empty")}
      onClick={() => onPick(key)}
    >
      {mapped && (
        <span className="sb__map" title="Paired with a Foundry map">
          <Icon name="map" />
        </span>
      )}
      {label} <span className="sb__n">{empty ? "empty" : n}</span>
    </button>
  );

  return (
    <div className="sb">
      {scenes.length > 0 && (
        <div className="sb__chips" role="tablist" aria-label="Scenes">
          {chip(EVERYTHING, "Everything", cards.length)}
          {scenes.map((s) => {
            const n = counts.get(s.id);
            return chip(s.id, s.name, n, n === 0, Boolean(s.foundry_scene_id));
          })}
          {unfiled > 0 && chip(UNFILED, "Unfiled", unfiled)}
        </div>
      )}
      <span className="grow" />
      <Button size="sm" variant="ghost" onClick={onManage}>
        <Icon name="settings" /> Scenes…
      </Button>
    </div>
  );
}
