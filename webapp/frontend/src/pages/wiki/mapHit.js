/**
 * Which marker a press on the map is for (#367).
 *
 * A marker's pressable area is larger than its dot (24px, 44px on touch), so
 * two markers closer together than that overlap, and the browser gives the
 * press to whichever is drawn on top, even a press on the middle of the other
 * one's dot. The press belongs to the marker whose point is nearest to it.
 *
 * points   [{id, x, y}] every marker drawn, in the canvas's pixels
 * at       {x, y} where the press landed, in the same pixels
 * own      the id of the marker the browser gave the press to
 *
 * A tie stays with `own`: the party's marker stands on the very point of the
 * place it is in, and is drawn on top on purpose.
 */
export function pressedMarker(points, at, own) {
  const far = (p) => Math.hypot(p.x - at.x, p.y - at.y);
  const mine = points.find((p) => p.id === own);
  let best = own;
  let least = mine ? far(mine) : Infinity;
  if (!mine) return own;
  for (const p of points) {
    const d = far(p);
    if (d < least - 0.5) {
      best = p.id;
      least = d;
    }
  }
  return best;
}
