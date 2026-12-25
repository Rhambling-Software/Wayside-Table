/**
 * useShowMore: a list read a step at a time (#1670).
 *
 *   const list = useShowMore((limit) => fetchThings({ limit }), 100);
 *   list.rows       what to draw, or undefined before the first answer
 *   list.more       whether there are rows after these
 *   list.showMore() read the same list again, one step longer
 *
 * It asks for one row more than it shows, which is how it knows whether there
 * are any left. A longer read starts from the top rather than from the last
 * row, so a list that changed in between is never drawn with a gap or a row
 * twice, and `retry` after a change reads as many rows as are on screen.
 *
 * Everything `useAsync` gives is here too. The rows stay while the list is
 * read again, and if that fails.
 */

import { useCallback } from "react";
import { useAsync } from "../ui/useAsync.js";

export function useShowMore(fetch, step) {
  const load = useAsync(
    async (size = step) => {
      const rows = await fetch(size + 1);
      return { rows: rows.slice(0, size), more: rows.length > size, size };
    },
    { immediate: true, keep: true },
  );
  const { run, result } = load;
  const size = result?.size ?? 0;
  const showMore = useCallback(() => run(size + step), [run, size, step]);
  return { ...load, rows: result?.rows, more: Boolean(result?.more), showMore };
}
