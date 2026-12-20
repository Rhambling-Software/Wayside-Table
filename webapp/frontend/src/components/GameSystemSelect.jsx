/**
 * GameSystemSelect — registry dropdown + free-text fallback (#135).
 *
 * A campaign's game system can either be linked to a registry entry
 * (`game_system_id`) or stored as plain free text (`game_system`) — the
 * registry never replaces free text, it's an optional overlay (#133). This
 * control always keeps both paths available: choosing a registry system
 * clears the free-text field from view (it's blanked on submit by the
 * caller), and choosing "Free text / Other" reveals the free-text input
 * again. "Free text / Other" (an empty `systemId`) is always the first
 * option and the default, so a caller that ignores this control entirely
 * keeps today's plain free-text behaviour.
 *
 * `systems`/`loading` are passed in rather than fetched here so a page that
 * also needs the registry list for something else (e.g. the suggested-match
 * nudge in CampaignDetail) shares a single fetch.
 */

const FREE_TEXT_VALUE = "";

export default function GameSystemSelect({
  idPrefix,
  systems,
  loading,
  systemId,
  onSystemIdChange,
  freeText,
  onFreeTextChange,
  freeTextPlaceholder = "Game system (e.g. Pathfinder 2e)",
  disabled = false,
}) {
  const selectId = `${idPrefix}-game-system-select`;
  const isFreeText = !systemId;

  return (
    <div className="space-y-2">
      <div>
        <label htmlFor={selectId} className="text-xs text-gray-600 dark:text-gray-400 block mb-1">
          Game system
          {!isFreeText && (
            <span className="ml-1.5 rounded-full bg-indigo-900/40 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300 align-middle">
              Linked
            </span>
          )}
        </label>
        <select
          id={selectId}
          value={systemId || FREE_TEXT_VALUE}
          disabled={disabled}
          onChange={(e) => onSystemIdChange(e.target.value)}
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
        >
          <option value={FREE_TEXT_VALUE}>Other (free text)</option>
          {(systems ?? []).map((s) => (
            <option key={s.id} value={s.id}>{s.short_name}</option>
          ))}
        </select>
        {loading && <p className="mt-1 text-xs text-gray-500">Loading game systems…</p>}
        {!loading && (systems ?? []).length === 0 && (
          <p className="mt-1 text-xs text-gray-500">No game systems to choose from. Type the game system instead.</p>
        )}
      </div>
      {isFreeText && (
        <input
          placeholder={freeTextPlaceholder}
          value={freeText}
          disabled={disabled}
          onChange={(e) => onFreeTextChange(e.target.value)}
          className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
        />
      )}
    </div>
  );
}
