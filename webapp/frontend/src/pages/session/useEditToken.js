import { useCallback, useState } from "react";

/**
 * The `expected_updated_at` an open editor should save with (#1732).
 *
 * The page reads the session again while an editor is open, and saving with
 * the newest token would replace what another GM wrote without a word. Saving
 * with the oldest would complain about changes to other parts of the session.
 * So: the newest token while `value`, the thing being edited, is what it was
 * when the edit began, and the token of that moment once it isn't.
 *
 * `begin()` when the editor opens; `begin(value, token)` when the GM has
 * chosen to go on from a newer version.
 */
export function useEditToken(value, updatedAt) {
  const [from, setFrom] = useState({ value, token: updatedAt });
  const begin = useCallback(
    (v = value, token = updatedAt) => setFrom({ value: v, token }),
    [value, updatedAt],
  );
  return { token: from.value === value ? updatedAt : from.token, begin };
}
