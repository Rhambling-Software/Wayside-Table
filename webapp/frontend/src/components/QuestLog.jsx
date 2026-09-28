/**
 * QuestLog — read-only quest log for a campaign, filtered per reader (#115,
 * lane 8 PR 4).
 *
 * Renders `GET /api/campaigns/{id}/lore/quests` — a quest is a wiki page now
 * (`app.services.quest_service`), so the list is every quest this member's
 * own audience lets them see, with `player_summary` (never a GM-only block's
 * text). Visible to every campaign member; a GM also sees GM-only quests,
 * distinct from the GM-only Quests tool in Prep.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router";
import { fetchQuestPages } from "../api/planning.js";

const QUEST_STATUS_LABELS = {
  rumored:   { label: "Rumored",   color: "text-purple-700 dark:text-purple-400" },
  active:    { label: "Active",    color: "text-green-700 dark:text-green-400" },
  completed: { label: "Completed", color: "text-blue-700 dark:text-blue-400" },
  failed:    { label: "Failed",    color: "text-red-700 dark:text-red-400" },
  abandoned: { label: "Abandoned", color: "text-gray-500 dark:text-gray-400" },
};

const RESOLVED_STATUSES = new Set(["completed", "failed", "abandoned"]);

function StatusBadge({ status }) {
  const opt = QUEST_STATUS_LABELS[status] ?? { label: status, color: "text-gray-500 dark:text-gray-400" };
  return <span className={`text-xs ${opt.color}`}>{opt.label}</span>;
}

function QuestCard({ campaignId, quest }) {
  return (
    <li className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 px-3 py-2.5 space-y-1">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <p className="text-sm font-medium text-gray-900 dark:text-white">{quest.title}</p>
        <StatusBadge status={quest.status} />
      </div>
      {quest.player_summary && (
        <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{quest.player_summary}</p>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-0.5">
        {quest.introduced_session_id && (
          <Link
            to={`/sessions/${quest.introduced_session_id}`}
            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
          >
            Introduced in session ↗
          </Link>
        )}
        {quest.resolved_session_id && (
          <Link
            to={`/sessions/${quest.resolved_session_id}`}
            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
          >
            Resolved in session ↗
          </Link>
        )}
        {quest.linked_lore_entry_id && (
          <Link
            to={`/campaigns/${campaignId}/wiki/${quest.linked_lore_entry_id}`}
            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
          >
            Wiki entry ↗
          </Link>
        )}
      </div>
    </li>
  );
}

export default function QuestLog({ campaignId }) {
  const [quests, setQuests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchQuestPages(campaignId)
      .then((data) => {
        if (controller.signal.aborted) return;
        setQuests(data ?? []);
      })
      .catch((e) => {
        if (e.name !== "AbortError" && !controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [campaignId]);

  if (loading) return null;
  if (error) return null;
  if (quests.length === 0) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
        <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">Quests</h3>
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-600">No quests yet.</p>
      </section>
    );
  }

  const active = quests.filter((q) => q.status === "active");
  const rumored = quests.filter((q) => q.status === "rumored");
  const resolved = quests.filter((q) => RESOLVED_STATUSES.has(q.status));

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-4">
      <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">Quests</h3>

      {active.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide">Active</h4>
          <ul className="space-y-2">
            {active.map((q) => <QuestCard key={q.id} campaignId={campaignId} quest={q} />)}
          </ul>
        </div>
      )}

      {rumored.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide">Rumored</h4>
          <ul className="space-y-2">
            {rumored.map((q) => <QuestCard key={q.id} campaignId={campaignId} quest={q} />)}
          </ul>
        </div>
      )}

      {resolved.length > 0 && (
        <details className="pt-1">
          <summary className="cursor-pointer text-xs font-medium text-gray-500 uppercase tracking-wide select-none">
            Resolved quests ({resolved.length})
          </summary>
          <ul className="mt-2 space-y-2">
            {resolved.map((q) => <QuestCard key={q.id} campaignId={campaignId} quest={q} />)}
          </ul>
        </details>
      )}
    </section>
  );
}
