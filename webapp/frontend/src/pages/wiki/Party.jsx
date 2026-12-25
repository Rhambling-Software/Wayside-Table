/**
 * The party (WIKI-12, lane 8 PR P5, #734; the drawing is lane6d `party`).
 * Redraws the old `LootLedger.jsx` as a wiki page and adds what only lived
 * server-side before it: parties and who has been in them, the home base,
 * where the party stands, and downtime (lane 8 PR 3, `app/routers/parties.py`).
 *
 * **One read per thing, kept while it reloads.** Each list (parties, loot, XP,
 * gold, reputation, downtime) is its own request with its own failure, so a
 * section that did not load says so in place (CA-179, SE-134's pattern) and
 * the rest of the page stays. A reload after a change keeps the old rows on
 * screen rather than dropping the page back to "Loading" — `useAsync` clears
 * its result while busy, which is right for a first read and wrong here.
 *
 * **Which party a row belongs to (D236).** The ledger's rows carry a
 * `party_id` since PR 3, but older rows and quick adds leave it empty, and D236
 * is explicit that "an unplaced character counts in the main party". So a row
 * with a party is that party's; a row without one belongs to the party its
 * character is in; and anything left is the main party's.
 *
 * **Removal is undone, never confirmed (D12).** The server hides a removed
 * line from its lists at once, so the page remembers what it removed this
 * visit and offers the Undo itself (loot, XP, gold all have `…/restore`).
 *
 * **Who may do what** mirrors the server rather than deciding anything: a GM
 * does everything; a player adds to the ledger only when the campaign allows
 * it (`players_can_add_loot`, CAMP-13) and changes only lines they added (D6);
 * a player logs downtime for their own characters, a GM approves it (IS-220).
 *
 * **Not built, for want of a server (say so rather than add one):**
 * "Allies and enemies" (IS-117) and the party's level (IS-115) have no backend
 * concept; an NPC or a place as a holder (IS-120) and "Make it a page"
 * (IS-119) need a page picker this page doesn't have yet; Handouts in the
 * margin are lane 8 P6's; "Who has been in it" is a list rather than the
 * drawing's bars over sessions, because sessions have no numbers yet (lane 1's
 * finding) and the bars are drawn against them.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Choices,
  Chip,
  ChipButton,
  Doc,
  Field,
  Form,
  FormActions,
  InlineError,
  List,
  Modal,
  Section,
  SectionBoundary,
  Select,
  Table,
  Textarea,
  useAsync,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchCampaign } from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import {
  createGold,
  createLoot,
  createXp,
  deleteGold,
  deleteLoot,
  deleteXp,
  fetchGold,
  fetchLoot,
  fetchXp,
  restoreGold,
  restoreLoot,
  restoreXp,
  transferLoot,
  updateLoot,
} from "../../api/loot.js";
import {
  addPartyMember,
  approveDowntime,
  createParty,
  deleteDowntime,
  deleteParty,
  deleteReputation,
  fetchDowntime,
  fetchParties,
  fetchReputation,
  leavePartyMember,
  logDowntime,
  recordReputation,
  restoreDowntime,
  restoreReputation,
  updateDowntime,
  updateParty,
  updatePartyMember,
  updateReputation,
} from "../../api/parties.js";
import { fetchQuestPages } from "../../api/planning.js";
import { PARTY, WIKI } from "../../vocabulary.js";
import { whyNot } from "../../utils/plainError.js";
import { ArticlePicker } from "../prep/tools/ArticlePicker.jsx";
import "./Article.css";
import WhereParty from "./WhereParty.jsx";
import "./Party.css";

const LEAVE_REASONS = [
  { value: "swapped", label: "Swapped characters" },
  { value: "left", label: "Left" },
  { value: "retired", label: "Retired" },
  { value: "died", label: "Died" },
  { value: "captured", label: "Captured" },
];
const REASON_WORD = {
  joined: "Joined",
  swapped: "Swapped",
  left: "Left",
  retired: "Retired",
  died: "Died",
  captured: "Captured",
};
const ROLE_WORD = { companion: "Companion", hireling: "Hireling", mount: "Mount", vehicle: "Vehicle" };

/* ── Small helpers ────────────────────────────────────────────────────── */

/**
 * A read that keeps its last answer while it reloads. `data` is null until
 * the first answer; `failed` is true only when the latest read failed.
 */
function useKept(fetcher, campaignId) {
  const [state, setState] = useState({ data: null, failed: false, loaded: false });
  const read = useCallback(
    () =>
      fetcher(campaignId).then(
        (data) => ({ data, failed: false, loaded: true }),
        () => null,
      ),
    [fetcher, campaignId],
  );
  const reload = useCallback(async () => {
    const next = await read();
    setState((s) => next ?? { ...s, failed: true, loaded: true });
  }, [read]);
  useEffect(() => {
    let alive = true;
    read().then((next) => {
      if (alive) setState((s) => next ?? { ...s, failed: true, loaded: true });
    });
    return () => {
      alive = false;
    };
  }, [read]);
  return { ...state, reload };
}

function sessionName(s) {
  if (!s) return null;
  if (s.number != null) return `Session ${s.number}`;
  return s.title || "A session";
}

function sessionWord(id, number, sessions) {
  if (number != null) return `Session ${number}`;
  if (!id) return null;
  return sessionName(sessions.find((s) => s.id === id));
}

function signed(n) {
  const v = Number(n) || 0;
  const abs = Math.abs(v).toLocaleString("en-GB", { maximumFractionDigits: 2 });
  return v < 0 ? `−${abs}` : `+${abs}`;
}

/**
 * Gold totals, one per coin. Rows in sp and gp are never added together; a
 * row with no coin named is its own bucket, shown with no unit.
 */
function coinTotals(rows) {
  const out = new Map();
  for (const g of rows) {
    const coin = (g.currency ?? "").trim();
    out.set(coin, (out.get(coin) ?? 0) + (Number(g.amount) || 0));
  }
  return out;
}

function coinText(totals) {
  if (!totals || totals.size === 0) return "0";
  return [...totals].map(([coin, n]) => (coin ? `${plain(n)} ${coin}` : plain(n))).join(" · ");
}

function plain(n) {
  return (Number(n) || 0).toLocaleString("en-GB", { maximumFractionDigits: 2 });
}

function memberName(m) {
  if (m.kind === "character") return m.character?.name ?? "Someone";
  return m.page?.title ?? "Someone";
}

/** characterId → the party they are in now (else the last one they left). */
function partyOfCharacters(parties) {
  const now = new Map();
  const before = new Map();
  for (const p of parties) {
    for (const m of p.members) {
      if (m.kind !== "character" || !m.character) continue;
      (m.current ? now : before).set(m.character.id, p.id);
    }
  }
  return (id) => now.get(id) ?? before.get(id) ?? null;
}

function SessionSelect({ sessions, value, onChange, label = "Session" }) {
  return (
    <Select
      label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      options={[{ value: "", label: "Between sessions" }, ...sessions.map((s) => ({ value: s.id, label: sessionName(s) }))]}
    />
  );
}

/* ── The party at a glance ────────────────────────────────────────────── */

