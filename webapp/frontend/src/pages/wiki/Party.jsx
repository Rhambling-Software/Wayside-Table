/**
 * The party (WIKI-12, lane 8 PR P5, #734, lane6d:551-590). Redraws the old
 * `LootLedger.jsx` as a wiki page, and adds what only lived server-side
 * before this lane: members over time, the home base, reputation and
 * downtime (PR 3, `app/routers/parties.py`).
 *
 * **A campaign can have more than one party (IS-107).** `GET .../parties`
 * always returns at least one — the server makes a "Main party" the first
 * time anybody asks — so this page never has to draw "no party yet"; empty
 * states are per-section (no members, nothing carried, nothing logged).
 *
 * **What it carries is filtered client-side.** `GET .../loot`, `.../xp` and
 * `.../gold` are campaign-wide (lane 8 PR 3 gave each row a `party_id`, but
 * no endpoint filters by it), so this page reads them once and keeps the
 * rows whose `party_id` matches the party on screen. A campaign's real row
 * count is the drawing's own yardstick (a few dozen, at most), so one extra
 * client-side filter costs nothing a per-party endpoint would meaningfully
 * save.
 *
 * **Not built here, for want of a contract (say so rather than add one):**
 * "Allies and enemies" has no backend concept — reputation is a level
 * against an organisation page, not a for/against tag — so it is left off
 * rather than invented. NPC- and place-held loot (`HolderIn`'s `npc` and
 * `place` kinds) needs a page picker this page doesn't build yet; giving to
 * a character or back to the pool both work.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Doc,
  Field,
  Form,
  FormActions,
  InlineError,
  KV,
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
  fetchDowntime,
  fetchParties,
  fetchReputation,
  leavePartyMember,
  logDowntime,
} from "../../api/parties.js";
import { fetchQuestPages } from "../../api/planning.js";
import { PARTY } from "../../vocabulary.js";

const LEAVE_REASONS = [
  { value: "left", label: "Left" },
  { value: "retired", label: "Retired" },
  { value: "died", label: "Died" },
  { value: "captured", label: "Captured" },
  { value: "swapped", label: "Swapped characters" },
];

function memberName(m) {
  if (m.kind === "character") return m.character?.name ?? "Someone";
  return m.page?.title ?? "Someone";
}

function holderLabel(holder) {
  if (!holder || holder.kind === "pool") return "The party pool";
  return holder.name ?? "Someone";
}

/* ── The ledger (what we carry) ───────────────────────────────────────── */

