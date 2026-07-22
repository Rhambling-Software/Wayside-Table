/**
 * Shared text accessors for a ShelfCard, used by the board (SessionShelf) and
 * the Ctrl-K palette (ShelfPalette) so both search/render the same way.
 */

import { generationPreviewText } from "./generationPreview.js";

export function cardTitle(card) {
  return card.snapshot?.title || "Untitled";
}

export function cardText(card) {
  const s = card.snapshot || {};
  if (s.kind === "lore") return s.summary || "";
  if (s.kind === "generation") return generationPreviewText(s.output);
  return "";
}
