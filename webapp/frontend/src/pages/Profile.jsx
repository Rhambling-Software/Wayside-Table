/**
 * Profile - lets the user set their display name override, timezone,
 * and link/unlink external platform accounts.
 */

import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useAuth } from "../hooks/useAuth.jsx";
import { deleteMe, updateMe } from "../api/auth.js";
import { addPlatformLink, fetchPlatformLinks, removePlatformLink } from "../api/users.js";
import { exportCampaign, fetchCampaigns } from "../api/campaigns.js";
import {
  fetchMyCalendarFeed,
  generateMyCalendarFeed,
  revokeMyCalendarFeed,
} from "../api/calendar.js";
import {
  createMyAbsence,
  deleteMyAbsence,
  fetchMyAbsences,
  fetchMyAvailability,
  replaceMyAvailability,
} from "../api/availability.js";
import { browserZone } from "../utils/datetime.js";
import { HOME } from "../vocabulary.js";

// Weekday: 0=Monday .. 6=Sunday (matches the backend's `weekday()` semantics).
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

// Common IANA timezone list (subset of most-used zones)
const COMMON_TIMEZONES = [
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Anchorage",
  "America/Honolulu",
  "America/Toronto",
  "America/Vancouver",
  "America/Sao_Paulo",
  "Europe/London",
  "Europe/Dublin",
  "Europe/Paris",
  "Europe/Berlin",
  "Europe/Amsterdam",
  "Europe/Rome",
  "Europe/Madrid",
  "Europe/Stockholm",
  "Europe/Warsaw",
  "Europe/Bucharest",
  "Europe/Helsinki",
  "Europe/Istanbul",
  "Europe/Moscow",
  "Asia/Dubai",
  "Asia/Karachi",
  "Asia/Kolkata",
  "Asia/Dhaka",
  "Asia/Bangkok",
  "Asia/Singapore",
  "Asia/Shanghai",
  "Asia/Tokyo",
  "Asia/Seoul",
  "Asia/Jakarta",
  "Australia/Sydney",
  "Australia/Melbourne",
  "Australia/Perth",
  "Pacific/Auckland",
];

const PLATFORM_LABELS = { discord: "Discord", matrix: "Matrix" };