function Overview({ campaignId, party, fund, poolXp, quests }) {
  const current = party.members.filter((m) => m.current);
  return (
    <section className="sec sec--first pty-sum" aria-label={party.name}>
      <div className="pty-sum__grid">
        <div className="pty-sum__cell">
          <span className="label">Home base</span>
          <div className="pty-sum__big">
            {party.home ? <Link to={`/campaigns/${campaignId}/wiki/${party.home.id}`}>{party.home.title}</Link> : "—"}
          </div>
        </div>
        <div className="pty-sum__cell">
          <span className="label">Party fund</span>
          <div className="pty-sum__big tnum">{coinText(fund)}</div>
        </div>
        <div className="pty-sum__cell">
          <span className="label">XP in the party’s pool</span>
          <div className="pty-sum__big tnum">{plain(poolXp)}</div>
        </div>
      </div>
      <div>
        <span className="label">Members</span>
        {current.length === 0 ? (
          <p className="muted">Nobody yet.</p>
        ) : (
          <ul className="pty-who">
            {current.map((m) => (
              <li key={m.id}>
                {m.character?.page || m.page ? (
                  <Link to={`/campaigns/${campaignId}/wiki/${(m.character?.page ?? m.page).id}`}>{memberName(m)}</Link>
                ) : (
                  <b>{memberName(m)}</b>
                )}
                {m.character?.pronouns && <span className="faint"> ({m.character.pronouns})</span>}
                {m.role !== "member" && (
                  <span className="faint">
                    {" "}
                    · {ROLE_WORD[m.role] ?? m.role}
                    {m.of_character ? ` of ${m.of_character.name}` : ""}
                  </span>
                )}
                {m.character?.player && <span className="faint"> · {m.character.player.name}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
      {quests.length > 0 && (
        <div>
          <span className="label">Active quests</span>
          <ul className="pty-who">
            {quests.map((q) => (
              <li key={q.id}>
                <Link to={`/campaigns/${campaignId}/wiki/${q.id}`}>{q.title}</Link>
                {q.player_summary && <span className="faint"> · {q.player_summary}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/* ── What we carry ────────────────────────────────────────────────────── */

function holderOptions(characters) {
  return [
    { value: "", label: "The party pool" },
    ...characters.map((c) => ({ value: c.id, label: c.name })),
  ];
}

function holderOf(characterId) {
  return characterId ? { kind: "character", character_id: characterId } : { kind: "pool" };
}

function AddLootForm({ campaignId, partyId, characters, sessions, onDone, onCancel }) {
  const [name, setName] = useState("");
  const [qty, setQty] = useState(1);
  const [value, setValue] = useState("");
  const [holder, setHolder] = useState("");
  const [session, setSession] = useState("");
  const [notes, setNotes] = useState("");
  const create = useAsync(async () => {
    await createLoot(campaignId, {
      name: name.trim(),
      qty: Number(qty) || 1,
      est_value: value.trim() || null,
      party_id: partyId,
      holder: holderOf(holder),
      session_id: session || null,
      notes: notes.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) create.run();
      }}
    >
      <Field label="What" required value={name} onChange={(e) => setName(e.target.value)} />
      <Field label="How many" type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      <Field label="Worth" value={value} onChange={(e) => setValue(e.target.value)} />
      <Select label="Who holds it" value={holder} onChange={(e) => setHolder(e.target.value)} options={holderOptions(characters)} />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} label="Found in" />
      <Textarea label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      {create.failed && <InlineError onRetry={create.retry}>It didn’t save. {create.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={create.busy} why={!name.trim() ? "Say what it is." : undefined}>
          Add it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function GiveForm({ campaignId, item, characters, onDone, onCancel }) {
  const [target, setTarget] = useState(item.holder?.kind === "character" ? "" : characters[0]?.id ?? "");
  const give = useAsync(async () => {
    await transferLoot(campaignId, item.id, holderOf(target));
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        give.run();
      }}
    >
      <Select label="Give it to" value={target} onChange={(e) => setTarget(e.target.value)} options={holderOptions(characters)} />
      {give.failed && <InlineError onRetry={give.retry}>It didn’t save. {give.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={give.busy}>
          Give it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function EditLootForm({ campaignId, item, onDone, onCancel }) {
  const [name, setName] = useState(item.name);
  const [qty, setQty] = useState(item.qty);
  const [value, setValue] = useState(item.est_value ?? "");
  const [notes, setNotes] = useState(item.notes ?? "");
  const save = useAsync(async () => {
    await updateLoot(campaignId, item.id, {
      name: name.trim(),
      qty: Number(qty) || 1,
      est_value: value.trim() || null,
      notes: notes.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) save.run();
      }}
    >
      <Field label="What" required value={name} onChange={(e) => setName(e.target.value)} />
      <Field label="How many" type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      <Field label="Worth" value={value} onChange={(e) => setValue(e.target.value)} />
      <Textarea label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>It didn’t save. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={!name.trim() ? "Say what it is." : undefined}>
          Save
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** Removed lines this visit, each with its Undo (D12). */
function Removed({ items, onUndo }) {
  return items.map((r) => (
    <Banner
      key={r.id}
      kind="quiet"
      title={`${r.label} was removed`}
      actions={
        <Button size="sm" busy={r.busy} onClick={() => onUndo(r)}>
          Undo
        </Button>
      }
    >
      {r.failed ? "It didn’t come back. Try again." : null}
    </Banner>
  ));
}

/**
 * Remove-with-undo for one kind of ledger row. `remove(id)` and
 * `restore(id)` are the API calls; `reload` refreshes the list after either.
 */
function useRemoval(remove, restore, reload) {
  const [removed, setRemoved] = useState([]);
  const [error, setError] = useState(null);
  const drop = async (id, label) => {
    setError(null);
    try {
      await remove(id);
      setRemoved((rs) => [...rs.filter((r) => r.id !== id), { id, label }]);
      await reload();
    } catch (e) {
      setError(e?.message || "It didn’t save.");
    }
  };
  const undo = async (r) => {
    setRemoved((rs) => rs.map((x) => (x.id === r.id ? { ...x, busy: true, failed: false } : x)));
    try {
      await restore(r.id);
      setRemoved((rs) => rs.filter((x) => x.id !== r.id));
      await reload();
    } catch {
      setRemoved((rs) => rs.map((x) => (x.id === r.id ? { ...x, busy: false, failed: true } : x)));
    }
  };
  return { removed, error, drop, undo };
}

function Ledger({ campaignId, party, rows, failed, retry, characters, sessions, canAdd, canChange, reload }) {
  const [modal, setModal] = useState(null); // { kind: "add" | "give" | "edit", item? }
  const [filter, setFilter] = useState("all");
  const { removed, error, drop, undo } = useRemoval(
    (id) => deleteLoot(campaignId, id),
    (id) => restoreLoot(campaignId, id),
    reload,
  );
  const close = () => setModal(null);
  const afterChange = async () => {
    close();
    await reload();
  };

  const notable = rows.filter((l) => l.page);
  const shown = rows.filter((l) => {
    if (filter === "all") return true;
    if (filter === "pool") return !l.holder || l.holder.kind === "pool";
    return l.holder?.character_id === filter;
  });
  const anyActions = shown.some(canChange);

  return (
    <Section
      title="What we carry"
      head={
        canAdd && (
          <Button size="sm" onClick={() => setModal({ kind: "add" })}>
            Add something
          </Button>
        )
      }
    >
      {failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load what the party carries" actions={<Button onClick={retry}>Try again</Button>}>
          Nothing in it has changed.
        </Banner>
      )}
      {notable.length > 0 && (
        <>
          <span className="label">Notable items · {notable.length}</span>
          <ul className="pty-who">
            {notable.map((l) => (
              <li key={l.id}>
                <Link to={`/campaigns/${campaignId}/wiki/${l.page.id}`}>{l.page.title}</Link>
                <span className="faint"> · {l.holder?.name ?? "The party pool"}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {rows.length === 0 && !failed ? (
        <p className="muted">Nothing yet.</p>
      ) : (
        rows.length > 0 && (
          <>
            <div className="pty-filter">
              <Select
                label="Held by"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                options={[
                  { value: "all", label: "Everyone" },
                  { value: "pool", label: "The party pool" },
                  ...characters.map((c) => ({ value: c.id, label: c.name })),
                ]}
              />
            </div>
            <Table
              aria-label={`What ${party.name} carries`}
              columns={[
                { key: "name", label: "Item" },
                { key: "qty", label: "How many", align: "right" },
                { key: "worth", label: "Worth" },
                { key: "holder", label: "Held by" },
                ...(anyActions ? [{ key: "actions", label: <span className="sr-only">Changes</span> }] : []),
              ]}
              rows={shown.map((l) => ({
                id: l.id,
                name: (
                  <>
                    {l.page ? <Link to={`/campaigns/${campaignId}/wiki/${l.page.id}`}>{l.name}</Link> : l.name}
                    {l.notes && <span className="pty-note">{l.notes}</span>}
                  </>
                ),
                qty: <span className="tnum">{l.qty}</span>,
                worth: l.est_value ?? "—",
                holder: l.holder?.kind === "character" || l.holder?.kind === "npc" || l.holder?.kind === "place" ? l.holder.name ?? "Someone" : "The party pool",
                actions: canChange(l) && (
                  <span className="pty-acts">
                    <Button size="sm" variant="ghost" onClick={() => setModal({ kind: "give", item: l })} aria-label={`Give ${l.name}`}>
                      Give
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setModal({ kind: "edit", item: l })} aria-label={`Change ${l.name}`}>
                      Change
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => drop(l.id, l.name)} aria-label={`Remove ${l.name}`}>
                      Remove
                    </Button>
                  </span>
                ),
              }))}
              stack
              rowKey={(r) => r.id}
            />
          </>
        )
      )}
      {error && <InlineError>It didn’t save. {error}</InlineError>}
      <Removed items={removed} onUndo={undo} />
      <Modal
        open={Boolean(modal)}
        onClose={close}
        title={modal?.kind === "add" ? "Add something" : modal?.kind === "give" ? `Give ${modal.item.name}` : `Change ${modal?.item?.name ?? ""}`}
      >
        {modal?.kind === "add" && (
          <AddLootForm campaignId={campaignId} partyId={party.id} characters={characters} sessions={sessions} onDone={afterChange} onCancel={close} />
        )}
        {modal?.kind === "give" && (
          <GiveForm campaignId={campaignId} item={modal.item} characters={characters} onDone={afterChange} onCancel={close} />
        )}
        {modal?.kind === "edit" && <EditLootForm campaignId={campaignId} item={modal.item} onDone={afterChange} onCancel={close} />}
      </Modal>
    </Section>
  );
}

/* ── XP and gold ──────────────────────────────────────────────────────── */

function AwardForm({ campaignId, partyId, characters, sessions, onDone, onCancel }) {
  const [to, setTo] = useState("");
  const [amount, setAmount] = useState("");
  const [session, setSession] = useState("");
  const [note, setNote] = useState("");
  const award = useAsync(async () => {
    await createXp(campaignId, {
      amount: Number(amount) || 0,
      scope: to ? "member" : "party",
      character_id: to || null,
      party_id: partyId,
      session_id: session || null,
      note: note.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (amount) award.run();
      }}
    >
      <Select
        label="To"
        value={to}
        onChange={(e) => setTo(e.target.value)}
        options={[{ value: "", label: "The whole party" }, ...characters.map((c) => ({ value: c.id, label: c.name }))]}
      />
      <Field label="XP" type="number" required value={amount} onChange={(e) => setAmount(e.target.value)} />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} />
      <Field label="What it was for" value={note} onChange={(e) => setNote(e.target.value)} />
      {award.failed && <InlineError onRetry={award.retry}>It didn’t save. {award.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={award.busy} why={!amount ? "Say how much." : undefined}>
          Award it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function GoldForm({ campaignId, partyId, characters, sessions, onDone, onCancel }) {
  const [whose, setWhose] = useState("");
  const [way, setWay] = useState("in");
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState("");
  const [session, setSession] = useState("");
  const [description, setDescription] = useState("");
  const add = useAsync(async () => {
    const n = Math.abs(Number(amount) || 0);
    await createGold(campaignId, {
      amount: String(way === "out" ? -n : n),
      currency: currency.trim() || null,
      character_id: whose || null,
      party_id: partyId,
      session_id: session || null,
      description: description.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (amount) add.run();
      }}
    >
      <Select
        label="In or out"
        value={way}
        onChange={(e) => setWay(e.target.value)}
        options={[
          { value: "in", label: "In" },
          { value: "out", label: "Out" },
        ]}
      />
      <Field label="How much" type="number" min={0} step="any" required value={amount} onChange={(e) => setAmount(e.target.value)} />
      <Field label="Coin" value={currency} placeholder="gp" onChange={(e) => setCurrency(e.target.value)} />
      <Select label="Whose" value={whose} onChange={(e) => setWhose(e.target.value)} options={[{ value: "", label: "The party fund" }, ...characters.map((c) => ({ value: c.id, label: c.name }))]} />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} />
      <Field label="What for" value={description} onChange={(e) => setDescription(e.target.value)} />
      {add.failed && <InlineError onRetry={add.retry}>It didn’t save. {add.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={add.busy} why={!amount ? "Say how much." : undefined}>
          Add it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function XpAndGold({ campaignId, party, xp, gold, failed, retry, characters, sessions, canAdd, canChange, reload, gm }) {
  const [modal, setModal] = useState(null); // "xp" | "gold"
  const xpRemoval = useRemoval((id) => deleteXp(campaignId, id), (id) => restoreXp(campaignId, id), reload);
  const goldRemoval = useRemoval((id) => deleteGold(campaignId, id), (id) => restoreGold(campaignId, id), reload);
  const close = () => setModal(null);
  const afterChange = async () => {
    close();
    await reload();
  };
  // Someone who has left the party is still named on what they were given.
  const named = new Map([...xp, ...gold].filter((r) => r.character_name).map((r) => [r.character_id, r.character_name]));
  const nameOf = (id) => characters.find((c) => c.id === id)?.name ?? named.get(id) ?? "Someone";

  const xpEach = new Map();
  let xpPool = 0;
  for (const x of xp) {
    if (x.character_id) xpEach.set(x.character_id, (xpEach.get(x.character_id) ?? 0) + x.amount);
    else xpPool += x.amount;
  }
  const byCharacter = new Map();
  for (const g of gold) {
    if (!g.character_id) continue;
    byCharacter.set(g.character_id, [...(byCharacter.get(g.character_id) ?? []), g]);
  }
  const goldEach = new Map([...byCharacter].map(([id, rows]) => [id, coinTotals(rows)]));
  const all = coinTotals(gold);
  const fund = coinTotals(gold.filter((g) => !g.character_id));

  return (
    <Section title="XP and gold">
      {failed && (
        <Banner kind="warn" title="XP and gold didn’t load" actions={<Button onClick={retry}>Try again</Button>}>
          Nothing in them has changed.
        </Banner>
      )}
      <div className="pty-two">
        <div>
          <div className="pty-two__head">
            <h3>XP</h3>
            {gm && (
              <Button size="sm" onClick={() => setModal("xp")}>
                Award XP
              </Button>
            )}
          </div>
          <div className="pty-fig">
            <p className="pty-total">
              <b className="tnum">{plain(xpPool)} XP</b> in the party’s pool
            </p>
            {xp.length > 0 && (
              <Button size="sm" variant="ghost" aria-label="XP history" onClick={() => setModal("xpHistory")}>
                History
              </Button>
            )}
          </div>
          {xpEach.size > 0 && (
            <p className="faint pty-each">
              Each: {[...xpEach].map(([id, n]) => `${nameOf(id)} ${plain(n)}`).join(" · ")}
            </p>
          )}
          {xp.length === 0 && <p className="muted">No XP yet.</p>}
          {modal !== "xpHistory" && xpRemoval.error && <InlineError>It didn’t save. {xpRemoval.error}</InlineError>}
          {modal !== "xpHistory" && <Removed items={xpRemoval.removed} onUndo={xpRemoval.undo} />}
        </div>
        <div>
          <div className="pty-two__head">
            <h3>Gold</h3>
            {canAdd && (
              <Button size="sm" onClick={() => setModal("gold")}>
                Add gold
              </Button>
            )}
          </div>
          <div className="pty-fig">
            <p className="pty-total">
              <b className="tnum">{coinText(all)}</b> in all; <b className="tnum">{coinText(fund)}</b> in the party fund
            </p>
            {gold.length > 0 && (
              <Button size="sm" variant="ghost" aria-label="Gold history" onClick={() => setModal("goldHistory")}>
                History
              </Button>
            )}
          </div>
          {goldEach.size > 0 && (
            <p className="faint pty-each">
              Each: {[...goldEach].map(([id, totals]) => `${nameOf(id)} ${coinText(totals)}`).join("; ")}
            </p>
          )}
          {gold.length === 0 && <p className="muted">No gold yet.</p>}
          {modal !== "goldHistory" && goldRemoval.error && <InlineError>It didn’t save. {goldRemoval.error}</InlineError>}
          {modal !== "goldHistory" && <Removed items={goldRemoval.removed} onUndo={goldRemoval.undo} />}
        </div>
      </div>
      {/* The full history, on request (#1020): the page keeps the figures. The
          rows are the ones the page listed before, newest first (the server's
          order), with the same Remove; Undo shows here while this is open. */}
      <Modal
        open={modal === "xpHistory" || modal === "goldHistory"}
        onClose={close}
        title={modal === "goldHistory" ? "Gold history" : "XP history"}
        actions={<Button onClick={close}>Close</Button>}
      >
        {modal === "xpHistory" && (
          <>
            <ul className="pty-moves">
              {xp.map((x) => (
                <li key={x.id}>
                  <span className="pty-moves__what">
                    {x.character_id ? nameOf(x.character_id) : "The party"}
                    {x.note ? ` · ${x.note}` : ""}
                    {x.session_id ? <span className="faint"> · {sessionWord(x.session_id, null, sessions)}</span> : null}
                  </span>
                  <span className="tnum">{plain(x.amount)}</span>
                  {gm && (
                    <Button size="sm" variant="ghost" aria-label={`Remove ${plain(x.amount)} XP`} onClick={() => xpRemoval.drop(x.id, `${plain(x.amount)} XP`)}>
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {xpRemoval.error && <InlineError>It didn’t save. {xpRemoval.error}</InlineError>}
            <Removed items={xpRemoval.removed} onUndo={xpRemoval.undo} />
          </>
        )}
        {modal === "goldHistory" && (
          <>
            <ul className="pty-moves">
              {gold.map((g) => (
                <li key={g.id}>
                  <span className="pty-moves__what">
                    {g.description || (g.character_id ? nameOf(g.character_id) : "The party fund")}
                    {g.description && g.character_id ? <span className="faint"> · {nameOf(g.character_id)}</span> : null}
                    {g.session_id ? <span className="faint"> · {sessionWord(g.session_id, null, sessions)}</span> : null}
                  </span>
                  <span className={`tnum ${Number(g.amount) < 0 ? "pty-out" : "pty-in"}`}>
                    {signed(g.amount)}
                    {g.currency ? ` ${g.currency}` : ""}
                  </span>
                  {canChange(g) && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Remove ${signed(g.amount)}${g.currency ? ` ${g.currency}` : ""}`}
                      onClick={() => goldRemoval.drop(g.id, `${signed(g.amount)}${g.currency ? ` ${g.currency}` : ""}`)}
                    >
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {goldRemoval.error && <InlineError>It didn’t save. {goldRemoval.error}</InlineError>}
            <Removed items={goldRemoval.removed} onUndo={goldRemoval.undo} />
          </>
        )}
      </Modal>
      <Modal open={modal === "xp" || modal === "gold"} onClose={close} title={modal === "xp" ? "Award XP" : "Add gold"}>
        {modal === "xp" && (
          <AwardForm campaignId={campaignId} partyId={party.id} characters={characters} sessions={sessions} onDone={afterChange} onCancel={close} />
        )}
        {modal === "gold" && (
          <GoldForm campaignId={campaignId} partyId={party.id} characters={characters} sessions={sessions} onDone={afterChange} onCancel={close} />
        )}
      </Modal>
    </Section>
  );
}

/* ── Downtime ─────────────────────────────────────────────────────────── */

const OWN_ACTIVITY = "__own__";

function DowntimeForm({ campaignId, loggable, activities, sessions, onDone, onCancel }) {
  const [characterId, setCharacterId] = useState(loggable[0]?.id ?? "");
  const [picked, setPicked] = useState(activities.length ? activities[0] : OWN_ACTIVITY);
  const [own, setOwn] = useState("");
  const [days, setDays] = useState(1);
  const [session, setSession] = useState("");
  const [note, setNote] = useState("");
  const activity = picked === OWN_ACTIVITY ? own.trim() : picked;
  const log = useAsync(async () => {
    await logDowntime(campaignId, {
      character_id: characterId,
      activity,
      days: Number(days) || 0,
      session_id: session || null,
      note: note.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (activity && characterId) log.run();
      }}
    >
      {loggable.length > 1 && (
        <Select label="Who" value={characterId} onChange={(e) => setCharacterId(e.target.value)} options={loggable.map((c) => ({ value: c.id, label: c.name }))} />
      )}
      {activities.length > 0 && (
        <Select
          label="What they did"
          value={picked}
          onChange={(e) => setPicked(e.target.value)}
          options={[...activities.map((a) => ({ value: a, label: a })), { value: OWN_ACTIVITY, label: "Something else" }]}
        />
      )}
      {picked === OWN_ACTIVITY && (
        <Field label={activities.length ? "Something else" : "What they did"} required value={own} onChange={(e) => setOwn(e.target.value)} />
      )}
      <Field label="Days" type="number" min={0} value={days} onChange={(e) => setDays(e.target.value)} />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} label="After" />
      <Textarea label="Notes" value={note} onChange={(e) => setNote(e.target.value)} />
      {log.failed && <InlineError onRetry={log.retry}>It didn’t save. {log.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={log.busy} why={!activity ? "Say what they did." : undefined}>
          Log it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** A GM edits any entry and can approve it in the same step; a player edits their own while it waits. */
function DowntimeEditForm({ campaignId, entry, sessions, gm, onDone, onCancel }) {
  const [activity, setActivity] = useState(entry.activity ?? "");
  const [days, setDays] = useState(entry.days ?? 0);
  const [session, setSession] = useState(entry.session_id ?? "");
  const [note, setNote] = useState(entry.note ?? "");
  const [approve, setApprove] = useState(false);
  const approveRef = useRef(false);
  const save = useAsync(async () => {
    await updateDowntime(campaignId, entry.id, {
      activity: activity.trim(),
      days: Number(days) || 0,
      session_id: session || null,
      note: note.trim() || null,
    });
    if (approveRef.current) await approveDowntime(campaignId, entry.id);
    onDone();
  });
  const canApprove = gm && entry.status === "pending";
  const submit = (withApproval) => {
    approveRef.current = withApproval;
    setApprove(withApproval);
    return activity.trim();
  };
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (submit(false)) save.run();
      }}
    >
      <Field label="What they did" required value={activity} onChange={(e) => setActivity(e.target.value)} />
      <Field label="Days" type="number" min={0} value={days} onChange={(e) => setDays(e.target.value)} />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} label="After" />
      <Textarea label="Notes" value={note} onChange={(e) => setNote(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>It didn’t save. {save.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy && !approve} why={!activity.trim() ? "Say what they did." : undefined}>
          Save
        </Button>
        {canApprove && (
          <Button
            busy={save.busy && approve}
            why={!activity.trim() ? "Say what they did." : undefined}
            onClick={() => {
              if (submit(true)) save.run();
            }}
          >
            Save and approve
          </Button>
        )}
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** The latest session the group has played, by its number, else by its date. */
function latestPlayed(sessions) {
  const played = sessions.filter((s) => s.status === "completed");
  const at = (s) => Date.parse(s.end_time || s.confirmed_time || "") || 0;
  return played.sort((a, b) => (b.number ?? 0) - (a.number ?? 0) || at(b) - at(a))[0] ?? null;
}

function Downtime({ campaignId, data, failed, retry, partyCharacterIds, loggable, gm, sessions, reload }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [approving, setApproving] = useState(null);
  const [error, setError] = useState(null);
  const { removed, error: removeError, drop, undo } = useRemoval(
    (id) => deleteDowntime(campaignId, id),
    (id) => restoreDowntime(campaignId, id),
    reload,
  );
  const entries = (data?.entries ?? []).filter((e) => !e.character || partyCharacterIds.has(e.character.id));
  // What the server will accept: a GM changes any entry; a player only their
  // own character's, and only while it waits for a GM.
  const own = new Set(loggable.map((c) => c.id));
  const canChange = (e) => gm || (e.status === "pending" && e.character != null && own.has(e.character.id));
  // Days since the latest played session, per character: the server's totals
  // for that gap, approved days with the ones still waiting kept apart.
  const latest = latestPlayed(sessions);
  const since = (data?.totals ?? [])
    .filter((t) => latest && t.session_id === latest.id && partyCharacterIds.has(t.character_id))
    .map((t) => {
      const who = entries.find((e) => e.character?.id === t.character_id)?.character;
      return { id: t.character_id, name: who?.name ?? "Someone", days: t.days, pending: t.pending_days ?? 0 };
    });
  const approve = async (e) => {
    setApproving(e.id);
    setError(null);
    try {
      await approveDowntime(campaignId, e.id);
      await reload();
    } catch (err) {
      setError(err?.message || "It didn’t save.");
    } finally {
      setApproving(null);
    }
  };

  return (
    <Section
      title="Downtime"
      head={
        loggable.length > 0 && (
          <Button size="sm" onClick={() => setOpen(true)}>
            Log downtime
          </Button>
        )
      }
    >
      {failed && (
        <Banner kind="warn" title="Downtime didn’t load" actions={<Button onClick={retry}>Try again</Button>}>
          Nothing in it has changed.
        </Banner>
      )}
      {entries.length === 0 && !failed ? (
        <p className="muted">Nothing logged yet.</p>
      ) : (
        <>
          {since.length > 0 && (
            <p className="faint pty-each">
              Days since {sessionName(latest)}:{" "}
              {since.map((d) => `${d.name} ${d.days}${d.pending > 0 ? ` (+${d.pending} waiting)` : ""}`).join(" · ")}
            </p>
          )}
          <List className="pty-dt">
            {entries.map((e) => (
              <li key={e.id}>
                <div className="list__main">
                  <div className="list__title">
                    {e.character?.name ?? "Someone"} · {e.activity}
                  </div>
                  <div className="list__sub">
                    {e.days} day{e.days === 1 ? "" : "s"}
                    {e.session_id ? ` · after ${sessionWord(e.session_id, e.session_number, sessions)}` : ""}
                    {e.note ? ` · ${e.note}` : ""}
                  </div>
                </div>
                <span className="list__end">
                  {e.status === "pending" ? (
                    gm ? (
                      <Button size="sm" busy={approving === e.id} onClick={() => approve(e)} aria-label={`Approve ${e.character?.name ?? "this"}: ${e.activity}`}>
                        Approve
                      </Button>
                    ) : (
                      <Chip kind="warn">Waiting for the GM</Chip>
                    )
                  ) : (
                    <Chip>Approved</Chip>
                  )}
                  {canChange(e) && (
                    <>
                      <Button size="sm" variant="ghost" onClick={() => setEditing(e)} aria-label={`Edit ${e.character?.name ?? "this"}: ${e.activity}`}>
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => drop(e.id, `${e.character?.name ?? "Downtime"}: ${e.activity}`)}
                        aria-label={`Remove ${e.character?.name ?? "this"}: ${e.activity}`}
                      >
                        Remove
                      </Button>
                    </>
                  )}
                </span>
              </li>
            ))}
          </List>
        </>
      )}
      <Removed items={removed} onUndo={undo} />
      {(error || removeError) && <InlineError>It didn’t save. {error || removeError}</InlineError>}
      <Modal open={open} onClose={() => setOpen(false)} title="Logging downtime">
        {open && (
          <DowntimeForm
            campaignId={campaignId}
            loggable={loggable}
            activities={data?.activities ?? []}
            sessions={sessions}
            onDone={async () => {
              setOpen(false);
              await reload();
            }}
            onCancel={() => setOpen(false)}
          />
        )}
      </Modal>
      <Modal open={Boolean(editing)} onClose={() => setEditing(null)} title="Changing downtime">
        {editing && (
          <DowntimeEditForm
            campaignId={campaignId}
            entry={editing}
            sessions={sessions}
            gm={gm}
            onDone={async () => {
              setEditing(null);
              await reload();
            }}
            onCancel={() => setEditing(null)}
          />
        )}
      </Modal>
    </Section>
  );
}

/* ── Where we stand ───────────────────────────────────────────────────── */

const STANDING_AUDIENCES = [
  { value: "table", title: "Everyone at the table", description: "Every player and the GMs." },
  { value: "party", title: "This party", description: "Whoever plays in it, and the GMs." },
  { value: "gm", title: "GMs only", description: "No player." },
];

/**
 * Record where the party stands, or change one that was recorded. `org` is
 * given when it is about an organization already in the list; `change` when it
 * corrects a line, which stays with its organization.
 */
function StandingForm({ campaignId, party, levels, sessions, org, change, now, onDone, onCancel }) {
  const [page, setPage] = useState(org ?? null);
  const [level, setLevel] = useState(String(change?.level_position ?? now ?? ""));
  const [session, setSession] = useState(change ? change.session_id ?? "" : latestPlayed(sessions)?.id ?? "");
  const [note, setNote] = useState(change?.note ?? "");
  const was = change?.audience?.kind ?? "table";
  const [sees, setSees] = useState(was);
  const save = useAsync(async () => {
    const audience = sees === "party" ? { kind: "party", party_id: party.id } : { kind: sees };
    const body = { level_position: Number(level), session_id: session || null, note: note.trim() || null };
    if (change) {
      // Left out when it isn't changed: it may name another party.
      await updateReputation(campaignId, change.id, sees === was ? body : { ...body, audience });
    } else {
      await recordReputation(campaignId, { ...body, org_entry_id: page.id, party_id: party.id, audience });
    }
    onDone();
  });
  const why = !page ? "Choose the organization." : !level ? "Choose where they stand." : undefined;
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (!why) save.run();
      }}
    >
      {!org && (
        <ArticlePicker campaignId={campaignId} label="Organization" value={page} onChange={setPage} entryType="organization" />
      )}
      <Select
        label="Where they stand"
        value={level}
        onChange={(e) => setLevel(e.target.value)}
        options={[{ value: "", label: "Choose one" }, ...levels.map((name, i) => ({ value: String(i + 1), label: name }))]}
      />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} label="Since" />
      <Textarea label="What happened" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      <Choices legend="Who sees it" name="standing-audience" value={sees} onChange={setSees} options={STANDING_AUDIENCES} />
      {save.failed && <InlineError onRetry={save.retry}>{whyNot(save.error, "save this")}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy} why={why}>
          {change ? "Save" : "Record it"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function Standing({ campaignId, data, failed, retry, party, sessions, gm, reload }) {
  // What the form is about: `{}` for a new organization, else `{ org, now }`
  // for another line on one, or `{ org, change }` for a line to correct.
  const [writing, setWriting] = useState(null);
  const removal = useRemoval(
    (id) => deleteReputation(campaignId, id),
    (id) => restoreReputation(campaignId, id),
    reload,
  );
  const tracks = (data?.tracks ?? []).filter((t) => (t.party_id ? t.party_id === party.id : party.is_main));
  const levels = data?.levels ?? [];
  return (
    <Section title="Where we stand" first>
      <Removed items={removal.removed} onUndo={removal.undo} />
      {removal.error && <InlineError>{removal.error}</InlineError>}
      {failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load where the party stands" actions={<Button onClick={retry}>Try again</Button>}>
          Nothing in it has changed.
        </Banner>
      ) : tracks.length === 0 ? (
        <p className="muted">No standings yet.</p>
      ) : (
        tracks.map((t) => (
          <div className="rep" key={`${t.party_id}-${t.org.id}`}>
            <div className="rep__head">
              <Link to={`/campaigns/${campaignId}/wiki/${t.org.id}`}>{t.org.title}</Link>
              <b>{t.level}</b>
            </div>
            <ol className="rep__track" aria-label={`${t.org.title}: standing, from best to worst`}>
              {levels.map((lvl, i) => (
                <li key={lvl} className={i + 1 === t.level_position ? "is-now" : undefined} aria-current={i + 1 === t.level_position ? "step" : undefined}>
                  {lvl}
                </li>
              ))}
            </ol>
            <ol className="rep__hist">
              {[...t.history].reverse().map((h) => (
                <li key={h.id}>
                  <span className="faint">{sessionWord(h.session_id, h.session_number, sessions) ?? "Between sessions"}</span>{" "}
                  <b>{h.level}</b>
                  {h.note ? <span className="faint"> · {h.note}</span> : null}
                  {h.audience && h.audience.kind !== "table" && (
                    <span className="faint"> · {h.audience.kind === "gm" ? "GMs only" : "The party only"}</span>
                  )}
                  {gm && (
                    <span className="rep__do">
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Change ${t.org.title}: ${h.level}`}
                        onClick={() => setWriting({ org: t.org, change: h })}
                      >
                        Change
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label={`Remove ${t.org.title}: ${h.level}`}
                        onClick={() => removal.drop(h.id, `${t.org.title}: ${h.level}`)}
                      >
                        Remove
                      </Button>
                    </span>
                  )}
                </li>
              ))}
            </ol>
            {gm && (
              <Button
                size="sm"
                aria-label={`Record a new standing with ${t.org.title}`}
                onClick={() => setWriting({ org: t.org, now: t.level_position })}
              >
                It changed
              </Button>
            )}
          </div>
        ))
      )}
      {gm && data && (
        <Button size="sm" variant="ghost" onClick={() => setWriting({})}>
          Add an organization
        </Button>
      )}
      <Modal
        open={Boolean(writing)}
        onClose={() => setWriting(null)}
        title={!writing?.org ? "Where the party stands" : writing.change ? `Change the standing with ${writing.org.title}` : `The standing with ${writing.org.title}`}
      >
        {writing && (
          <StandingForm
            campaignId={campaignId}
            party={party}
            levels={levels}
            sessions={sessions}
            org={writing.org}
            change={writing.change}
            now={writing.now}
            onDone={async () => {
              setWriting(null);
              await reload();
            }}
            onCancel={() => setWriting(null)}
          />
        )}
      </Modal>
    </Section>
  );
}

/* ── Who has been in it ───────────────────────────────────────────────── */

function MoveForm({ campaignId, party, member, parties, sessions, onDone, onCancel }) {
  const others = parties.filter((p) => p.id !== party.id);
  const [to, setTo] = useState(others[0]?.id ?? "");
  const [session, setSession] = useState("");
  const [reason, setReason] = useState(others.length ? "swapped" : "left");
  const move = useAsync(async () => {
    if (to) {
      await addPartyMember(campaignId, to, {
        character_id: member.kind === "character" ? member.character.id : null,
        lore_entry_id: member.kind === "page" ? member.page.id : null,
        role: member.role,
        session_id: session || null,
        joined_reason: reason === "swapped" ? "swapped" : "joined",
        left_reason: reason,
      });
    } else {
      await leavePartyMember(campaignId, party.id, member.id, { reason, session_id: session || null });
    }
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        move.run();
      }}
    >
      <Select
        label="To"
        value={to}
        onChange={(e) => setTo(e.target.value)}
        options={[...others.map((p) => ({ value: p.id, label: p.name })), { value: "", label: "No party: they leave" }]}
      />
      <SessionSelect sessions={sessions} value={session} onChange={setSession} label="From" />
      <Select label="Why" value={reason} onChange={(e) => setReason(e.target.value)} options={LEAVE_REASONS} />
      {move.failed && <InlineError onRetry={move.retry}>It didn’t save. {move.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={move.busy}>
          {to ? "Move them" : "They leave"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function spanText(m, sessions) {
  const joined = m.joined;
  const parts = [];
  const at = sessionWord(joined?.session_id, joined?.session_number, sessions);
  parts.push(`${REASON_WORD[joined?.reason] ?? "Joined"} ${at ? `in ${at}` : "before play"}`);
  if (m.left) {
    const out = sessionWord(m.left.session_id, m.left.session_number, sessions);
    parts.push(`${REASON_WORD[m.left.reason] ?? "Left"}${out ? ` ${m.left.reason === "died" ? "in" : "after"} ${out}` : ""}`);
  }
  if (m.place) parts.push(`at ${m.place.title}`);
  if (m.note) parts.push(m.note);
  return parts.join(" · ");
}

/** Correct someone's place in the party: what they are in it, and since when. */
function MemberForm({ campaignId, party, member, sessions, onDone, onCancel }) {
  const [role, setRole] = useState(member.role);
  const [joined, setJoined] = useState(member.joined?.session_id ?? "");
  const [note, setNote] = useState(member.note ?? "");
  const save = useAsync(async () => {
    await updatePartyMember(campaignId, party.id, member.id, {
      role,
      joined_session_id: joined || null,
      note: note.trim() || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        save.run();
      }}
    >
      <Select
        label="In the party as"
        value={role}
        onChange={(e) => setRole(e.target.value)}
        options={[{ value: "member", label: "A member" }, ...Object.entries(ROLE_WORD).map(([value, label]) => ({ value, label }))]}
      />
      <Select
        label="Joined in"
        value={joined}
        onChange={(e) => setJoined(e.target.value)}
        options={[{ value: "", label: "Before play" }, ...sessions.map((s) => ({ value: s.id, label: sessionName(s) }))]}
      />
      <Field label="Note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>{whyNot(save.error, "save this")}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          Save
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

function Members({ campaignId, party, parties, gm, sessions, reload }) {
  const [moving, setMoving] = useState(null);
  const [changing, setChanging] = useState(null);
  const putBack = useAsync(async (m) => {
    await updatePartyMember(campaignId, party.id, m.id, { current: true });
    await reload();
  });
  const current = party.members.filter((m) => m.current);
  const former = party.members.filter((m) => !m.current);
  const row = (m) => (
    <li key={m.id}>
      <div className="list__main">
        <div className="list__title">
          {memberName(m)}
          {m.character?.pronouns && <span className="faint"> ({m.character.pronouns})</span>}
          {m.role !== "member" && (
            <span className="faint">
              {" "}
              · {ROLE_WORD[m.role] ?? m.role}
              {m.of_character ? ` of ${m.of_character.name}` : ""}
            </span>
          )}
        </div>
        <div className="list__sub">{spanText(m, sessions)}</div>
      </div>
      {gm && m.current && (
        <span className="list__end">
          <Button size="sm" variant="ghost" onClick={() => setChanging(m)} aria-label={`Change ${memberName(m)}`}>
            Change
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setMoving(m)} aria-label={`Move ${memberName(m)}`}>
            Move…
          </Button>
        </span>
      )}
      {gm && !m.current && (
        <span className="list__end">
          <Button size="sm" variant="ghost" busy={putBack.busy} onClick={() => putBack.run(m)} aria-label={`Put ${memberName(m)} back`}>
            Put back
          </Button>
        </span>
      )}
    </li>
  );
  return (
    <Section title="Who has been in it">
      <span className="label">Current · {current.length}</span>
      {current.length === 0 ? <p className="muted">Nobody yet.</p> : <List>{current.map(row)}</List>}
      {former.length > 0 && (
        <>
          <span className="label pty-former">Former · {former.length}</span>
          <List>{former.map(row)}</List>
        </>
      )}
      {putBack.failed && <InlineError>{whyNot(putBack.error, "put them back")}</InlineError>}
      <Modal open={Boolean(changing)} onClose={() => setChanging(null)} title={changing ? `${memberName(changing)} in the party` : ""}>
        {changing && (
          <MemberForm
            campaignId={campaignId}
            party={party}
            member={changing}
            sessions={sessions}
            onDone={async () => {
              setChanging(null);
              await reload();
            }}
            onCancel={() => setChanging(null)}
          />
        )}
      </Modal>
      <Modal open={Boolean(moving)} onClose={() => setMoving(null)} title={moving ? `Move ${memberName(moving)} to another party` : ""}>
        {moving && (
          <MoveForm
            campaignId={campaignId}
            party={party}
            member={moving}
            parties={parties}
            sessions={sessions}
            onDone={async () => {
              setMoving(null);
              await reload();
            }}
            onCancel={() => setMoving(null)}
          />
        )}
      </Modal>
    </Section>
  );
}

function NewPartyForm({ campaignId, onDone, onCancel }) {
  const [name, setName] = useState("");
  const create = useAsync(async () => {
    const party = await createParty(campaignId, { name: name.trim() });
    onDone(party);
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) create.run();
      }}
    >
      <Field label="Name" required value={name} onChange={(e) => setName(e.target.value)} />
      {create.failed && <InlineError onRetry={create.retry}>It didn’t save. {create.error?.message}</InlineError>}
      <FormActions>
        <Button type="submit" variant="primary" busy={create.busy} why={!name.trim() ? "Give it a name." : undefined}>
          Make it
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </FormActions>
    </Form>
  );
}

/** Rename a party, say where its home is and which page is about it, or delete it. */
function PartyForm({ campaignId, party, onDone, onDeleted, onCancel }) {
  const [name, setName] = useState(party.name);
  const [home, setHome] = useState(party.home ?? null);
  const [page, setPage] = useState(party.page ?? null);
  const [sure, setSure] = useState(false);
  const save = useAsync(async () => {
    await updateParty(campaignId, party.id, {
      name: name.trim(),
      home_entry_id: home?.id ?? null,
      lore_entry_id: page?.id ?? null,
    });
    onDone();
  });
  const remove = useAsync(async () => {
    await deleteParty(campaignId, party.id);
    onDeleted();
  });
  return (
    <>
      <Form
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) save.run();
        }}
      >
        <Field label="Name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        <ArticlePicker campaignId={campaignId} label="Home base" value={home} onChange={setHome} />
        <ArticlePicker campaignId={campaignId} label="The page about it" value={page} onChange={setPage} />
        {save.failed && <InlineError onRetry={save.retry}>{whyNot(save.error, "save this")}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy} why={!name.trim() ? "Give it a name." : undefined}>
            Save
          </Button>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          {!party.is_main && (
            <Button
              variant="danger"
              onClick={() => setSure(true)}
              why={party.members.length > 0 ? "Someone has been in this party, so its record stays." : undefined}
            >
              Delete the party
            </Button>
          )}
        </FormActions>
      </Form>
      <Modal
        open={sure}
        onClose={() => !remove.busy && setSure(false)}
        tier="confirm"
        title={`Delete ${party.name}?`}
        confirmLabel="Delete the party"
        confirmVariant="danger"
        busy={remove.busy}
        onConfirm={() => remove.run()}
      >
        <p style={{ margin: 0 }}>Nobody has been in it. You can’t undo this, but you can make a new party.</p>
        {remove.failed && <InlineError>{whyNot(remove.error, "delete it")}</InlineError>}
      </Modal>
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────── */

export default function Party() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const { gm } = useIsGm(campaignId);
  const me = user?.id;

  const parties = useKept(fetchParties, campaignId);
  const loot = useKept(fetchLoot, campaignId);
  const xp = useKept(fetchXp, campaignId);
  const gold = useKept(fetchGold, campaignId);
  const reputation = useKept(fetchReputation, campaignId);
  const downtime = useKept(fetchDowntime, campaignId);
  const quests = useKept(fetchQuestPages, campaignId);
  const campaign = useKept(fetchCampaign, campaignId);
  const sessionsRead = useKept(fetchSessions, campaignId);

  const [selected, setSelected] = useState(null);
  const [adding, setAdding] = useState(false);
  const [changing, setChanging] = useState(false);

  const all = useMemo(() => parties.data ?? [], [parties.data]);
  const party = all.find((p) => p.id === selected) ?? all.find((p) => p.is_main) ?? all[0] ?? null;
  const partyOf = useMemo(() => partyOfCharacters(all), [all]);
  const sessions = useMemo(() => (Array.isArray(sessionsRead.data) ? sessionsRead.data : []), [sessionsRead.data]);

  if (!parties.loaded) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={PARTY}>
        <Busy>Loading the party…</Busy>
      </Doc>
    );
  }
  if (!party) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={PARTY}>
        <Banner kind="warn" title="The party didn’t load" actions={<Button onClick={parties.reload}>Try again</Button>}>
          Nothing about it has changed.
        </Banner>
      </Doc>
    );
  }

  // D236: a row's party is its own, else its character's, else the main one.
  const belongs = (row, characterId) => {
    const pid = row.party_id ?? (characterId ? partyOf(characterId) : null);
    return pid ? pid === party.id : party.is_main;
  };
  const lootRows = (loot.data ?? []).filter((l) => belongs(l, l.holder?.character_id));
  const xpRows = (xp.data ?? []).filter((x) => belongs(x, x.character_id));
  const goldRows = (gold.data ?? []).filter((g) => belongs(g, g.character_id));

  const characters = party.members
    .filter((m) => m.current && m.kind === "character" && m.character)
    .map((m) => m.character);
  const partyCharacterIds = new Set(
    party.members.filter((m) => m.kind === "character" && m.character).map((m) => m.character.id),
  );
  // Unplaced characters count in the main party (D236).
  const inParty = (id) => partyCharacterIds.has(id) || (party.is_main && !partyOf(id));
  const partyCharacterSet = { has: inParty };
  const mine = characters.filter((c) => c.player?.user_id === me);
  const loggable = gm ? characters : mine;

  const canAdd = gm || Boolean(campaign.data?.players_can_add_loot);
  const canChange = (row) => gm || (me != null && row.created_by_id === me);
  const reloadLedger = async () => {
    await Promise.all([loot.reload(), xp.reload(), gold.reload()]);
  };

  const fund = coinTotals(goldRows.filter((g) => !g.character_id));
  const poolXp = xpRows.filter((x) => !x.character_id).reduce((n, x) => n + x.amount, 0);
  const activeQuests = (quests.data ?? []).filter((q) => q.status === "active");

  const main = (
    <div className="leaf__main">
      <SectionBoundary name="The party">
        <Overview campaignId={campaignId} party={party} fund={fund} poolXp={poolXp} quests={activeQuests} />
      </SectionBoundary>
      <SectionBoundary name="Where the party is">
        <WhereParty campaignId={campaignId} sessions={sessions} party={party} trail />
      </SectionBoundary>
      <SectionBoundary name="What we carry">
        <Ledger
          campaignId={campaignId}
          party={party}
          rows={lootRows}
          failed={loot.failed}
          retry={loot.reload}
          characters={characters}
          sessions={sessions}
          canAdd={canAdd}
          canChange={canChange}
          reload={reloadLedger}
        />
      </SectionBoundary>
      <SectionBoundary name="XP and gold">
        <XpAndGold
          campaignId={campaignId}
          party={party}
          xp={xpRows}
          gold={goldRows}
          failed={xp.failed || gold.failed}
          retry={reloadLedger}
          characters={characters}
          sessions={sessions}
          canAdd={canAdd}
          canChange={canChange}
          gm={gm}
          reload={reloadLedger}
        />
      </SectionBoundary>
      <SectionBoundary name="Downtime">
        <Downtime
          campaignId={campaignId}
          data={downtime.data}
          failed={downtime.failed}
          retry={downtime.reload}
          partyCharacterIds={partyCharacterSet}
          loggable={loggable}
          gm={gm}
          sessions={sessions}
          reload={downtime.reload}
        />
      </SectionBoundary>
      <SectionBoundary name="Who has been in it">
        <Members campaignId={campaignId} party={party} parties={all} gm={gm} sessions={sessions} reload={parties.reload} />
      </SectionBoundary>
    </div>
  );

  return (
    <Doc
      className="qb qb-wiki pty"
      label={WIKI}
      title={party.page ? <Link to={`/campaigns/${campaignId}/wiki/${party.page.id}`}>{party.name}</Link> : party.name}
      full
      meta={
        (all.length > 1 || gm) && (
          <div className="row-wrap" role="group" aria-label="Parties">
            {all.length > 1 &&
              all.map((p) => (
                <ChipButton key={p.id} pressed={p.id === party.id} onClick={() => setSelected(p.id)}>
                  {p.name}
                </ChipButton>
              ))}
            {gm && (
              <Button size="sm" variant="ghost" onClick={() => setChanging(true)}>
                Change this party
              </Button>
            )}
            {gm && (
              <Button size="sm" variant="ghost" onClick={() => setAdding(true)}>
                A new party
              </Button>
            )}
          </div>
        )
      }
    >
      {parties.failed && (
        <Banner kind="warn" title="The party didn’t reload" actions={<Button onClick={parties.reload}>Try again</Button>}>
          What is shown is how it was a moment ago.
        </Banner>
      )}
      <div className="leaf">
        {main}
        <aside className="leaf__side" aria-label="Where we stand">
          <SectionBoundary name="Where we stand">
            <Standing campaignId={campaignId} data={reputation.data} failed={reputation.failed} retry={reputation.reload} party={party} sessions={sessions} gm={gm} reload={reputation.reload} />
          </SectionBoundary>
        </aside>
      </div>
      <Modal open={changing} onClose={() => setChanging(false)} title={`Change ${party.name}`}>
        {changing && (
          <PartyForm
            campaignId={campaignId}
            party={party}
            onDone={async () => {
              setChanging(false);
              await parties.reload();
            }}
            onDeleted={async () => {
              setChanging(false);
              setSelected(null);
              await parties.reload();
            }}
            onCancel={() => setChanging(false)}
          />
        )}
      </Modal>
      <Modal open={adding} onClose={() => setAdding(false)} title="A new party">
        {adding && (
          <NewPartyForm
            campaignId={campaignId}
            onDone={async (p) => {
              setAdding(false);
              await parties.reload();
              if (p?.id) setSelected(p.id);
            }}
            onCancel={() => setAdding(false)}
          />
        )}
      </Modal>
    </Doc>
  );
}
