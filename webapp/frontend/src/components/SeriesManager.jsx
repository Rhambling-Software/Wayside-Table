/**
 * SeriesManager — GM panel for managing a campaign's recurring session
 * series (#98).
 *
 * `time_of_day` is a campaign-zone wall-clock string ("HH:MM") with no
 * timezone conversion involved — it round-trips straight to/from the
 * `<input type="time">` control, unlike absolute instants elsewhere in the
 * app (see utils/datetime.js).
 */

import { useEffect, useState } from "react";
import { deactivateSeries, fetchCampaignSeries, updateSeries } from "../api/series.js";

const WEEKDAY_LABELS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

const CADENCE_LABELS = {
  weekly: "Weekly",
  biweekly: "Every other week",
  monthly_by_weekday: "Monthly (same weekday)",
};

/** "19:00" -> "7:00 PM". No timezone math — the value is already a
 *  campaign-zone wall-clock string. */
function formatTimeOfDay(hhmm) {
  if (!hhmm) return "";
  const [hStr, mStr] = hhmm.split(":");
  let h = parseInt(hStr, 10);
  const ampm = h >= 12 ? "PM" : "AM";
  h = h % 12;
  if (h === 0) h = 12;
  return `${h}:${mStr} ${ampm}`;
}

function formatDuration(minutes) {
  if (!minutes) return "";
  if (minutes % 60 === 0) return `${minutes / 60}h`;
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function endConditionLabel(series) {
  if (series.until_date) return `until ${series.until_date}`;
  if (series.count) return `for ${series.count} occurrence${series.count === 1 ? "" : "s"}`;
  return "open-ended";
}

function summarizeSeries(series) {
  const day = WEEKDAY_LABELS[series.weekday] ?? `day ${series.weekday}`;
  const time = formatTimeOfDay(series.time_of_day);
  const cadence = CADENCE_LABELS[series.cadence] ?? series.cadence;
  return `${cadence} on ${day}s at ${time}, ${formatDuration(series.default_duration_minutes)} — ${endConditionLabel(series)}`;
}

function endModeFromSeries(series) {
  if (series.until_date) return "until";
  if (series.count) return "count";
  return "open";
}

function buildEditForm(series) {
  return {
    time_of_day: series.time_of_day,
    default_duration_minutes: series.default_duration_minutes,
    endMode: endModeFromSeries(series),
    until_date: series.until_date ?? "",
    count: series.count ?? 1,
    scope: "future_unmaterialized",
  };
}

export default function SeriesManager({ campaignId, isGm, timezone }) {
  const [series, setSeries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState({});
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState(null);

  const [deactivatingId, setDeactivatingId] = useState(null);
  const [cancelFuture, setCancelFuture] = useState(false);
  const [deactivateBusy, setDeactivateBusy] = useState(false);

  // Nothing is fetched for a player, and nothing is rendered for one either
  // (the early return below), so there is no loading flag to clear here — the
  // one this used to write was never read.
  useEffect(() => {
    if (!isGm) return undefined;
    const controller = new AbortController();
    fetchCampaignSeries(campaignId, { signal: controller.signal })
      .then(setSeries)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [campaignId, isGm]);

  if (!isGm) return null;

  const startEdit = (s) => {
    setEditingId(s.id);
    setEditForm(buildEditForm(s));
    setEditError(null);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditError(null);
  };

  const handleSaveEdit = async (e, seriesId) => {
    e.preventDefault();
    setEditSaving(true);
    setEditError(null);
    try {
      const payload = {
        time_of_day: editForm.time_of_day,
        default_duration_minutes: parseInt(editForm.default_duration_minutes, 10),
        scope: editForm.scope,
      };
      if (editForm.endMode === "until") {
        payload.until_date = editForm.until_date || null;
        payload.count = null;
      } else if (editForm.endMode === "count") {
        payload.count = parseInt(editForm.count, 10) || null;
        payload.until_date = null;
      } else {
        payload.until_date = null;
        payload.count = null;
      }
      const updated = await updateSeries(seriesId, payload);
      setSeries((prev) => prev.map((s) => (s.id === seriesId ? updated : s)));
      setEditingId(null);
    } catch (err) {
      setEditError(err.message);
    } finally {
      setEditSaving(false);
    }
  };

  const startDeactivate = (seriesId) => {
    setDeactivatingId(seriesId);
    setCancelFuture(false);
    setActionError(null);
  };

  const cancelDeactivate = () => setDeactivatingId(null);

  const handleDeactivate = async (seriesId) => {
    setDeactivateBusy(true);
    setActionError(null);
    try {
      await deactivateSeries(seriesId, cancelFuture);
      const refreshed = await fetchCampaignSeries(campaignId);
      setSeries(refreshed);
      setDeactivatingId(null);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setDeactivateBusy(false);
    }
  };

  if (loading) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
        <p className="text-sm text-gray-500">Loading recurring series…</p>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-3">
      <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
        Recurring Series
      </h3>
      {error && <p className="text-sm text-red-400">{error}</p>}
      {actionError && <p className="text-sm text-red-400">{actionError}</p>}
      {series.length === 0 && !error && (
        <p className="text-sm text-gray-500 dark:text-gray-600">
          No recurring series yet. Check "Make this a recurring series" when creating a session to set one up.
        </p>
      )}
      <ul className="space-y-2">
        {series.map((s) => (
          <li key={s.id} className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <div className="min-w-0">
                <p className="text-sm">
                  {summarizeSeries(s)}
                  {!s.active && (
                    <span className="ml-2 rounded-full bg-gray-200 dark:bg-gray-800 px-2 py-0.5 text-xs text-gray-600 dark:text-gray-400">
                      inactive
                    </span>
                  )}
                </p>
                {s.title_template && (
                  <p className="text-xs text-gray-500 mt-0.5">Title: {s.title_template}</p>
                )}
              </div>
              {s.active && editingId !== s.id && deactivatingId !== s.id && (
                <div className="flex items-center gap-2 shrink-0">
                  <button type="button" onClick={() => startEdit(s)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
                    Edit
                  </button>
                  <button type="button" onClick={() => startDeactivate(s.id)} className="text-xs text-red-400 hover:text-red-300 transition">
                    Deactivate
                  </button>
                </div>
              )}
            </div>

            {editingId === s.id && (
              <form onSubmit={(e) => handleSaveEdit(e, s.id)} className="mt-3 space-y-2 border-t border-gray-200 dark:border-gray-800 pt-3">
                <div className="flex items-center gap-2 flex-wrap">
                  <label htmlFor={`series-time-${s.id}`} className="text-xs text-gray-600 dark:text-gray-400">
                    Time
                    <span className="ml-1 text-gray-500">
                      (campaign time{timezone ? ` — ${timezone}` : ""})
                    </span>
                  </label>
                  <input
                    id={`series-time-${s.id}`}
                    type="time"
                    value={editForm.time_of_day}
                    onChange={(e) => setEditForm((f) => ({ ...f, time_of_day: e.target.value }))}
                    className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <label htmlFor={`series-duration-${s.id}`} className="text-xs text-gray-600 dark:text-gray-400">
                    Duration (minutes)
                  </label>
                  <input
                    id={`series-duration-${s.id}`}
                    type="number"
                    min="1"
                    value={editForm.default_duration_minutes}
                    onChange={(e) => setEditForm((f) => ({ ...f, default_duration_minutes: e.target.value }))}
                    className="w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <div>
                  <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Ends</label>
                  <div className="flex flex-wrap items-center gap-2">
                    {[
                      { value: "open", label: "Open-ended" },
                      { value: "until", label: "On a date" },
                      { value: "count", label: "After N occurrences" },
                    ].map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setEditForm((f) => ({ ...f, endMode: opt.value }))}
                        className={`rounded-lg px-3 py-1 text-xs transition ${
                          editForm.endMode === opt.value
                            ? "bg-indigo-600 text-white"
                            : "border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                  {editForm.endMode === "until" && (
                    <input
                      type="date"
                      value={editForm.until_date}
                      onChange={(e) => setEditForm((f) => ({ ...f, until_date: e.target.value }))}
                      className="mt-2 rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                  )}
                  {editForm.endMode === "count" && (
                    <input
                      type="number"
                      min="1"
                      value={editForm.count}
                      onChange={(e) => setEditForm((f) => ({ ...f, count: e.target.value }))}
                      className="mt-2 w-24 rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                  )}
                </div>
                <div>
                  <label htmlFor={`series-scope-${s.id}`} className="text-xs text-gray-600 dark:text-gray-400 block mb-1">
                    Apply to
                  </label>
                  <select
                    id={`series-scope-${s.id}`}
                    value={editForm.scope}
                    onChange={(e) => setEditForm((f) => ({ ...f, scope: e.target.value }))}
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  >
                    <option value="future_unmaterialized">Only future sessions not yet created</option>
                    <option value="future_all">Also update upcoming unmodified sessions</option>
                  </select>
                  <p className="mt-1 text-xs text-gray-500">
                    "Not yet created" leaves sessions the series already generated alone; "Also update" reaches into
                    those upcoming sessions too, as long as a GM hasn't since edited them by hand.
                  </p>
                </div>
                {editError && <p className="text-sm text-red-400">{editError}</p>}
                <div className="flex gap-2 justify-end">
                  <button
                    type="button"
                    onClick={cancelEdit}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={editSaving}
                    className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {editSaving ? "Saving…" : "Save"}
                  </button>
                </div>
              </form>
            )}

            {deactivatingId === s.id && (
              <div className="mt-3 space-y-2 border-t border-gray-200 dark:border-gray-800 pt-3">
                <p className="text-sm text-amber-300">
                  Deactivate this series? It stops generating new sessions; existing ones are kept.
                </p>
                <label className="flex items-center gap-2 text-xs text-gray-600 dark:text-gray-400">
                  <input
                    type="checkbox"
                    checked={cancelFuture}
                    onChange={(e) => setCancelFuture(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                  />
                  Also cancel upcoming sessions
                </label>
                <div className="flex gap-2 justify-end">
                  <button
                    type="button"
                    onClick={cancelDeactivate}
                    className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-sm hover:border-gray-400 dark:hover:border-gray-500 transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDeactivate(s.id)}
                    disabled={deactivateBusy}
                    className="rounded-lg border border-red-900 px-3 py-1.5 text-sm text-red-400 hover:border-red-700 disabled:opacity-50 transition"
                  >
                    {deactivateBusy ? "Deactivating…" : "Confirm Deactivate"}
                  </button>
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
