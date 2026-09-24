/**
 * LootLedger — party loot ledger + XP / gold tracking panel for a campaign
 * (#112).
 *
 * Read access is open to every campaign member. Write access (add/edit/
 * delete/transfer) is gated client-side on `isGm || playersCanAddLoot`, but
 * the backend is the final word on *whose* entries a player may touch (GMs
 * can touch anything; players may only modify entries they created) — a
 * player attempting to edit someone else's entry gets a 403 from the
 * server, which we simply surface via `err.message` rather than trying to
 * pre-compute ownership here.
 *
 * Gold amounts are JSON strings end-to-end (Decimal precision on the
 * backend) — this component never does arithmetic on them. Sums always come
 * from `loot-totals`; entries are displayed as-received.
 *
 * XP used to be totals-only (#389): a mistyped award could be made but never
 * unmade, because the individual awards were never listed. They are listed
 * now, like loot and gold, each with a delete — the same `xp` read and delete
 * the API had all along and nothing called.
 */

import { useEffect, useState } from "react";
import {
  createGold,
  createLoot,
  createXp,
  deleteGold,
  deleteLoot,
  deleteXp,
  fetchGold,
  fetchLedgerTotals,
  fetchLoot,
  fetchXp,
  transferLoot,
  updateLoot,
} from "../api/loot.js";

const EMPTY_TOTALS = {
  xp: { party_xp: 0, per_member: {} },
  loot: { party_pool: { count: 0, qty: 0 }, per_holder: {} },
  gold: { total: "0", party_fund: "0", per_member: {} },
};

function memberName(members, userId) {
  return members.find((m) => m.user_id === userId)?.display_name ?? "Unknown member";
}

function holderLabel(members, holderId, poolLabel) {
  return holderId ? memberName(members, holderId) : poolLabel;
}

/** "250 XP to the party" / "250 XP to Alice — for the dragon". */
function xpLabel(members, entry) {
  const who =
    entry.scope === "member"
      ? memberName(members, entry.member_user_id)
      : "the party";
  const note = entry.note ? ` — ${entry.note}` : "";
  return `${entry.amount} XP to ${who}${note}`;
}

/** Gold amounts are signed strings ("150", "-40.5") — style by sign without
 *  doing math on them. */
function GoldAmount({ value }) {
  const str = String(value ?? "0");
  const isNegative = str.trim().startsWith("-");
  return (
    <span className={isNegative ? "text-red-700 dark:text-red-400" : "text-green-700 dark:text-green-400"}>
      {isNegative ? str : `+${str}`}
    </span>
  );
}

