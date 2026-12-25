/**
 * Shared text accessors for a ShelfCard, used by the old board (SessionShelf)
 * and, through `cardKinds.js`'s `textOf`, Table mode's board and Find.
 */

import { generationPreviewText } from "./generationPreview.js";

export function cardText(card) {
  const s = card.snapshot || {};
  if (s.kind === "lore") return s.summary || "";
  if (s.kind === "generation") return generationPreviewText(s.output);
  return "";
}