function AddLootForm({ campaignId, partyId, members, onDone, onCancel }) {
  const [name, setName] = useState("");
  const [qty, setQty] = useState(1);
  const [value, setValue] = useState("");
  const [holderChar, setHolderChar] = useState("");
  const create = useAsync(async () => {
    const holder = holderChar ? { kind: "character", character_id: holderChar } : { kind: "pool" };
    await createLoot(campaignId, {
      name: name.trim(),
      qty: Number(qty) || 1,
      est_value: value || null,
      party_id: partyId,
      holder,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        create.run();
      }}
    >
      <Field label="What" required value={name} onChange={(e) => setName(e.target.value)} />
      <Field label="How many" type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      <Field label="Worth (optional)" value={value} onChange={(e) => setValue(e.target.value)} />
      <Select
        label="Who holds it"
        value={holderChar}
        onChange={(e) => setHolderChar(e.target.value)}
        options={[
          { value: "", label: "The party pool" },
          ...members.map((m) => ({ value: m.character.id, label: m.character.name })),
        ]}
      />
      {create.failed && <InlineError onRetry={create.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={create.busy} why={!name.trim() ? "Say what it is." : undefined}>
          Add it
        </Button>
      </FormActions>
    </Form>
  );
}

function GiveForm({ campaignId, item, members, onDone, onCancel }) {
  const [target, setTarget] = useState("");
  const give = useAsync(async () => {
    const holder = target ? { kind: "character", character_id: target } : { kind: "pool" };
    await transferLoot(campaignId, item.id, holder);
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        give.run();
      }}
    >
      <Select
        label="Give it to"
        value={target}
        onChange={(e) => setTarget(e.target.value)}
        options={[
          { value: "", label: "The party pool" },
          ...members.map((m) => ({ value: m.character.id, label: m.character.name })),
        ]}
      />
      {give.failed && <InlineError onRetry={give.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={give.busy}>
          Give it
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
      est_value: value || null,
      notes: notes || null,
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
      <Field label="What" required value={name} onChange={(e) => setName(e.target.value)} />
      <Field label="How many" type="number" min={1} value={qty} onChange={(e) => setQty(e.target.value)} />
      <Field label="Worth" value={value} onChange={(e) => setValue(e.target.value)} />
      <Textarea label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
      {save.failed && <InlineError onRetry={save.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={save.busy}>
          Save
        </Button>
      </FormActions>
    </Form>
  );
}

function Ledger({ campaignId, party, members, gm, reload, loot }) {
  const [modal, setModal] = useState(null); // { kind: "add" | "give" | "edit", item? }
  const remove = useAsync(async (id) => {
    await deleteLoot(campaignId, id);
    await reload();
  });
  const undo = useAsync(async (id) => {
    await restoreLoot(campaignId, id);
    await reload();
  });

  const rows = loot.filter((l) => l.party_id === party.id && !l.deleted_at);
  const justRemoved = loot.filter((l) => l.party_id === party.id && l.deleted_at);

  const close = () => setModal(null);
  const afterChange = async () => {
    close();
    await reload();
  };

  return (
    <Section title="What we carry">
      {rows.length === 0 ? (
        <p className="muted">Nothing yet.</p>
      ) : (
        <Table
          columns={[
            { key: "name", label: "Item" },
            { key: "qty", label: "Qty", align: "right" },
            { key: "value", label: "Worth" },
            { key: "holder", label: "Held by" },
            ...(gm ? [{ key: "actions", label: "" }] : []),
          ]}
          rows={rows.map((l) => ({
            name: l.page ? <Link to={`/campaigns/${campaignId}/wiki/${l.page.id}`}>{l.name}</Link> : l.name,
            qty: l.qty,
            value: l.est_value ?? "—",
            holder: holderLabel(l.holder),
            actions: gm && (
              <span className="row-wrap">
                <Button size="sm" variant="ghost" onClick={() => setModal({ kind: "give", item: l })}>
                  Give
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setModal({ kind: "edit", item: l })}>
                  Change
                </Button>
                <Button size="sm" variant="ghost" onClick={() => remove.run(l.id)}>
                  Remove
                </Button>
              </span>
            ),
            id: l.id,
          }))}
          rowKey={(r) => r.id}
        />
      )}
      {justRemoved.map((l) => (
        <Banner key={l.id} kind="quiet" title={`${l.name} was removed`} actions={<Button size="sm" onClick={() => undo.run(l.id)}>Undo</Button>} />
      ))}
      {gm && (
        <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
          <Button size="sm" onClick={() => setModal({ kind: "add" })}>
            Add something
          </Button>
        </div>
      )}
      <Modal open={Boolean(modal)} onClose={close} title={modal?.kind === "add" ? "Add something" : modal?.kind === "give" ? `Give ${modal.item.name}` : `Change ${modal?.item?.name}`}>
        {modal?.kind === "add" && (
          <AddLootForm campaignId={campaignId} partyId={party.id} members={members} onDone={afterChange} onCancel={close} />
        )}
        {modal?.kind === "give" && (
          <GiveForm campaignId={campaignId} item={modal.item} members={members} onDone={afterChange} onCancel={close} />
        )}
        {modal?.kind === "edit" && (
          <EditLootForm campaignId={campaignId} item={modal.item} onDone={afterChange} onCancel={close} />
        )}
      </Modal>
    </Section>
  );
}

/* ── XP and gold ──────────────────────────────────────────────────────── */

function AwardForm({ campaignId, members, onDone, onCancel }) {
  const [scope, setScope] = useState("party");
  const [characterId, setCharacterId] = useState("");
  const [amount, setAmount] = useState(0);
  const [note, setNote] = useState("");
  const award = useAsync(async () => {
    await createXp(campaignId, {
      amount: Number(amount) || 0,
      scope,
      character_id: scope === "member" ? characterId : null,
      note: note || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        award.run();
      }}
    >
      <Select
        label="To"
        value={scope}
        onChange={(e) => setScope(e.target.value)}
        options={[
          { value: "party", label: "The whole party" },
          { value: "member", label: "One character" },
        ]}
      />
      {scope === "member" && (
        <Select
          label="Which character"
          value={characterId}
          onChange={(e) => setCharacterId(e.target.value)}
          options={members.map((m) => ({ value: m.character.id, label: m.character.name }))}
        />
      )}
      <Field label="XP" type="number" value={amount} onChange={(e) => setAmount(e.target.value)} />
      <Field label="For (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      {award.failed && <InlineError onRetry={award.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={award.busy} why={scope === "member" && !characterId ? "Choose who." : undefined}>
          Award it
        </Button>
      </FormActions>
    </Form>
  );
}

function GoldForm({ campaignId, members, onDone, onCancel }) {
  const [characterId, setCharacterId] = useState("");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const add = useAsync(async () => {
    await createGold(campaignId, {
      amount,
      character_id: characterId || null,
      description: description || null,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        add.run();
      }}
    >
      <Select
        label="Whose"
        value={characterId}
        onChange={(e) => setCharacterId(e.target.value)}
        options={[
          { value: "", label: "The party fund" },
          ...members.map((m) => ({ value: m.character.id, label: m.character.name })),
        ]}
      />
      <Field label="Amount (negative to spend it)" value={amount} onChange={(e) => setAmount(e.target.value)} />
      <Field label="What for (optional)" value={description} onChange={(e) => setDescription(e.target.value)} />
      {add.failed && <InlineError onRetry={add.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={add.busy} why={!amount ? "Say how much." : undefined}>
          Add it
        </Button>
      </FormActions>
    </Form>
  );
}

function XpAndGold({ campaignId, party, members, gm, reload, xp, gold }) {
  const [modal, setModal] = useState(null); // "xp" | "gold" | null

  const partyCharacterIds = new Set(members.map((m) => m.character?.id).filter(Boolean));
  const xpRows = xp.filter((x) => !x.deleted_at && (x.party_id === party.id || (x.character_id && partyCharacterIds.has(x.character_id))));
  const goldRows = gold.filter((g) => !g.deleted_at && (g.party_id === party.id || (g.character_id && partyCharacterIds.has(g.character_id))));

  const xpByCharacter = new Map();
  let partyXp = 0;
  for (const x of xpRows) {
    if (x.character_id) xpByCharacter.set(x.character_id, (xpByCharacter.get(x.character_id) ?? 0) + x.amount);
    else partyXp += x.amount;
  }
  const goldByCharacter = new Map();
  let fundGold = 0;
  for (const g of goldRows) {
    const amt = Number(g.amount);
    if (g.character_id) goldByCharacter.set(g.character_id, (goldByCharacter.get(g.character_id) ?? 0) + amt);
    else fundGold += amt;
  }

  const close = () => setModal(null);
  const afterChange = async () => {
    close();
    await reload();
  };

  return (
    <Section title="XP and gold">
      <KV
        rows={[
          ["Party XP", partyXp],
          ["Party fund", fundGold],
        ]}
      />
      {members.length > 0 && (
        <Table
          columns={[
            { key: "name", label: "Character" },
            { key: "xp", label: "XP", align: "right" },
            { key: "gold", label: "Gold", align: "right" },
          ]}
          rows={members.map((m) => ({
            name: m.character.name,
            xp: xpByCharacter.get(m.character.id) ?? 0,
            gold: goldByCharacter.get(m.character.id) ?? 0,
            id: m.character.id,
          }))}
          rowKey={(r) => r.id}
        />
      )}
      {gm && (
        <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
          <Button size="sm" onClick={() => setModal("xp")}>
            Award XP
          </Button>
          <Button size="sm" onClick={() => setModal("gold")}>
            Add gold
          </Button>
        </div>
      )}
      <Modal open={Boolean(modal)} onClose={close} title={modal === "xp" ? "Award XP" : "Add gold"}>
        {modal === "xp" && <AwardForm campaignId={campaignId} members={members} onDone={afterChange} onCancel={close} />}
        {modal === "gold" && <GoldForm campaignId={campaignId} members={members} onDone={afterChange} onCancel={close} />}
      </Modal>
    </Section>
  );
}

/* ── Downtime ─────────────────────────────────────────────────────────── */

function DowntimeForm({ campaignId, myCharacters, onDone, onCancel }) {
  const [characterId, setCharacterId] = useState(myCharacters[0]?.id ?? "");
  const [activity, setActivity] = useState("");
  const [days, setDays] = useState(1);
  const log = useAsync(async () => {
    await logDowntime(campaignId, {
      character_id: characterId,
      activity: activity.trim(),
      days: Number(days) || 0,
    });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        log.run();
      }}
    >
      {myCharacters.length > 1 && (
        <Select
          label="Which character"
          value={characterId}
          onChange={(e) => setCharacterId(e.target.value)}
          options={myCharacters.map((c) => ({ value: c.id, label: c.name }))}
        />
      )}
      <Field label="What they did" required value={activity} onChange={(e) => setActivity(e.target.value)} />
      <Field label="Days" type="number" min={0} value={days} onChange={(e) => setDays(e.target.value)} />
      {log.failed && <InlineError onRetry={log.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={log.busy} why={!activity.trim() ? "Say what they did." : undefined}>
          Log it
        </Button>
      </FormActions>
    </Form>
  );
}

function Downtime({ campaignId, entries, myCharacters }) {
  const [open, setOpen] = useState(false);
  const reload = useAsync(() => fetchDowntime(campaignId));
  const { run } = reload;

  return (
    <Section title="Downtime">
      {entries.length === 0 ? (
        <p className="muted">Nothing logged yet.</p>
      ) : (
        <List>
          {entries.map((e) => (
            <li key={e.id}>
              <div className="list__main">
                <div className="list__title">
                  {e.character?.name ?? "Someone"} — {e.activity} ({e.days} day{e.days === 1 ? "" : "s"})
                </div>
                <div className="list__sub">
                  {e.status === "pending" ? "Waiting for a GM" : "Approved"}
                  {e.session_number ? ` · Session ${e.session_number}` : ""}
                </div>
              </div>
            </li>
          ))}
        </List>
      )}
      {myCharacters.length > 0 && (
        <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
          <Button size="sm" onClick={() => setOpen(true)}>
            Log downtime
          </Button>
        </div>
      )}
      <Modal open={open} onClose={() => setOpen(false)} title="Log downtime">
        <DowntimeForm
          campaignId={campaignId}
          myCharacters={myCharacters}
          onDone={() => {
            setOpen(false);
            run();
          }}
          onCancel={() => setOpen(false)}
        />
      </Modal>
    </Section>
  );
}

/* ── Where it stands (reputation, in the margin) ─────────────────────── */

function Standing({ reputation }) {
  if (!reputation || reputation.tracks.length === 0) return null;
  return (
    <Section title="Where we stand">
      <List>
        {reputation.tracks.map((t) => (
          <li key={`${t.party_id}-${t.org.id}`}>
            <div className="list__main">
              <div className="list__title">{t.org.title}</div>
              <div className="list__sub">{t.level}</div>
            </div>
          </li>
        ))}
      </List>
    </Section>
  );
}

/* ── Membership ───────────────────────────────────────────────────────── */

function MoveModal({ campaignId, party, member, otherParties, onDone, onCancel }) {
  const [reason, setReason] = useState("left");
  const move = useAsync(async () => {
    await leavePartyMember(campaignId, party.id, member.id, { reason });
    onDone();
  });
  return (
    <Form
      onSubmit={(e) => {
        e.preventDefault();
        move.run();
      }}
    >
      <p className="muted">
        {otherParties.length > 0
          ? "Moving someone to another party is done there, by adding them — this only records why they left here."
          : undefined}
      </p>
      <Select label="Why" value={reason} onChange={(e) => setReason(e.target.value)} options={LEAVE_REASONS} />
      {move.failed && <InlineError onRetry={move.retry}>It didn't save.</InlineError>}
      <FormActions>
        <Button type="button" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" busy={move.busy}>
          Confirm
        </Button>
      </FormActions>
    </Form>
  );
}

function Members({ campaignId, party, parties, gm, reload }) {
  const [leaving, setLeaving] = useState(null);
  const current = party.members.filter((m) => m.current);
  const former = party.members.filter((m) => !m.current);

  return (
    <>
      <KV
        rows={[
          ["Home base", party.home ? <Link to={`/campaigns/${campaignId}/wiki/${party.home.id}`}>{party.home.title}</Link> : "Not set"],
        ]}
      />
      <Section title="Who has been in it">
        <h3 className="faint" style={{ fontSize: "var(--step--1)" }}>
          Current
        </h3>
        {current.length === 0 ? (
          <p className="muted">Nobody yet.</p>
        ) : (
          <List>
            {current.map((m) => (
              <li key={m.id}>
                <div className="list__main">
                  <div className="list__title">
                    {memberName(m)}
                    {m.role !== "member" && <span className="chip"> {m.role}</span>}
                  </div>
                  {m.character?.pronouns && <div className="list__sub">{m.character.pronouns}</div>}
                </div>
                {gm && (
                  <span className="list__end">
                    <Button size="sm" variant="ghost" onClick={() => setLeaving(m)}>
                      Left the party…
                    </Button>
                  </span>
                )}
              </li>
            ))}
          </List>
        )}
        {former.length > 0 && (
          <>
            <h3 className="faint" style={{ fontSize: "var(--step--1)", marginTop: "var(--sp-3)" }}>
              Former
            </h3>
            <List>
              {former.map((m) => (
                <li key={m.id}>
                  <div className="list__main">
                    <div className="list__title">{memberName(m)}</div>
                    <div className="list__sub">
                      {m.left?.reason ?? "Left"}
                      {m.left?.session_number ? ` · Session ${m.left.session_number}` : ""}
                    </div>
                  </div>
                </li>
              ))}
            </List>
          </>
        )}
      </Section>
      <Modal open={Boolean(leaving)} onClose={() => setLeaving(null)} title={leaving ? `${memberName(leaving)} leaves the party` : ""}>
        {leaving && (
          <MoveModal
            campaignId={campaignId}
            party={party}
            member={leaving}
            otherParties={parties.filter((p) => p.id !== party.id)}
            onDone={async () => {
              setLeaving(null);
              await reload();
            }}
            onCancel={() => setLeaving(null)}
          />
        )}
      </Modal>
    </>
  );
}

/* ── The page ─────────────────────────────────────────────────────────── */

export default function Party() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const { gm } = useIsGm(campaignId);

  const parties = useAsync(fetchParties);
  const loot = useAsync(fetchLoot);
  const xp = useAsync(fetchXp);
  const gold = useAsync(fetchGold);
  const reputation = useAsync(fetchReputation);
  const downtime = useAsync(fetchDowntime);
  const quests = useAsync(fetchQuestPages);

  const { run: runParties } = parties;
  const { run: runLoot } = loot;
  const { run: runXp } = xp;
  const { run: runGold } = gold;
  const { run: runReputation } = reputation;
  const { run: runDowntime } = downtime;
  const { run: runQuests } = quests;

  useEffect(() => {
    runParties(campaignId);
    runLoot(campaignId);
    runXp(campaignId);
    runGold(campaignId);
    runReputation(campaignId);
    runDowntime(campaignId);
    runQuests(campaignId);
  }, [campaignId, runParties, runLoot, runXp, runGold, runReputation, runDowntime, runQuests]);

  const [selected, setSelected] = useState(null);

  const reloadParties = async () => {
    await runParties(campaignId);
  };
  const reloadLedger = async () => {
    await Promise.all([runLoot(campaignId), runXp(campaignId), runGold(campaignId)]);
  };

  const loading = parties.status === "idle" || parties.busy;

  if (loading) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title={PARTY}>
        <Busy>Loading the party…</Busy>
      </Doc>
    );
  }

  if (parties.failed) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title={PARTY}>
        <Banner kind="warn" title="The party could not be loaded" actions={<Button onClick={parties.retry}>Try again</Button>}>
          Nothing about it has changed.
        </Banner>
      </Doc>
    );
  }

  const all = parties.result ?? [];
  const party = all.find((p) => p.id === selected) ?? all.find((p) => p.is_main) ?? all[0];
  if (!party) {
    return (
      <Doc className="qb qb-wiki" label="The wiki" title={PARTY}>
        <p className="muted">No party yet.</p>
      </Doc>
    );
  }

  const members = party.members.filter((m) => m.current && m.kind === "character" && m.role === "member");
  const myCharacters = members
    .filter((m) => m.character?.player?.user_id === user?.id)
    .map((m) => m.character);

  const openQuests = (quests.result ?? []).filter((q) => q.status === "active" || q.status === "rumored");

  return (
    <Doc
      className="qb qb-wiki"
      label="The wiki"
      title={party.page ? <Link to={`/campaigns/${campaignId}/wiki/${party.page.id}`}>{party.name}</Link> : party.name}
      lead={all.length > 1 ? undefined : "Who is in it, what it carries, and how it stands."}
    >
      {all.length > 1 && (
        <div className="row-wrap" role="group" aria-label="Choose a party" style={{ margin: "var(--sp-4) 0" }}>
          {all.map((p) => (
            <Button key={p.id} size="sm" variant={p.id === party.id ? "primary" : "ghost"} onClick={() => setSelected(p.id)}>
              {p.name}
            </Button>
          ))}
        </div>
      )}

      <SectionBoundary name="Members">
        <Members campaignId={campaignId} party={party} parties={all} gm={gm} reload={reloadParties} />
      </SectionBoundary>

      {openQuests.length > 0 && (
        <SectionBoundary name="Active quests">
          <Section title="Active quests">
            <List>
              {openQuests.map((q) => (
                <li key={q.id}>
                  <Link to={`/campaigns/${campaignId}/wiki/${q.id}`}>{q.title}</Link>
                </li>
              ))}
            </List>
          </Section>
        </SectionBoundary>
      )}

      <SectionBoundary name="What we carry">
        <Ledger
          campaignId={campaignId}
          party={party}
          members={members}
          gm={gm}
          reload={reloadLedger}
          loot={loot.result ?? []}
        />
      </SectionBoundary>

      <SectionBoundary name="XP and gold">
        <XpAndGold
          campaignId={campaignId}
          party={party}
          members={members}
          gm={gm}
          reload={reloadLedger}
          xp={xp.result ?? []}
          gold={gold.result ?? []}
        />
      </SectionBoundary>

      <SectionBoundary name="Downtime">
        <Downtime
          campaignId={campaignId}
          entries={(downtime.result?.entries ?? []).filter((e) => !e.deleted_at)}
          myCharacters={gm ? members.map((m) => m.character) : myCharacters}
        />
      </SectionBoundary>

      <SectionBoundary name="Where we stand">
        <Standing reputation={reputation.result} />
      </SectionBoundary>
    </Doc>
  );
}
