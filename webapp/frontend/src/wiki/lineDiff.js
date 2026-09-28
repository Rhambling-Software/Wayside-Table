/**
 * lineDiff — what a player's suggestion changes, line by line (WIKI-9 for a
 * suggestion, IS-054, lane 8 PR P4).
 *
 * Both sides are texts **one reader may already read**: the page as the
 * player who suggested it reads it (the server's `render_for` of the page for
 * her, fetched with "See it as") and her suggested text. Neither ever holds a
 * block she could not see, so the diff cannot show one either — which is the
 * point of diffing against her view rather than the GM's: against the GM's
 * text, every GM block would read as something she deleted.
 *
 * A longest-common-subsequence over lines, trimmed of the shared head and
 * tail first so an edit in the middle of a long page costs only the middle.
 * Above `MAX_CELLS` it gives up rather than stall the tab, and says so
 * (`tooBig`), so the caller can show the two texts side by side instead.
 */

const MAX_CELLS = 4_000_000;

/**
 * `[{kind: "same" | "add" | "del", text}]`, in reading order, or
 * `{tooBig: true}` when the changed middle is too large to diff here.
 */
export function lineDiff(before, after) {
  const a = String(before ?? "").split("\n");
  const b = String(after ?? "").split("\n");

  let head = 0;
  while (head < a.length && head < b.length && a[head] === b[head]) head += 1;
  let tail = 0;
  while (
    tail < a.length - head &&
    tail < b.length - head &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]
  ) {
    tail += 1;
  }
  const midA = a.slice(head, a.length - tail);
  const midB = b.slice(head, b.length - tail);
  if (midA.length * midB.length > MAX_CELLS) return { tooBig: true };

  // lcs[i][j]: the longest common run of midA[i:] and midB[j:].
  const rows = midA.length + 1;
  const cols = midB.length + 1;
  const lcs = new Array(rows);
  for (let i = 0; i < rows; i += 1) lcs[i] = new Uint32Array(cols);
  for (let i = midA.length - 1; i >= 0; i -= 1) {
    for (let j = midB.length - 1; j >= 0; j -= 1) {
      lcs[i][j] = midA[i] === midB[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }

  const out = a.slice(0, head).map((text) => ({ kind: "same", text }));
  let i = 0;
  let j = 0;
  while (i < midA.length && j < midB.length) {
    if (midA[i] === midB[j]) {
      out.push({ kind: "same", text: midA[i] });
      i += 1;
      j += 1;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ kind: "del", text: midA[i] });
      i += 1;
    } else {
      out.push({ kind: "add", text: midB[j] });
      j += 1;
    }
  }
  while (i < midA.length) out.push({ kind: "del", text: midA[i++] });
  while (j < midB.length) out.push({ kind: "add", text: midB[j++] });
  for (const text of a.slice(a.length - tail)) out.push({ kind: "same", text });
  return out;
}

/**
 * The diff with long unchanged runs folded to `context` lines either side of
 * a change: `[{kind, text} | {kind: "gap", count}]`. Blank unchanged lines
 * are dropped from the context — they carry nothing to read.
 */
export function withContext(diff, context = 1) {
  if (!Array.isArray(diff)) return diff;
  const near = new Array(diff.length).fill(false);
  diff.forEach((d, i) => {
    if (d.kind === "same") return;
    for (let k = Math.max(0, i - context); k <= Math.min(diff.length - 1, i + context); k += 1) near[k] = true;
  });
  const out = [];
  let skipped = 0;
  diff.forEach((d, i) => {
    if (d.kind !== "same" || (near[i] && d.text.trim())) {
      if (skipped) out.push({ kind: "gap", count: skipped });
      skipped = 0;
      out.push(d);
    } else {
      skipped += 1;
    }
  });
  if (skipped && out.length) out.push({ kind: "gap", count: skipped });
  return out;
}

/** Whether anything changed at all. */
export function changed(diff) {
  return Array.isArray(diff) && diff.some((d) => d.kind === "add" || d.kind === "del");
}