export default function LootLedger({ campaignId, members, isGm, playersCanAddLoot }) {
  const canManage = isGm || playersCanAddLoot;

  const [loot, setLoot] = useState([]);
  const [xp, setXp] = useState([]);
  const [gold, setGold] = useState([]);
  const [totals, setTotals] = useState(EMPTY_TOTALS);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([
      fetchLoot(campaignId, { signal }),
      fetchXp(campaignId, { signal }),
      fetchGold(campaignId, { signal }),
      fetchLedgerTotals(campaignId, { signal }),
    ])
      .then(([l, x, g, t]) => {
        setLoot(l ?? []);
        setXp(x ?? []);
        setGold(g ?? []);
        setTotals(t ?? EMPTY_TOTALS);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [campaignId]);

  const refreshTotals = async () => {
    try {
      const t = await fetchLedgerTotals(campaignId);
      setTotals(t ?? EMPTY_TOTALS);
    } catch {
      // Best-effort — the entry itself already saved; a stale total isn't
      // worth surfacing as an action error.
    }
  };

  // ── Loot ────────────────────────────────────────────────────────────────
  const [holderFilter, setHolderFilter] = useState("all"); // all | party | <user_id>
  const [showLootForm, setShowLootForm] = useState(false);
  const [lootForm, setLootForm] = useState({
    name: "", qty: 1, est_value: "", currency: "", holder_user_id: "", notes: "",
  });
  const [savingLoot, setSavingLoot] = useState(false);
  const [lootFormError, setLootFormError] = useState(null);

  const [editingLootId, setEditingLootId] = useState(null);
  const [editLootForm, setEditLootForm] = useState({});
  const [savingLootEdit, setSavingLootEdit] = useState(false);

  const [transferringId, setTransferringId] = useState(null);
  const [transferTarget, setTransferTarget] = useState("");
  const [transferBusy, setTransferBusy] = useState(false);

  const filteredLoot = loot.filter((entry) => {
    if (holderFilter === "all") return true;
    if (holderFilter === "party") return !entry.holder_user_id;
    return entry.holder_user_id === holderFilter;
  });

  const resetLootForm = () =>
    setLootForm({ name: "", qty: 1, est_value: "", currency: "", holder_user_id: "", notes: "" });

  const handleCreateLoot = async (e) => {
    e.preventDefault();
    if (!lootForm.name.trim()) return;
    setSavingLoot(true);
    setLootFormError(null);
    try {
      const created = await createLoot(campaignId, {
        name: lootForm.name.trim(),
        qty: Number(lootForm.qty) || 1,
        est_value: lootForm.est_value.trim() || null,
        currency: lootForm.currency.trim() || null,
        holder_user_id: lootForm.holder_user_id || null,
        notes: lootForm.notes.trim() || null,
      });
      setLoot((prev) => [created, ...prev]);
      resetLootForm();
      setShowLootForm(false);
      refreshTotals();
    } catch (err) {
      setLootFormError(err.message);
    } finally {
      setSavingLoot(false);
    }
  };

  const startEditLoot = (entry) => {
    setEditingLootId(entry.id);
    setEditLootForm({
      name: entry.name,
      qty: entry.qty,
      est_value: entry.est_value ?? "",
      currency: entry.currency ?? "",
      notes: entry.notes ?? "",
    });
    setActionError(null);
  };

  const handleSaveLootEdit = async (e, lootId) => {
    e.preventDefault();
    setSavingLootEdit(true);
    setActionError(null);
    try {
      const updated = await updateLoot(campaignId, lootId, {
        name: editLootForm.name.trim(),
        qty: Number(editLootForm.qty) || 1,
        est_value: editLootForm.est_value.trim() || null,
        currency: editLootForm.currency.trim() || null,
        notes: editLootForm.notes.trim() || null,
      });
      setLoot((prev) => prev.map((l) => (l.id === lootId ? updated : l)));
      setEditingLootId(null);
    } catch (err) {
      setActionError(err.message);
    } finally {
      setSavingLootEdit(false);
    }
  };

  const handleDeleteLoot = async (lootId) => {
    if (!confirm("Delete this loot entry?")) return;
    setActionError(null);
    try {
      await deleteLoot(campaignId, lootId);
      setLoot((prev) => prev.filter((l) => l.id !== lootId));
      refreshTotals();
    } catch (err) {
      setActionError(err.message);
    }
  };

  const startTransfer = (entry) => {
    setTransferringId(entry.id);
    setTransferTarget(entry.holder_user_id ?? "");
    setActionError(null);
  };

  const handleTransfer = async (lootId) => {
    setTransferBusy(true);
    setActionError(null);
    try {
      const updated = await transferLoot(campaignId, lootId, transferTarget || null);
      setLoot((prev) => prev.map((l) => (l.id === lootId ? updated : l)));
      setTransferringId(null);
      refreshTotals();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setTransferBusy(false);
    }
  };

  // ── XP ──────────────────────────────────────────────────────────────────
  const [showXpForm, setShowXpForm] = useState(false);
  const [xpForm, setXpForm] = useState({ amount: "", scope: "party", member_user_id: "", note: "" });
  const [savingXp, setSavingXp] = useState(false);
  const [xpFormError, setXpFormError] = useState(null);

  const handleAwardXp = async (e) => {
    e.preventDefault();
    const amount = parseInt(xpForm.amount, 10);
    if (!Number.isFinite(amount)) {
      setXpFormError("Enter a whole number amount.");
      return;
    }
    if (xpForm.scope === "member" && !xpForm.member_user_id) {
      setXpFormError("Choose a member.");
      return;
    }
    setSavingXp(true);
    setXpFormError(null);
    try {
      const created = await createXp(campaignId, {
        amount,
        scope: xpForm.scope,
        member_user_id: xpForm.scope === "member" ? xpForm.member_user_id : null,
        note: xpForm.note.trim() || null,
      });
      setXp((prev) => [created, ...prev]);
      setXpForm({ amount: "", scope: "party", member_user_id: "", note: "" });
      setShowXpForm(false);
      await refreshTotals();
    } catch (err) {
      setXpFormError(err.message);
    } finally {
      setSavingXp(false);
    }
  };

  // Named in the confirm, because "delete this XP entry?" is unanswerable
  // when the list has four of them and only one is the typo.
  const handleDeleteXp = async (entry) => {
    if (!confirm(`Delete ${xpLabel(members, entry)}?`)) return;
    setActionError(null);
    try {
      await deleteXp(campaignId, entry.id);
      setXp((prev) => prev.filter((x) => x.id !== entry.id));
      await refreshTotals();
    } catch (err) {
      setActionError(err.message);
    }
  };

  // ── Gold ────────────────────────────────────────────────────────────────
  const [showGoldForm, setShowGoldForm] = useState(false);
  const [goldForm, setGoldForm] = useState({ amount: "", currency: "", description: "", member_user_id: "" });
  const [savingGold, setSavingGold] = useState(false);
  const [goldFormError, setGoldFormError] = useState(null);

  const handleAddGold = async (e) => {
    e.preventDefault();
    if (!goldForm.amount.trim()) return;
    setSavingGold(true);
    setGoldFormError(null);
    try {
      const created = await createGold(campaignId, {
        // Submitted as a string, matching the Decimal-backed API contract.
        amount: goldForm.amount.trim(),
        currency: goldForm.currency.trim() || null,
        description: goldForm.description.trim() || null,
        member_user_id: goldForm.member_user_id || null,
      });
      setGold((prev) => [created, ...prev]);
      setGoldForm({ amount: "", currency: "", description: "", member_user_id: "" });
      setShowGoldForm(false);
      await refreshTotals();
    } catch (err) {
      setGoldFormError(err.message);
    } finally {
      setSavingGold(false);
    }
  };

  const handleDeleteGold = async (goldId) => {
    if (!confirm("Delete this gold entry?")) return;
    setActionError(null);
    try {
      await deleteGold(campaignId, goldId);
      setGold((prev) => prev.filter((g) => g.id !== goldId));
      await refreshTotals();
    } catch (err) {
      setActionError(err.message);
    }
  };

  if (loading) {
    return (
      <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4">
        <p className="text-sm text-gray-500">Loading loot & XP…</p>
      </section>
    );
  }

  return (
    <section className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 p-4 space-y-6">
      <h3 className="font-semibold text-sm text-gray-700 dark:text-gray-300 uppercase tracking-wide">
        Loot & XP
      </h3>
      {error && <p className="text-sm text-red-700 dark:text-red-400">{error}</p>}
      {actionError && <p className="text-sm text-red-700 dark:text-red-400">{actionError}</p>}

      {/* ── Loot ────────────────────────────────────────────────────────── */}
      <div className="space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide">Loot</h4>
          <div className="flex items-center gap-2">
            <label htmlFor="loot-holder-filter" className="sr-only">Filter by holder</label>
            <select
              id="loot-holder-filter"
              value={holderFilter}
              onChange={(e) => setHolderFilter(e.target.value)}
              className="rounded-lg bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
            >
              <option value="all">All holders</option>
              <option value="party">Party pool</option>
              {members.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
              ))}
            </select>
            {canManage && !showLootForm && (
              <button
                type="button"
                onClick={() => setShowLootForm(true)}
                className="text-xs text-indigo-400 hover:text-indigo-300 transition"
              >
                + Add loot
              </button>
            )}
          </div>
        </div>

        {canManage && showLootForm && (
          <form onSubmit={handleCreateLoot} className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3 space-y-2">
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="Item name"
                value={lootForm.name}
                onChange={(e) => setLootForm((f) => ({ ...f, name: e.target.value }))}
                className="col-span-2 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                type="number"
                min="1"
                placeholder="Qty"
                value={lootForm.qty}
                onChange={(e) => setLootForm((f) => ({ ...f, qty: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                placeholder="Est. value"
                value={lootForm.est_value}
                onChange={(e) => setLootForm((f) => ({ ...f, est_value: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                placeholder="Currency (e.g. gp)"
                value={lootForm.currency}
                onChange={(e) => setLootForm((f) => ({ ...f, currency: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <select
                value={lootForm.holder_user_id}
                onChange={(e) => setLootForm((f) => ({ ...f, holder_user_id: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="">Party pool</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
                ))}
              </select>
            </div>
            <textarea
              placeholder="Notes (optional)"
              rows={2}
              value={lootForm.notes}
              onChange={(e) => setLootForm((f) => ({ ...f, notes: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500 resize-none"
            />
            {lootFormError && <p className="text-xs text-red-700 dark:text-red-400">{lootFormError}</p>}
            <div className="flex gap-2 justify-end">
              <button
                type="button"
                onClick={() => { setShowLootForm(false); setLootFormError(null); }}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingLoot}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {savingLoot ? "Saving…" : "Add"}
              </button>
            </div>
          </form>
        )}

        {filteredLoot.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-600">No loot recorded yet.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-gray-500 uppercase tracking-wide">
                <th className="pb-2 pr-2">Name</th>
                <th className="pb-2 pr-2">Qty</th>
                <th className="pb-2 pr-2">Value</th>
                <th className="pb-2 pr-2">Holder</th>
                <th className="pb-2 pr-2">Notes</th>
                {canManage && <th className="pb-2">Actions</th>}
              </tr>
            </thead>
            <tbody>
              {filteredLoot.map((entry) => (
                <tr key={entry.id} className="border-t border-gray-200 dark:border-gray-800">
                  {editingLootId === entry.id ? (
                    <td colSpan={canManage ? 6 : 5} className="py-2">
                      <form onSubmit={(e) => handleSaveLootEdit(e, entry.id)} className="flex flex-wrap items-center gap-2">
                        <input
                          required
                          value={editLootForm.name}
                          onChange={(e) => setEditLootForm((f) => ({ ...f, name: e.target.value }))}
                          className="w-32 rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        <input
                          type="number"
                          min="1"
                          value={editLootForm.qty}
                          onChange={(e) => setEditLootForm((f) => ({ ...f, qty: e.target.value }))}
                          className="w-16 rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        <input
                          placeholder="Value"
                          value={editLootForm.est_value}
                          onChange={(e) => setEditLootForm((f) => ({ ...f, est_value: e.target.value }))}
                          className="w-20 rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        <input
                          placeholder="Currency"
                          value={editLootForm.currency}
                          onChange={(e) => setEditLootForm((f) => ({ ...f, currency: e.target.value }))}
                          className="w-20 rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        <input
                          placeholder="Notes"
                          value={editLootForm.notes}
                          onChange={(e) => setEditLootForm((f) => ({ ...f, notes: e.target.value }))}
                          className="min-w-24 flex-1 rounded bg-gray-100 dark:bg-gray-800 px-2 py-1 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                        />
                        <button type="submit" disabled={savingLootEdit} className="text-xs text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition">
                          {savingLootEdit ? "…" : "Save"}
                        </button>
                        <button type="button" onClick={() => setEditingLootId(null)} className="text-xs text-gray-500 hover:text-gray-300 transition">
                          Cancel
                        </button>
                      </form>
                    </td>
                  ) : (
                    <>
                      <td className="py-1.5 pr-2">{entry.name}</td>
                      <td className="py-1.5 pr-2">{entry.qty}</td>
                      <td className="py-1.5 pr-2">
                        {entry.est_value ? `${entry.est_value}${entry.currency ? ` ${entry.currency}` : ""}` : "—"}
                      </td>
                      <td className="py-1.5 pr-2">{holderLabel(members, entry.holder_user_id, "Party pool")}</td>
                      <td className="py-1.5 pr-2 text-gray-500">{entry.notes ?? ""}</td>
                      {canManage && (
                        <td className="py-1.5">
                          {transferringId === entry.id ? (
                            <div className="flex items-center gap-1">
                              <label htmlFor={`transfer-${entry.id}`} className="sr-only">Transfer to</label>
                              <select
                                id={`transfer-${entry.id}`}
                                value={transferTarget}
                                onChange={(e) => setTransferTarget(e.target.value)}
                                className="rounded bg-gray-100 dark:bg-gray-800 px-1 py-0.5 text-xs focus:outline-none focus:ring-1 focus:ring-indigo-500"
                              >
                                <option value="">Party pool</option>
                                {members.map((m) => (
                                  <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
                                ))}
                              </select>
                              <button
                                type="button"
                                onClick={() => handleTransfer(entry.id)}
                                disabled={transferBusy}
                                className="text-xs text-indigo-400 hover:text-indigo-300 disabled:opacity-50 transition"
                              >
                                {transferBusy ? "…" : "Save"}
                              </button>
                              <button type="button" onClick={() => setTransferringId(null)} className="text-xs text-gray-500 hover:text-gray-300 transition">
                                Cancel
                              </button>
                            </div>
                          ) : (
                            <div className="flex items-center gap-2">
                              <button type="button" onClick={() => startTransfer(entry)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
                                Transfer
                              </button>
                              <button type="button" onClick={() => startEditLoot(entry)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
                                Edit
                              </button>
                              <button type="button" onClick={() => handleDeleteLoot(entry.id)} className="text-xs text-red-700 dark:text-red-400 hover:text-red-800 dark:hover:text-red-300 transition">
                                Delete
                              </button>
                            </div>
                          )}
                        </td>
                      )}
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* ── XP ──────────────────────────────────────────────────────────── */}
      <div className="space-y-3 border-t border-gray-200 dark:border-gray-800 pt-4">
        <div className="flex items-center justify-between">
          <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide">XP</h4>
          {canManage && !showXpForm && (
            <button type="button" onClick={() => setShowXpForm(true)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
              + Award XP
            </button>
          )}
        </div>

        <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3">
          <p className="text-sm">
            Party XP pool: <span className="font-medium">{totals.xp.party_xp}</span>
          </p>
          <p className="text-xs text-gray-500 mt-1">Splitting the party pool among members is up to the GM.</p>
        </div>

        {Object.keys(totals.xp.per_member).length > 0 && (
          <ul className="space-y-1">
            {Object.entries(totals.xp.per_member).map(([userId, xp]) => (
              <li key={userId} className="flex items-center justify-between text-sm">
                <span>{memberName(members, userId)}</span>
                <span className="font-medium">{xp} XP</span>
              </li>
            ))}
          </ul>
        )}

        {xp.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-600">No XP awarded yet.</p>
        ) : (
          <ul className="space-y-1.5">
            {xp.map((entry) => (
              <li key={entry.id} className="flex items-center justify-between gap-2 text-sm border-t border-gray-200 dark:border-gray-800 pt-1.5 first:border-t-0 first:pt-0">
                <div className="min-w-0">
                  <p className="truncate">{entry.note || "—"}</p>
                  <p className="text-xs text-gray-500">
                    {entry.scope === "member" ? memberName(members, entry.member_user_id) : "Party pool"}
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <span className="font-medium">{entry.amount} XP</span>
                  {canManage && (
                    <button
                      type="button"
                      onClick={() => handleDeleteXp(entry)}
                      aria-label={`Delete ${xpLabel(members, entry)}`}
                      className="text-xs text-red-700 dark:text-red-400 hover:text-red-800 dark:hover:text-red-300 transition"
                    >
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {canManage && showXpForm && (
          <form onSubmit={handleAwardXp} className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="number"
                required
                placeholder="Amount"
                value={xpForm.amount}
                onChange={(e) => setXpForm((f) => ({ ...f, amount: e.target.value }))}
                className="w-28 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <select
                value={xpForm.scope}
                onChange={(e) => setXpForm((f) => ({
                  ...f,
                  scope: e.target.value,
                  member_user_id: e.target.value === "party" ? "" : f.member_user_id,
                }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="party">Party</option>
                <option value="member">Member</option>
              </select>
              {xpForm.scope === "member" && (
                <select
                  value={xpForm.member_user_id}
                  onChange={(e) => setXpForm((f) => ({ ...f, member_user_id: e.target.value }))}
                  className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
                >
                  <option value="">Choose member…</option>
                  {members.map((m) => (
                    <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
                  ))}
                </select>
              )}
            </div>
            <input
              placeholder="Note (optional)"
              value={xpForm.note}
              onChange={(e) => setXpForm((f) => ({ ...f, note: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            {xpFormError && <p className="text-xs text-red-700 dark:text-red-400">{xpFormError}</p>}
            <div className="flex gap-2 justify-end">
              <button
                type="button"
                onClick={() => { setShowXpForm(false); setXpFormError(null); }}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingXp}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {savingXp ? "Saving…" : "Award"}
              </button>
            </div>
          </form>
        )}
      </div>

      {/* ── Gold ────────────────────────────────────────────────────────── */}
      <div className="space-y-3 border-t border-gray-200 dark:border-gray-800 pt-4">
        <div className="flex items-center justify-between">
          <h4 className="text-xs font-medium text-gray-500 uppercase tracking-wide">Gold</h4>
          {canManage && !showGoldForm && (
            <button type="button" onClick={() => setShowGoldForm(true)} className="text-xs text-indigo-400 hover:text-indigo-300 transition">
              + Add gold
            </button>
          )}
        </div>

        <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
          <p>Total: <span className="font-medium">{totals.gold.total}</span></p>
          <p>Party fund: <span className="font-medium">{totals.gold.party_fund}</span></p>
        </div>

        {Object.keys(totals.gold.per_member).length > 0 && (
          <ul className="space-y-1 text-sm">
            {Object.entries(totals.gold.per_member).map(([userId, amount]) => (
              <li key={userId} className="flex items-center justify-between">
                <span>{memberName(members, userId)}</span>
                <GoldAmount value={amount} />
              </li>
            ))}
          </ul>
        )}

        {canManage && showGoldForm && (
          <form onSubmit={handleAddGold} className="rounded-lg border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-950 p-3 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="number"
                step="any"
                required
                placeholder="Amount (+/-)"
                value={goldForm.amount}
                onChange={(e) => setGoldForm((f) => ({ ...f, amount: e.target.value }))}
                className="w-32 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <input
                placeholder="Currency (e.g. gp)"
                value={goldForm.currency}
                onChange={(e) => setGoldForm((f) => ({ ...f, currency: e.target.value }))}
                className="w-32 rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              <select
                value={goldForm.member_user_id}
                onChange={(e) => setGoldForm((f) => ({ ...f, member_user_id: e.target.value }))}
                className="rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
              >
                <option value="">Party fund</option>
                {members.map((m) => (
                  <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
                ))}
              </select>
            </div>
            <input
              placeholder="Description (optional)"
              value={goldForm.description}
              onChange={(e) => setGoldForm((f) => ({ ...f, description: e.target.value }))}
              className="w-full rounded-lg bg-gray-100 dark:bg-gray-800 px-3 py-2 text-sm placeholder-gray-400 dark:placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
            {goldFormError && <p className="text-xs text-red-700 dark:text-red-400">{goldFormError}</p>}
            <div className="flex gap-2 justify-end">
              <button
                type="button"
                onClick={() => { setShowGoldForm(false); setGoldFormError(null); }}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:border-gray-400 dark:hover:border-gray-500 transition"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingGold}
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
              >
                {savingGold ? "Saving…" : "Add"}
              </button>
            </div>
          </form>
        )}

        {gold.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-600">No gold ledger entries yet.</p>
        ) : (
          <ul className="space-y-1.5">
            {gold.map((entry) => (
              <li key={entry.id} className="flex items-center justify-between gap-2 text-sm border-t border-gray-200 dark:border-gray-800 pt-1.5 first:border-t-0 first:pt-0">
                <div className="min-w-0">
                  <p className="truncate">{entry.description || "—"}</p>
                  <p className="text-xs text-gray-500">{holderLabel(members, entry.member_user_id, "Party fund")}</p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <GoldAmount value={entry.amount} />
                  {entry.currency && <span className="text-xs text-gray-500">{entry.currency}</span>}
                  {canManage && (
                    <button type="button" onClick={() => handleDeleteGold(entry.id)} className="text-xs text-red-700 dark:text-red-400 hover:text-red-800 dark:hover:text-red-300 transition">
                      Delete
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