export default function Profile() {
  const { user, refreshUser } = useAuth();
  const [searchParams] = useSearchParams();

  const [form, setForm] = useState({
    display_name_override: user?.display_name_override ?? "",
    timezone: user?.timezone ?? "",
    recap_email_opt_in: user?.recap_email_opt_in ?? false,
    calendar_invite_opt_in: user?.calendar_invite_opt_in ?? false,
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [saved, setSaved] = useState(false);

  // Platform links
  const [links, setLinks] = useState([]);
  const [linksLoading, setLinksLoading] = useState(true);
  const [linkForm, setLinkForm] = useState({ platform: "matrix", platform_user_id: "" });
  const [linkError, setLinkError] = useState(null);
  const [linkSaving, setLinkSaving] = useState(false);
  const [linkSuccess] = useState(
    searchParams.get("linked") ? `${searchParams.get("linked")} account linked successfully!` : null
  );

  useEffect(() => {
    fetchPlatformLinks()
      .then(setLinks)
      .catch(() => {})
      .finally(() => setLinksLoading(false));
  }, []);

  const discordLink = links.find((link) => link.platform === "discord") ?? null;
  const matrixLinks = links.filter((link) => link.platform !== "discord");

  // Calendar subscription feed (issue #107 Phase A)
  const [feedUrl, setFeedUrl] = useState(null);
  const [feedLoading, setFeedLoading] = useState(true);
  const [feedWorking, setFeedWorking] = useState(false);
  const [feedError, setFeedError] = useState(null);
  const [feedCopied, setFeedCopied] = useState(false);

  useEffect(() => {
    fetchMyCalendarFeed()
      .then((res) => setFeedUrl(res.feed_url ?? null))
      .catch((e) => setFeedError(e.message))
      .finally(() => setFeedLoading(false));
  }, []);

  const handleGenerateFeed = async () => {
    setFeedWorking(true);
    setFeedError(null);
    try {
      const res = await generateMyCalendarFeed();
      setFeedUrl(res.feed_url ?? null);
    } catch (e) {
      setFeedError(e.message);
    } finally {
      setFeedWorking(false);
    }
  };

  const handleRegenerateFeed = async () => {
    if (
      !confirm(
        "Regenerate the calendar feed URL? Any calendar app subscribed to the current URL will immediately stop receiving updates."
      )
    ) {
      return;
    }
    await handleGenerateFeed();
  };

  const handleRevokeFeed = async () => {
    if (
      !confirm(
        "Revoke the calendar feed? The subscribed URL will stop working immediately."
      )
    ) {
      return;
    }
    setFeedWorking(true);
    setFeedError(null);
    try {
      await revokeMyCalendarFeed();
      setFeedUrl(null);
    } catch (e) {
      setFeedError(e.message);
    } finally {
      setFeedWorking(false);
    }
  };

  const handleCopyFeedUrl = () => {
    if (!feedUrl) return;
    navigator.clipboard.writeText(feedUrl).then(() => {
      setFeedCopied(true);
      setTimeout(() => setFeedCopied(false), 2000);
    });
  };

  // Standing weekly availability (#104)
  const [windows, setWindows] = useState([]);
  const [availabilityLoading, setAvailabilityLoading] = useState(true);
  const [availabilitySaving, setAvailabilitySaving] = useState(false);
  const [availabilityError, setAvailabilityError] = useState(null);
  const [availabilitySaved, setAvailabilitySaved] = useState(false);

  // Absences (#104)
  const [absences, setAbsences] = useState([]);
  const [absencesLoading, setAbsencesLoading] = useState(true);
  const [absenceForm, setAbsenceForm] = useState({ start_date: "", end_date: "", note: "" });
  const [absenceError, setAbsenceError] = useState(null);
  const [absenceSaving, setAbsenceSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchMyAvailability({ signal: controller.signal })
      .then((res) => setWindows(res.windows ?? []))
      .catch((e) => {
        if (e.name !== "AbortError") setAvailabilityError(e.message);
      })
      .finally(() => setAvailabilityLoading(false));
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchMyAbsences({ signal: controller.signal })
      .then(setAbsences)
      .catch((e) => {
        if (e.name !== "AbortError") setAbsenceError(e.message);
      })
      .finally(() => setAbsencesLoading(false));
    return () => controller.abort();
  }, []);

  const addWindow = () =>
    setWindows((prev) => [...prev, { weekday: 0, start_time: "18:00", end_time: "22:00" }]);
  const updateWindow = (idx, field, value) =>
    setWindows((prev) => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: field === "weekday" ? Number(value) : value };
      return next;
    });
  const removeWindow = (idx) =>
    setWindows((prev) => prev.filter((_, i) => i !== idx));

  const handleSaveAvailability = async () => {
    setAvailabilitySaving(true);
    setAvailabilityError(null);
    setAvailabilitySaved(false);
    try {
      const res = await replaceMyAvailability(windows);
      setWindows(res.windows ?? []);
      setAvailabilitySaved(true);
      setTimeout(() => setAvailabilitySaved(false), 3000);
    } catch (e) {
      setAvailabilityError(e.message);
    } finally {
      setAvailabilitySaving(false);
    }
  };

  const handleAddAbsence = async (e) => {
    e.preventDefault();
    if (!absenceForm.start_date || !absenceForm.end_date) return;
    setAbsenceSaving(true);
    setAbsenceError(null);
    try {
      const created = await createMyAbsence({
        start_date: absenceForm.start_date,
        end_date: absenceForm.end_date,
        note: absenceForm.note || null,
      });
      setAbsences((prev) => [...prev, created]);
      setAbsenceForm({ start_date: "", end_date: "", note: "" });
    } catch (e) {
      setAbsenceError(e.message);
    } finally {
      setAbsenceSaving(false);
    }
  };

  const handleDeleteAbsence = async (absenceId) => {
    setAbsenceError(null);
    try {
      await deleteMyAbsence(absenceId);
      setAbsences((prev) => prev.filter((a) => a.id !== absenceId));
    } catch (e) {
      setAbsenceError(e.message);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      await updateMe({
        display_name_override: form.display_name_override || null,
        timezone: form.timezone || null,
        recap_email_opt_in: form.recap_email_opt_in,
        calendar_invite_opt_in: form.calendar_invite_opt_in,
      });
      if (refreshUser) await refreshUser();
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const handleAddLink = async (e) => {
    e.preventDefault();
    if (!linkForm.platform_user_id.trim()) return;
    setLinkSaving(true);
    setLinkError(null);
    try {
      const newLink = await addPlatformLink(linkForm.platform, linkForm.platform_user_id.trim());
      setLinks((prev) => {
        const filtered = prev.filter((l) => l.platform !== newLink.platform);
        return [...filtered, newLink];
      });
      setLinkForm((f) => ({ ...f, platform_user_id: "" }));
    } catch (e) {
      setLinkError(e.message);
    } finally {
      setLinkSaving(false);
    }
  };

  const handleRemoveLink = async (platform) => {
    try {
      await removePlatformLink(platform);
      setLinks((prev) => prev.filter((l) => l.platform !== platform));
    } catch (e) {
      setLinkError(e.message);
    }
  };

  // Account deletion (#117)
  const [gmCampaigns, setGmCampaigns] = useState([]);
  const [gmCampaignsLoading, setGmCampaignsLoading] = useState(true);
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState(null);
  const [blockingCampaigns, setBlockingCampaigns] = useState(null);

  useEffect(() => {
    fetchCampaigns()
      .then((list) => setGmCampaigns((list ?? []).filter((c) => c.my_role === "gm")))
      .catch(() => {})
      .finally(() => setGmCampaignsLoading(false));
  }, []);

  const displayName = user?.effective_display_name ?? user?.display_name ?? "";

  const openDeleteModal = () => {
    setShowDeleteModal(true);
    setDeleteConfirmText("");
    setDeleteError(null);
    setBlockingCampaigns(null);
  };

  const closeDeleteModal = () => {
    setShowDeleteModal(false);
    setDeleteConfirmText("");
    setDeleteError(null);
    setBlockingCampaigns(null);
  };

  const handleDeleteAccount = async () => {
    setDeleting(true);
    setDeleteError(null);
    setBlockingCampaigns(null);
    try {
      await deleteMe();
      // The session cookie is now invalid (the user no longer exists). Route
      // through the existing logout endpoint to clear it server-side and
      // land back on /login, same as a normal sign-out.
      window.location.href = "/auth/logout";
    } catch (e) {
      if (e.status === 409 && e.body?.campaigns) {
        setBlockingCampaigns(e.body.campaigns);
        setDeleteError(e.message);
      } else {
        setDeleteError(e.message);
      }
      setDeleting(false);
    }
  };

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <Link to="/dashboard" className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm">{HOME}</Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold">Profile</span>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
          <div className="space-y-6">
          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <h2 className="text-lg font-bold mb-1">Your Profile</h2>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-6">
              OIDC display name: <span className="text-gray-700 dark:text-gray-300">{user?.display_name}</span>
            </p>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">
                    Display name override
                  </label>
                  <input
                    type="text"
                    placeholder={user?.display_name ?? ""}
                    value={form.display_name_override}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, display_name_override: e.target.value }))
                    }
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <p className="mt-1 text-xs text-gray-500">
                    Leave blank to use your OIDC display name.
                  </p>
                </div>

                <div>
                  <label className="text-xs text-gray-600 dark:text-gray-400 block mb-1">Timezone</label>
                  <select
                    value={form.timezone}
                    onChange={(e) =>
                      setForm((f) => ({ ...f, timezone: e.target.value }))
                    }
                    className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  >
                    <option value="">Use browser default</option>
                    {COMMON_TIMEZONES.map((tz) => (
                      <option key={tz} value={tz}>{tz}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="flex items-start gap-3">
                <input
                  id="recap_email_opt_in"
                  type="checkbox"
                  checked={form.recap_email_opt_in}
                  onChange={(e) => setForm((f) => ({ ...f, recap_email_opt_in: e.target.checked }))}
                  className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                />
                <div>
                  <label htmlFor="recap_email_opt_in" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">
                    Receive post-session recap emails
                  </label>
                  <p className="text-xs text-gray-500 mt-0.5">
                    When the bot uploads a session transcript, receive an AI-generated summary
                    to your account email. Requires SMTP to be configured by an admin.
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-3">
                <input
                  id="calendar_invite_opt_in"
                  type="checkbox"
                  checked={form.calendar_invite_opt_in}
                  onChange={(e) => setForm((f) => ({ ...f, calendar_invite_opt_in: e.target.checked }))}
                  className="mt-0.5 h-4 w-4 rounded border-gray-400 dark:border-gray-600 bg-gray-100 dark:bg-gray-800 text-indigo-500 focus:ring-indigo-500"
                />
                <div>
                  <label htmlFor="calendar_invite_opt_in" className="text-sm text-gray-700 dark:text-gray-300 cursor-pointer">
                    Email me calendar invites
                  </label>
                  <p className="text-xs text-gray-500 mt-0.5">
                    When a session is confirmed or rescheduled, receive a calendar invite
                    (.ics) at your account email that updates or cancels itself automatically.
                    Requires SMTP to be configured by an admin.
                  </p>
                </div>
              </div>

              {error && <p className="text-sm text-red-400">{error}</p>}
              {saved && <p className="text-sm text-green-400">Saved!</p>}

              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                >
                  {saving ? "Saving..." : "Save changes"}
                </button>
              </div>
            </form>
          </div>

          <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
            <h2 className="text-lg font-bold mb-1">Availability</h2>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-6">
              Times below are interpreted in your own timezone
              ({user?.timezone || browserZone()}).
            </p>

            {/* Weekly availability */}
            <section className="mb-8">
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-3">
                Weekly availability
              </h3>
              {availabilityLoading ? (
                <p className="text-sm text-gray-500">Loading...</p>
              ) : (
                <div className="space-y-2">
                  {windows.length === 0 && (
                    <p className="text-sm text-gray-500 dark:text-gray-600">
                      No recurring windows set. Add one below.
                    </p>
                  )}
                  {windows.map((w, idx) => (
                    <div key={idx} className="flex items-center gap-2 flex-wrap">
                      <select
                        aria-label="Weekday"
                        value={w.weekday}
                        onChange={(e) => updateWindow(idx, "weekday", e.target.value)}
                        className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      >
                        {WEEKDAYS.map((label, wd) => (
                          <option key={wd} value={wd}>{label}</option>
                        ))}
                      </select>
                      <input
                        aria-label="Start time"
                        type="time"
                        value={w.start_time?.slice(0, 5) ?? ""}
                        onChange={(e) => updateWindow(idx, "start_time", e.target.value)}
                        className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                      <span className="text-xs text-gray-500">to</span>
                      <input
                        aria-label="End time"
                        type="time"
                        value={w.end_time?.slice(0, 5) ?? ""}
                        onChange={(e) => updateWindow(idx, "end_time", e.target.value)}
                        className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                      />
                      <button
                        type="button"
                        onClick={() => removeWindow(idx)}
                        className="text-gray-500 dark:text-gray-600 hover:text-red-400 text-xs transition"
                      >
                        ✕
                      </button>
                    </div>
                  ))}
                  <button
                    type="button"
                    onClick={addWindow}
                    className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                  >
                    + Add window
                  </button>
                </div>
              )}

              {availabilityError && <p className="mt-2 text-sm text-red-400">{availabilityError}</p>}
              {availabilitySaved && <p className="mt-2 text-sm text-green-400">Saved!</p>}

              <div className="flex justify-end mt-3">
                <button
                  type="button"
                  onClick={handleSaveAvailability}
                  disabled={availabilitySaving || availabilityLoading}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                >
                  {availabilitySaving ? "Saving..." : "Save availability"}
                </button>
              </div>
            </section>

            {/* Absences */}
            <section>
              <h3 className="text-sm font-semibold text-gray-700 dark:text-gray-300 mb-3">
                Absences
              </h3>
              {absencesLoading ? (
                <p className="text-sm text-gray-500">Loading...</p>
              ) : (
                <ul className="space-y-2 mb-3">
                  {absences.length === 0 && (
                    <p className="text-sm text-gray-500 dark:text-gray-600">No absences recorded.</p>
                  )}
                  {absences.map((a) => (
                    <li
                      key={a.id}
                      className="flex items-center justify-between gap-3 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <p className="text-sm">
                          {a.start_date} – {a.end_date}
                        </p>
                        {a.note && (
                          <p className="text-xs text-gray-500 dark:text-gray-400 truncate">{a.note}</p>
                        )}
                      </div>
                      <button
                        onClick={() => handleDeleteAbsence(a.id)}
                        className="shrink-0 text-xs text-red-400 hover:text-red-300 transition"
                      >
                        Delete
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <form onSubmit={handleAddAbsence} className="space-y-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <input
                    aria-label="Start date"
                    type="date"
                    required
                    value={absenceForm.start_date}
                    onChange={(e) => setAbsenceForm((f) => ({ ...f, start_date: e.target.value }))}
                    className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <span className="text-xs text-gray-500">to</span>
                  <input
                    aria-label="End date"
                    type="date"
                    required
                    value={absenceForm.end_date}
                    onChange={(e) => setAbsenceForm((f) => ({ ...f, end_date: e.target.value }))}
                    className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <input
                  type="text"
                  placeholder="Note (optional)"
                  value={absenceForm.note}
                  onChange={(e) => setAbsenceForm((f) => ({ ...f, note: e.target.value }))}
                  className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                {absenceError && <p className="text-sm text-red-400">{absenceError}</p>}
                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={absenceSaving}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {absenceSaving ? "Adding..." : "Add absence"}
                  </button>
                </div>
              </form>
            </section>
          </div>

          <div className="rounded-xl border border-red-800/50 bg-red-950/20 dark:bg-red-950/20 p-6">
            <h2 className="text-lg font-bold mb-1 text-red-400">Danger zone</h2>
            <p className="text-sm text-gray-600 dark:text-gray-400 mb-4">
              Delete account — permanently deletes your Quest Board account and removes you
              from all campaigns. Your recorded contributions (transcript lines, notes, voice
              recordings) are anonymized to &quot;Deleted user&quot;. This cannot be undone.
            </p>

            {!gmCampaignsLoading && gmCampaigns.length > 0 && (
              <div className="mb-4 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-3">
                <p className="text-xs font-medium text-gray-700 dark:text-gray-300 mb-2">
                  Download your data first — you are GM of these campaigns:
                </p>
                <ul className="space-y-1">
                  {gmCampaigns.map((c) => (
                    <li key={c.id} className="flex items-center justify-between gap-3 text-sm">
                      <span className="truncate">{c.name}</span>
                      <button
                        type="button"
                        onClick={() => exportCampaign(c.id, c.name)}
                        className="shrink-0 text-xs text-indigo-400 hover:text-indigo-300 transition"
                      >
                        Export
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <p className="text-xs text-gray-500 dark:text-gray-500 mb-4">
              This removes your Quest Board account. It does not delete your login at your
              identity provider — signing in again creates a new, empty account.
            </p>

            <button
              type="button"
              onClick={openDeleteModal}
              className="rounded-lg border border-red-700 px-4 py-2 text-sm font-medium text-red-400 hover:bg-red-900/30 transition"
            >
              Delete account
            </button>
          </div>
          </div>

          <div className="space-y-6 lg:sticky lg:top-6">
            <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
              <h2 className="text-lg font-bold mb-1">Connected Accounts</h2>
              <p className="text-sm text-gray-600 dark:text-gray-400 mb-4">
                Link your platform accounts so the Discord bot can identify you.
              </p>
              {linkSuccess && (
                <p className="mb-4 text-sm text-green-400">{linkSuccess}</p>
              )}

          {linksLoading ? (
            <p className="text-sm text-gray-500">Loading...</p>
          ) : (
            <div className="space-y-2 mb-4">
              <div className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-3">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <span className="text-sm font-medium">Discord</span>
                    {discordLink?.platform_user_id && (
                      <span className="ml-2 text-sm text-gray-600 dark:text-gray-400 font-mono">
                        {discordLink.platform_user_id}
                      </span>
                    )}
                    {discordLink?.verified_at && (
                      <span className="ml-2 text-xs text-green-500">verified</span>
                    )}
                  </div>
                  {discordLink && (
                    <button
                      onClick={() => handleRemoveLink("discord")}
                      className="text-xs text-red-400 hover:text-red-300 transition"
                    >
                      Unlink
                    </button>
                  )}
                </div>
                {/* Naming the command (#392). This said a linking flow existed
                    without saying how to start it, so the instruction lived only
                    in the docs and in whoever had done it before. */}
                <div className="mt-2 text-xs text-gray-500 dark:text-gray-400">
                  {discordLink?.verified_at ? (
                    <p>Linked and verified through the Discord bot.</p>
                  ) : discordLink ? (
                    <p>
                      Linked but not verified yet. Bot features stay disabled until
                      verification completes.
                    </p>
                  ) : (
                    <>
                      <p>
                        Run <code className="font-mono">/link</code> in Discord, in a
                        server where the Quest Board bot is present.
                      </p>
                      <p className="mt-1">
                        The bot will DM you a link — open it while signed in here to
                        finish connecting your account. Discord IDs cannot be entered
                        by hand.
                      </p>
                    </>
                  )}
                </div>
              </div>

              {matrixLinks.length === 0 && (
                <p className="text-sm text-gray-500">No manual account links yet.</p>
              )}
              {matrixLinks.map((link) => (
                <div
                  key={link.platform}
                  className="flex items-center justify-between rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2"
                >
                  <div>
                    <span className="text-sm font-medium">
                      {PLATFORM_LABELS[link.platform] ?? link.platform}
                    </span>
                    <span className="ml-2 text-sm text-gray-600 dark:text-gray-400 font-mono">
                      {link.platform_user_id}
                    </span>
                    {link.verified_at && (
                      <span className="ml-2 text-xs text-green-500">verified</span>
                    )}
                  </div>
                  <button
                    onClick={() => handleRemoveLink(link.platform)}
                    className="text-xs text-red-400 hover:text-red-300 transition"
                  >
                    Unlink
                  </button>
                </div>
              ))}
            </div>
          )}

              <form onSubmit={handleAddLink} className="space-y-3">
                <div className="flex gap-2">
                  <input
                    type="text"
                    placeholder="Matrix user ID"
                    value={linkForm.platform_user_id}
                    onChange={(e) =>
                      setLinkForm((f) => ({ ...f, platform_user_id: e.target.value }))
                    }
                    className="flex-1 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                  <button
                    type="submit"
                    disabled={linkSaving || !linkForm.platform_user_id.trim()}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                  >
                    {linkSaving ? "Linking..." : "Link"}
                  </button>
                </div>
                <p className="text-xs text-gray-500 dark:text-gray-500">
                  Matrix links can still be entered manually. Discord links must be created and
                  verified through the bot.
                </p>
                {linkError && <p className="text-sm text-red-400">{linkError}</p>}
              </form>
            </div>

            <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-6">
              <h2 className="text-lg font-bold mb-1">Calendar subscription</h2>
              <p className="text-sm text-gray-600 dark:text-gray-400 mb-4">
                Subscribe to a read-only feed of your confirmed sessions across every campaign
                you belong to, using "Add by URL" in Google Calendar, Apple Calendar, or any
                other app that supports webcal subscriptions.
              </p>

              {feedLoading ? (
                <p className="text-sm text-gray-500">Loading...</p>
              ) : feedUrl ? (
                <div className="space-y-3">
                  <div className="flex gap-2">
                    <input
                      type="text"
                      readOnly
                      value={feedUrl}
                      aria-label="Calendar feed URL"
                      className="flex-1 min-w-0 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm font-mono text-gray-700 dark:text-gray-300 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                    />
                    <button
                      type="button"
                      onClick={handleCopyFeedUrl}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition shrink-0"
                    >
                      {feedCopied ? "Copied!" : "Copy"}
                    </button>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleRegenerateFeed}
                      disabled={feedWorking}
                      title="Generate a new URL (old URL stops working)"
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs font-medium text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 transition"
                    >
                      Regenerate
                    </button>
                    <button
                      type="button"
                      onClick={handleRevokeFeed}
                      disabled={feedWorking}
                      className="rounded-lg px-3 py-1.5 text-xs font-medium text-red-400 hover:text-red-300 disabled:opacity-50 transition"
                    >
                      Revoke
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={handleGenerateFeed}
                  disabled={feedWorking}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                >
                  {feedWorking ? "Generating..." : "Generate calendar feed"}
                </button>
              )}

              {feedError && <p className="mt-2 text-sm text-red-400">{feedError}</p>}
            </div>
          </div>
        </div>
      </main>

      {/* ── Delete account modal (#117) ─────────────────────────────────────── */}
      {showDeleteModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4">
          <div className="w-full max-w-lg rounded-2xl bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 shadow-xl p-6 space-y-5">
            <div>
              <h2 className="text-base font-semibold mb-1 text-red-400">Delete account</h2>
              <p className="text-xs text-gray-500 dark:text-gray-500">
                Permanently deletes your Quest Board account and removes you from all
                campaigns. Your recorded contributions are anonymized to "Deleted user". This
                cannot be undone.
              </p>
            </div>

            <div>
              <label className="block text-xs text-gray-500 dark:text-gray-500 mb-1">
                Type <span className="font-semibold text-gray-700 dark:text-gray-300">{displayName}</span> to confirm
              </label>
              <input
                autoFocus
                type="text"
                aria-label="Type your display name to confirm account deletion"
                value={deleteConfirmText}
                onChange={(e) => setDeleteConfirmText(e.target.value)}
                className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-red-500"
              />
            </div>

            {/* Ownership blocks deletion since #644, not being the only GM: a
                campaign may be left without a GM, never without an owner. Each
                one links to its page, where "Transfer ownership…" lives. */}
            {blockingCampaigns && blockingCampaigns.length > 0 ? (
              <div className="text-sm text-red-400" data-testid="owned-campaigns-block">
                <p>You own these campaigns. Transfer ownership of each to another member first:</p>
                <ul className="mt-1 list-disc pl-5">
                  {blockingCampaigns.map((c) => (
                    <li key={c.id}>
                      <Link to={`/campaigns/${c.id}`} className="underline hover:text-red-300">
                        {c.name}
                      </Link>
                    </li>
                  ))}
                </ul>
                <p className="mt-1 text-xs text-red-300/80">
                  The new owner has to accept. A campaign in the trash needs restoring first.
                </p>
              </div>
            ) : (
              deleteError && <p className="text-sm text-red-400">{deleteError}</p>
            )}

            <div className="flex justify-end gap-3">
              <button
                type="button"
                onClick={closeDeleteModal}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm text-gray-700 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeleteAccount}
                disabled={deleting || !displayName || deleteConfirmText.trim() !== displayName}
                className="rounded-lg bg-red-700 px-4 py-2 text-sm font-medium hover:bg-red-600 disabled:opacity-50 transition"
              >
                {deleting ? "Deleting…" : "Delete permanently"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
