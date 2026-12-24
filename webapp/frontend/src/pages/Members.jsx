/**
 * Members & characters — who is at this table, and who they play (CAMP-8, #729).
 *
 * #656 took this out of Settings, where only the GM could reach it, and made
 * it a page every member opens. It is the page you look at to remember who
 * plays whom, which is why nothing on it is a settings panel.
 *
 * It is also where **#653** bites hardest. A person and their character are
 * two different people with two different sets of pronouns, and this page
 * prints both — the person on the row, the character beneath it, each with its
 * own. Nothing here ever infers a pronoun from a name, and the character's are
 * never borrowed for the person: `MemberResponse.pronouns` is the person's and
 * `CharacterResponse.pronouns` is the character's, and a member who has said
 * nothing gets nothing rather than a guess (`IS-230`).
 *
 * The rules that shape the controls, rather than the layout:
 *
 * - **D57** — the owner may step down as GM and keep the campaign, but only
 *   while another member is GM. With no other GM the control is *absent*, not
 *   greyed: it would otherwise sit on the owner's own row, permanently dead,
 *   on every visit. The server refuses it too (`PUT …/members/{id}/role`), and
 *   that refusal is surfaced through the page's one failure banner if the two
 *   ever disagree.
 * - **#644** — a campaign with no GM is a legitimate state. The last GM may
 *   leave and the owner may remove the last GM; neither is guarded here, and
 *   re-adding a guard would be the bug. Only the owner's *own* step-down is
 *   conditional, because that is the one case where nobody asked for the
 *   campaign to be left unrun.
 * - **D56** — who "Add someone" and "Attach to an account" can find is the
 *   instance's choice, and the line under the box says which is in force,
 *   because it changes what "no account found" means.
 * - **D20** — this is a much-visited page, so the roster carries no paragraph
 *   explaining roles and no pointer at Settings. The character *editor* is a
 *   form and keeps its field help, which D20 exempts; so do the one-off flows
 *   (an unfinished import, leaving, erasing a member's recordings).
 * - **D12** — the erase is the typed-name tier, because it reaches every
 *   session this campaign has ever recorded and cannot be undone. Deleting a
 *   character and leaving the campaign are the stated-consequence tier.
 *
 * What the drawing has and this does not, because the server has not got it:
 *
 * - **A character's class and level** ("Rogue 6"). `CharacterResponse` is a
 *   name, pronouns, a wiki link, a sheet URL, notes and the heard-as list;
 *   there is nowhere for a class to come from, so the line reads pronouns and
 *   heard-as and stops. Lane 11's sheet is where that fact will live.
 * - **The Foundry panel** (`IS-272` to `IS-275`): looking an actor up by name,
 *   its AC/HP/Perception, "Synced 2 hours ago", Refresh. Nothing in the
 *   backend fetches a Foundry actor — the only Foundry code here imports
 *   *reference* content — so by D36 the target is not drawn at all rather than
 *   drawn dead. `IS-276`, the typed sheet link that is its fallback, is built.
 * - **"Named in four approved summaries"**, inside the erase confirmation. It
 *   is not on the wire, and an invented number in a confirmation is worse
 *   than none. The *reach* of the erase is (#778): `GET …/members/{id}/
 *   recordings` counts it with the erase's own plan, so the warning reads
 *   "Ade's audio from 11 sessions" and means it.
 */

import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  Banner,
  Banners,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Form,
  FormActions,
  FormTwo,
  Icon,
  InlineError,
  List,
  ListRow,
  Modal,
  PersonDisc,
  Section,
  SectionBoundary,
  Select,
  Textarea,
  useAsync,
  useLeaveGuard,
} from "../ui/index.js";
import { useAuth } from "../hooks/useAuth.jsx";
import { CARRY_ON_WITH, MEMBERS, OPEN_THE_SHEET, START_A_CHARACTER } from "../vocabulary.js";
import { fetchCreations } from "../api/sheets.js";
import { IMPORT_FROM_PATHBUILDER, ImportPathbuilder } from "./sheet/ImportPathbuilder.jsx";
import {
  activateCharacter,
  addMember,
  assignUnlinkedMember,
  cancelOwnershipOffer,
  createCharacter,
  deleteCharacter,
  eraseMemberRecordings,
  fetchCampaign,
  fetchLoreEntries,
  fetchMemberRecordings,
  fetchMembers,
  fetchOwnershipOffer,
  fetchUnlinkedMembers,
  leaveCampaign,
  offerOwnership,
  removeMember,
  searchNonMembers,
  setMemberRole,
  updateCharacter,
} from "../api/campaigns.js";
import {
  approveJoinRequest,
  createCampaignInvite,
  declineJoinRequest,
  listCampaignInvites,
  listJoinRequests,
} from "../api/invites.js";
// The three helpers, not the panel: `InvitePanel` is the old page's Tailwind
// component and CAMP-10 (lane 2b) replaces it, but these are plain functions
// with tests of their own and one wording between the two pages is the point.
import { describeExpiry, describeUses, inviteUrl } from "../components/InvitePanel.jsx";
import { fetchFoundryActors, linkFoundryActor, linkFoundryUser, refreshFoundryActors } from "../api/foundry.js";
import PronounField from "../components/PronounField.jsx";
import "./Members.css";
import { plainError, whyNot } from "../utils/plainError.js";

/* ── Saying it in words ───────────────────────────────────────────────────── */

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * The lead: what this table is, counted rather than explained (D20).
 *
 * The drawing's second sentence — "a person's pronouns and their character's
 * are separate facts, and this page keeps them apart" — explains the page to
 * itself on the surface a player opens most often, which is exactly what D20
 * rules out. The page demonstrates it instead; the lead is only the count.
 */
export function leadFor({ total, playing, past, alone }) {
  if (alone) {
    return "Only you so far. Invite the people you play with, or add someone with an account.";
  }
  const parts = [`${total} ${total === 1 ? "person" : "people"}`];
  if (playing > 0) parts.push(`${playing} of them playing a character`);
  else parts.push("none of them playing a character yet");
  if (past > 0) {
    parts.push(
      `and ${past} character${past === 1 ? "" : "s"} ${past === 1 ? "who is" : "who are"} no longer played`,
    );
  }
  return `${parts.join(", ")}.`;
}

const MINUTE = 60_000;
/** The app bar's `SEARCH_DEBOUNCE` (`shell/AppFrame.jsx`), and for the same reason. */
const SEARCH_DEBOUNCE = 250;

/**
 * "2 hours ago", "yesterday" — how long a request has been waiting.
 *
 * Not `whenText`: D17 is about a *session's* time, which is an instant in a
 * zone and needs its abbreviation. How long something has been sitting there
 * has no zone in it, and the reader is asking "is this stale?", not "when".
 * `now` is a parameter so a test can fix it rather than race the clock.
 */
export function agoText(iso, now = Date.now()) {
  if (!iso) return null;
  const ms = now - new Date(iso).getTime();
  if (ms < MINUTE) return "just now";
  const minutes = Math.floor(ms / MINUTE);
  if (minutes < 60) return minutes === 1 ? "a minute ago" : `${minutes} minutes ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return hours === 1 ? "an hour ago" : `${hours} hours ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return "yesterday";
  if (days < 30) return `${days} days ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** "23 September" — when an ownership offer runs out. */
function dateText(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
}

/**
 * What a search result is to you, under their name (D56, #764).
 *
 * The field is `is_archived`, not "current": a member row is hard-deleted, so
 * "are they still in it" was always true and said nothing. What the sentence
 * turns on is whether the campaign you share is finished.
 */
export function relationship(shared) {
  // One campaign (older servers) or every one you share (owner, 2026-12-11:
  // naming only the newest let a shared Demo Campaign hide the real ones).
  const all = Array.isArray(shared) ? shared : shared ? [shared] : [];
  if (!all.length) return "Not in any of your campaigns";
  if (all.length === 1) {
    const [one] = all;
    const kind = one.is_one_shot ? ", a one-shot" : "";
    if (one.is_archived) return `Played with you in “${one.name}”${kind}`;
    return `Plays in “${one.name}”, with you${kind}`;
  }
  const running = all.filter((c) => !c.is_archived).map((c) => c.name);
  const finished = all.filter((c) => c.is_archived).map((c) => c.name);
  const parts = [];
  if (running.length) parts.push(`Plays in ${names(running)}, with you`);
  if (finished.length) parts.push(`${running.length ? "played" : "Played"} with you in ${names(finished)}`);
  return parts.join("; ");
}

/** “A”, “A” and “B”, “A”, “B” and “C”, “A”, “B”, “C” and 2 more. */
function names(list) {
  const q = list.map((n) => `“${n}”`);
  if (q.length <= 3) return q.length === 1 ? q[0] : `${q.slice(0, -1).join(", ")} and ${q[q.length - 1]}`;
  return `${q.slice(0, 3).join(", ")} and ${q.length - 3} more`;
}

const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/**
 * The erase confirmation's warning, counted (#778, CA-203).
 *
 * `counted` is `GET …/members/{id}/recordings` — the erase's own plan, so
 * every number here is what the erase will actually do. Until it has answered
 * (or if it cannot), the sentence says what it always said, which is true
 * without a number: the erase reaches every session this campaign recorded.
 */
export function eraseReach(name, counted) {
  if (!counted) {
    return "It can’t be undone, and it runs across every session this campaign has recorded.";
  }
  const {
    recordings = 0,
    room_recordings: rooms = 0,
    transcripts = 0,
    quotes = 0,
    foundry_chat: messages = 0,
    recordings_not_ready: waiting = 0,
  } = counted;
  const parts = [];
  if (recordings > 0) parts.push(`${name}’s audio from ${count(recordings, "session")}`);
  if (transcripts > 0) {
    parts.push(`${parts.length ? "their" : `${name}’s`} lines from ${count(transcripts, "transcript")}`);
  }
  if (quotes > 0) parts.push(`${count(quotes, "quote")} attributed to ${parts.length ? "them" : name}`);
  if (messages > 0) {
    parts.push(`${count(messages, "message")} ${parts.length ? "they" : name} typed in Foundry`);
  }

  const also = [];
  if (rooms > 0) {
    also.push(
      `All the audio of ${count(rooms, "recording")} of the whole room goes too, with everyone’s voices in it.`,
    );
  }
  // What the erase leaves, because it can't tell whose it is.
  if (counted.quotes_withheld || counted.sessions_to_review || counted.foundry_chat_withheld) {
    also.push(
      "Lines, quotes and messages that may be somebody else’s stay. Check those by hand afterwards.",
    );
  }
  if (waiting > 0) {
    also.push(
      `${count(waiting, "recording")} with ${name}’s voice ${waiting === 1 ? "isn’t" : "aren’t"} ready to erase yet. Erase again once ${waiting === 1 ? "it’s" : "they’re"} transcribed.`,
    );
  }
  if (parts.length === 0 && also.length > 0) return also.join(" ");
  if (parts.length === 0) {
    return `Nothing this campaign still holds has ${name} in it: no recording of their voice, no line in a transcript and no quote.`;
  }
  const list = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return [`It can’t be undone: it takes ${list}.`, ...also].join(" ");
}

/** The scope line under an empty search box (D56, `IS-382`). */
export function scopeLine(scope) {
  return scope === "played_with"
    ? "Finds people you’ve played with in another campaign. Anyone else joins with a link."
    : "Finds anyone with an account on this server.";
}

const initialOf = (name) => (name ?? "?").trim().charAt(0).toUpperCase() || "?";

/* ── The invite link, as this page needs it ───────────────────────────────── */

/**
 * The newest live link, ready to copy — the one thing a GM who pressed
 * "Invite players" came for (CA-026, CA-031, CA-012). Every other link, and
 * the joining rules, are Settings → Invites, which lane 2b builds; until it
 * exists there is no door to it here, because a door that leads nowhere is
 * worse than none (build plan §2).
 *
 * `compact` is the same thing inside the "nobody found" branch of the search
 * (CA-225): the link, and nothing else to read.
 */
function InviteLink({ campaignId, approval, compact = false }) {
  const [invites, setInvites] = useState(null);
  const [copied, setCopied] = useState(false);

  const load = useAsync(async () => {
    const rows = await listCampaignInvites(campaignId);
    setInvites(rows ?? []);
  });
  const make = useAsync(async () => {
    const invite = await createCampaignInvite(campaignId, {
      expires_in_days: 7,
      max_uses: null,
      label: null,
    });
    setInvites((prev) => [invite, ...(prev ?? [])]);
  });
  const copy = useAsync(async (url) => {
    await navigator.clipboard.writeText(url);
    setCopied(true);
  });

  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);

  useEffect(() => {
    if (!copied) return undefined;
    const t = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(t);
  }, [copied]);

  if (invites === null) {
    return load.failed ? (
      <InlineError onRetry={load.retry}>Quest Board couldn’t load the invite links.</InlineError>
    ) : (
      <Busy>Fetching the invite links…</Busy>
    );
  }

  const newest = invites.filter((i) => i.is_live)[0];
  const url = newest ? inviteUrl(newest.code) : null;

  const link = url ? (
    <div className="invp__link">
      <span className="invp__url" data-testid="invite-link">
        {url}
      </span>
      {copied ? (
        <span className="qb-mem__copied" role="status">
          <Icon name="good" />
          Copied
        </span>
      ) : (
        <Button variant="primary" size="sm" busy={copy.busy} onClick={() => copy.run(url)}>
          Copy link
        </Button>
      )}
    </div>
  ) : (
    <Button size="sm" busy={make.busy} onClick={() => make.run()}>
      {make.busy ? "Making it…" : "Create an invite link"}
    </Button>
  );

  if (compact) {
    return (
      <>
        {link}
        {copy.failed && <InlineError>Select the link above and copy it yourself.</InlineError>}
        {make.failed && <InlineError onRetry={make.retry}>Quest Board couldn’t make the link.</InlineError>}
      </>
    );
  }

  return (
    <div className="invp">
      <div className="spread qb-mem__invhead">
        <b>
          <Icon name="invite" /> The newest invite link
        </b>
        {newest && (
          <span className="faint qb-mem__invmeta">
            {[newest.label && `“${newest.label}”`, describeUses(newest), describeExpiry(newest.expires_at)]
              .filter(Boolean)
              .join(" · ")}
          </span>
        )}
      </div>
      {link}
      <p className="form__hint qb-mem__flat">
        {approval
          ? "Anyone with it can ask to join. You approve each person before they see anything."
          : "Anyone with it joins straight away."}
      </p>
      {copy.failed && <InlineError>Select the link above and copy it yourself.</InlineError>}
      {make.failed && <InlineError onRetry={make.retry}>Quest Board couldn’t make the link.</InlineError>}
      {url && (
        <div className="row-wrap">
          <Button size="sm" busy={make.busy} onClick={() => make.run()}>
            {make.busy ? "Making it…" : "Make a new link"}
          </Button>
        </div>
      )}
    </div>
  );
}

/* ── Finding somebody who already has an account ──────────────────────────── */

/**
 * The name search, in its four states (CA-033): what the scope line says,
 * Looking, the results with what each person is to you, and nobody found —
 * which offers the link instead, because the one thing this search can never
 * find is a player who has no account yet (CA-225).
 *
 * The same component attaches an imported member to an account (CA-050),
 * against the same endpoint and therefore the same instance rule (D56).
 */
function FindSomeone({ campaignId, label, hint, addLabel, onPick, busyFor, empty, invite }) {
  const [q, setQ] = useState("");
  const [attempt, setAttempt] = useState(0);
  // The answer is kept with the question it answers, so a slow reply to "Ad"
  // is never shown as the answer to "Ade" — the app bar's search does the same.
  const [answer, setAnswer] = useState({ key: null });

  const typed = q.trim();
  // Two letters before it asks (#702): the server answers nothing to fewer,
  // and one letter would only be a slice of everyone.
  const key = typed.length >= 2 ? `${attempt}|${typed}` : null;

  // One request once the typing stops, not one per keystroke (#778): the app
  // bar's SEARCH_DEBOUNCE, and a newer keystroke aborts the older request.
  useEffect(() => {
    if (key === null) return undefined;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      searchNonMembers(campaignId, typed, { signal: ctrl.signal })
        .then((found) => {
          if (!ctrl.signal.aborted) setAnswer({ key, found: Array.isArray(found) ? found : [] });
        })
        .catch((error) => {
          if (!ctrl.signal.aborted && error?.name !== "AbortError") setAnswer({ key, failed: true });
        });
    }, SEARCH_DEBOUNCE);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [campaignId, key, typed]);

  const answered = key !== null && answer.key === key;
  const failed = answered && Boolean(answer.failed);
  const results = answered && !failed ? answer.found : [];
  const nothing = answered && !failed && results.length === 0;

  return (
    <div className="invp">
      <Field
        label={label}
        type="search"
        value={q}
        hint={hint}
        autoComplete="off"
        onChange={(e) => setQ(e.target.value)}
      />
      {key !== null && !answered && <p className="faint qb-mem__flat">Looking…</p>}
      {failed && (
        <InlineError onRetry={() => setAttempt((n) => n + 1)}>
          The search didn’t answer.
        </InlineError>
      )}
      {results.length > 0 && (
        <List>
          {results.map((r) => (
            <ListRow
              key={r.user_id}
              leading={<PersonDisc initial={initialOf(r.display_name)} />}
              title={r.display_name}
              sub={relationship(r.shared_campaigns ?? r.shared_campaign)}
              end={
                <Button
                  size="sm"
                  busy={busyFor === r.user_id}
                  onClick={() => onPick(r.user_id, r.display_name)}
                >
                  {addLabel}
                </Button>
              }
            />
          ))}
        </List>
      )}
      {nothing && (
        <>
          <p className="muted qb-mem__flat">{empty(typed)}</p>
          {invite}
        </>
      )}
    </div>
  );
}


/* ── Foundry (#8): the wording, in one place for the wording review ───────── */

const FOUNDRY_PREFIX = "Foundry:";
const FOUNDRY_NOT_IN_WORLD = "Foundry: not in the world now";
const FOUNDRY_BLOCK_TITLE = "Foundry characters";
const FOUNDRY_NOT_REFRESHED = "not refreshed yet";
const FOUNDRY_REFRESH = "Refresh characters";
const FOUNDRY_ASKED = "Quest Board asked the Foundry world for its characters.";
const FOUNDRY_REFRESH_FAILED = "Quest Board couldn’t ask the Foundry world.";
const FOUNDRY_LINK_TO = "Link to…";
const FOUNDRY_LINK = "Link";
const FOUNDRY_CHANGE = "Change";
const FOUNDRY_UNLINK = "Unlink";
const FOUNDRY_CANCEL = "Cancel";
const FOUNDRY_PICK_CHARACTER = "Choose a character";
const FOUNDRY_PICK_ACTOR = "Choose a Foundry character";
const FOUNDRY_LINK_FAILED = "Quest Board couldn’t change the link.";
/** "1 Foundry character isn't linked:" / "2 Foundry characters aren't linked:" */
export const unlinkedLine = (n) =>
  n === 1 ? "1 Foundry character isn’t linked:" : `${n} Foundry characters aren’t linked:`;
/* Foundry users (#1427, D368): which member each Foundry user is. */
export const FOUNDRY_USERS_TITLE = "Foundry users";
export const FOUNDRY_USER_NOT_LINKED = "not linked to a member";
export const FOUNDRY_USER_GM = "GM";
export const FOUNDRY_PICK_MEMBER = "Choose a member";
export const FOUNDRY_USER_LINK_FAILED = "Quest Board couldn’t link the Foundry user.";
/** How long to wait before asking again after a refresh was accepted. */
const FOUNDRY_REFETCH_MS = 3000;
export const FOUNDRY_NO_CHARACTERS =
  "The world has no player characters yet: a Character actor that a player owns.";

/** "Level 8 Investigator · Skeleton · HP 106/106 · AC 23 · refreshed 5 minutes ago" */
export function foundryText(foundry, now = Date.now()) {
  if (!foundry) return null;
  if (foundry.in_world === false) return FOUNDRY_NOT_IN_WORLD;
  const s = foundry.summary ?? {};
  const has = (v) => v !== null && v !== undefined && v !== "";
  const parts = [];
  const levelClass = [has(s.level) ? `Level ${s.level}` : null, s.class || null].filter(Boolean).join(" ");
  if (levelClass) parts.push(levelClass);
  const kin = s.ancestry || s.heritage;
  if (kin) parts.push(kin);
  if (s.hp && has(s.hp.value) && has(s.hp.max)) parts.push(`HP ${s.hp.value}/${s.hp.max}`);
  if (has(s.ac)) parts.push(`AC ${s.ac}`);
  // Honey Heist (#1528): the two stats that always add up to 6.
  if (has(s.bear)) parts.push(`Bear ${s.bear}`);
  if (has(s.criminal)) parts.push(`Criminal ${s.criminal}`);
  const ago = agoText(foundry.synced_at, now);
  if (ago) parts.push(`refreshed ${ago}`);
  return [FOUNDRY_PREFIX, parts.join(" · ")].filter(Boolean).join(" ");
}

/** A select and its Link button, for choosing what to link to. */
function FoundryPicker({ label, placeholder, options, busy, failed, onLink, onCancel }) {
  const [value, setValue] = useState("");
  return (
    <span className="char__link">
      <Select label={label} value={value} onChange={(e) => setValue(e.target.value)}>
        <option value="">{placeholder}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </Select>
      <Button size="sm" variant="primary" busy={busy} disabled={!value} onClick={() => onLink(value)}>
        {FOUNDRY_LINK}
      </Button>
      <Button size="sm" variant="ghost" onClick={onCancel}>
        {FOUNDRY_CANCEL}
      </Button>
      {failed && <InlineError>{failed}</InlineError>}
    </span>
  );
}

/* ── A character ──────────────────────────────────────────────────────────── */

const emptyCharacter = { name: "", pronouns: "", heard_as: "", sheet_url: "", sheet_notes: "", lore_entry_id: "" };

const fieldsFrom = (c) => ({
  name: c.name ?? "",
  pronouns: c.pronouns ?? "",
  heard_as: (c.heard_as ?? []).join(", "),
  sheet_url: c.sheet_url ?? "",
  sheet_notes: c.sheet_notes ?? "",
  lore_entry_id: c.lore_entry_id ?? "",
});

/**
 * One character's line (CA-037, CA-038).
 *
 * The name is a link to its wiki page when there is one to link to, and plain
 * text otherwise — a resolvable entry, not merely a stored id, because a link
 * to a page that has been deleted is a dead end with a character's name on it.
 */
function CharacterLine({ character, several, canEdit, onEdit, onPlay, playing, startHref }) {
  const past = character.is_active === false;
  const aka = character.heard_as?.length ? `also heard as ${character.heard_as.join(", ")}` : null;
  const meta = [character.pronouns, aka].filter(Boolean).join(" · ");

  return (
    <div className={`char${past ? " char--off" : ""}`}>
      {character.wikiHref ? (
        <a className="char__name char__name--link" href={character.wikiHref}>
          {character.name}
        </a>
      ) : (
        <span className="char__name">{character.name}</span>
      )}
      {past ? <Chip>Past character</Chip> : several ? <Chip kind="on">Playing now</Chip> : null}
      {meta && <span className="char__meta">{meta}</span>}
      {/* IS-276: a typed sheet link, which in a Foundry campaign would give
          way to the actor — see the head of this file for why it does not. */}
      {character.sheet_url && !past && (
        <a
          className="char__sheet"
          href={character.sheet_url}
          target="_blank"
          rel="noopener noreferrer"
        >
          Sheet ↗
        </a>
      )}
      {/* One group, so a narrow row wraps it whole rather than leaving a link
          at the left and its neighbours at the right. */}
      {(canEdit || startHref || (character.sheetHref && !past)) && (
        <span className="char__acts">
          {startHref && (
            <Link className="btn btn--ghost btn--sm" to={startHref} aria-label={`${START_A_CHARACTER} for ${character.name}`}>
              {START_A_CHARACTER}
            </Link>
          )}
          {character.sheetHref && !past && (
            <Link className="btn btn--ghost btn--sm" to={character.sheetHref} aria-label={`${OPEN_THE_SHEET}, ${character.name}`}>
              {OPEN_THE_SHEET}
            </Link>
          )}
          {canEdit && past && (
            <Button size="sm" variant="ghost" busy={playing} onClick={onPlay}>
              {playing ? "Switching…" : "Play this one"}
            </Button>
          )}
          {canEdit && (
            <Button size="sm" variant="ghost" onClick={onEdit}>
              Edit character
            </Button>
          )}
        </span>
      )}
    </div>
  );
}

/**
 * The form under the character it edits (CA-043 to CA-046).
 *
 * A player sets their own sheet link and notes; a GM editing somebody else's
 * character gets the wiki-page choice instead and is told whose the rest is,
 * because the server discards a sheet URL sent by anyone but its owner and a
 * field that is quietly thrown away is worse than a field that is not there.
 */
function CharacterForm({ fields, setFields, entries, own, whose, existing, save, onCancel, onDelete }) {
  const idFor = (k) => `ch-${k}`;
  const first = (fields.name || "this character").split(" ")[0];

  const pickEntry = (entryId) => {
    const entry = entries.find((e) => e.id === entryId);
    setFields((prev) => ({
      ...prev,
      lore_entry_id: entryId,
      ...(entry ? { name: entry.title ?? prev.name, pronouns: entry.pronouns ?? prev.pronouns } : {}),
    }));
  };

  return (
    <div className="mem__form">
      <Form onSubmit={save.run}>
        <FormTwo>
          <Field
            id={idFor("name")}
            label="Character’s name"
            value={fields.name}
            required
            onChange={(e) => setFields((p) => ({ ...p, name: e.target.value }))}
          />
          <PronounField
            id={idFor("pron")}
            label="The character’s pronouns"
            value={fields.pronouns}
            onChange={(pronouns) => setFields((p) => ({ ...p, pronouns }))}
          />
        </FormTwo>
        <Field
          id={idFor("aka")}
          label="Also heard as"
          value={fields.heard_as}
          hint={`Other names people use for ${first}, separated by commas. The transcript counts them as ${first}.`}
          onChange={(e) => setFields((p) => ({ ...p, heard_as: e.target.value }))}
        />
        {own ? (
          <>
            <Field
              id={idFor("sheet")}
              label="Character sheet"
              type="url"
              value={fields.sheet_url}
              hint="A link, optional. Everyone at the table can follow it from this page."
              onChange={(e) => setFields((p) => ({ ...p, sheet_url: e.target.value }))}
            />
            <Textarea
              id={idFor("notes")}
              label="Notes"
              rows={2}
              value={fields.sheet_notes}
              hint="Optional, and yours."
              onChange={(e) => setFields((p) => ({ ...p, sheet_notes: e.target.value }))}
            />
          </>
        ) : (
          existing && (
            <>
              <Select
                id={idFor("wiki")}
                label="Wiki page"
                value={fields.lore_entry_id}
                hint="Picking a page fills in the name and pronouns from it."
                onChange={(e) => pickEntry(e.target.value)}
              >
                <option value="">Match or create one from the name</option>
                {entries.map((entry) => (
                  <option key={entry.id} value={entry.id}>
                    {entry.title}, player character
                  </option>
                ))}
              </Select>
              <p className="form__hint qb-mem__flat">
                The sheet link and notes are {whose}’s to set.
              </p>
            </>
          )
        )}
        {save.failed && <InlineError>{plainError(save.error, "Quest Board couldn’t save the character.")}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>
            {save.busy ? "Saving…" : "Save character"}
          </Button>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          {existing && (
            <span className="qb-mem__end">
              <Button variant="danger" onClick={onDelete}>
                Delete character
              </Button>
            </span>
          )}
        </FormActions>
      </Form>
    </div>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Members() {
  const { id: campaignId } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();

  const [data, setData] = useState(null);
  const [panel, setPanel] = useState(null); // "invite" | "add" | null
  const [editing, setEditing] = useState(null); // { userId, characterId }
  const [fields, setFields] = useState(emptyCharacter);
  const [opened, setOpened] = useState(emptyCharacter);
  const [landed, setLanded] = useState(null); // a character save that has just come back
  const [transfer, setTransfer] = useState(false);
  const [recipient, setRecipient] = useState("");
  const [asking, setAsking] = useState(null); // a modal: what is being asked
  const [failure, setFailure] = useState(null);
  const [queued, setQueued] = useState(null);
  const [rowBusy, setRowBusy] = useState(null); // { userId, what }
  const [importingFor, setImportingFor] = useState(null); // a member: a new character from Pathbuilder (#1388)

  const load = useAsync(async () => {
    const [campaign, members] = await Promise.all([fetchCampaign(campaignId), fetchMembers(campaignId)]);
    const mine = (members ?? []).find((m) => m.user_id === user?.id);
    const manage = mine?.role === "gm" || Boolean(campaign?.is_owner);
    const [offer, requests, stubs, entries, waiting] = await Promise.all([
      manage ? fetchOwnershipOffer(campaignId).catch(() => null) : null,
      manage ? listJoinRequests(campaignId).catch(() => []) : [],
      mine?.role === "gm" ? fetchUnlinkedMembers(campaignId).catch(() => []) : [],
      fetchLoreEntries(campaignId, { entryType: "player_character" }).catch(() => []),
      // Characters begun and not finished, kept to carry on with (Q7).
      fetchCreations(campaignId).catch(() => []),
    ]);
    setData({
      campaign,
      members: members ?? [],
      offer: offer ?? null,
      requests: requests ?? [],
      stubs: stubs ?? [],
      entries: entries ?? [],
      waiting: Array.isArray(waiting) ? waiting : [],
    });
  });

  /* Read on the campaign in the address, not once on mount: the route keeps
     this component alive when the id under it changes. */
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId]);

  const patch = (change) => setData((prev) => (prev ? { ...prev, ...change } : prev));
  const patchMembers = (fn) => setData((prev) => (prev ? { ...prev, members: fn(prev.members) } : prev));

  const campaign = data?.campaign ?? null;
  const members = data?.members ?? [];
  const entries = data?.entries ?? [];
  const waiting = data?.waiting ?? [];
  const mine = members.find((m) => m.user_id === user?.id) ?? null;
  const isGm = mine?.role === "gm";
  const isOwner = Boolean(campaign?.is_owner);
  const ownerId = campaign?.owner?.id ?? null;
  const canManage = isGm || isOwner;
  // Pathbuilder builds Pathfinder 2e characters only (#1388).
  const takesPathbuilder = campaign?.game_system_ref?.key === "pf2e";
  const scope = campaign?.member_search_scope ?? "anyone";
  // A handful of player-character entries, rebuilt per render rather than
  // memoised: `entries` is a fresh array every time `data` is null, so a
  // useMemo over it would recompute anyway and only look as though it did not.
  const entryById = Object.fromEntries(entries.map((e) => [e.id, e]));

  // D57: another member is GM, so the owner has somebody to leave the table
  // to. Without one the control is not drawn at all.
  const anotherGm = members.some((m) => m.role === "gm" && m.user_id !== user?.id);

  const dirty = Boolean(editing) && JSON.stringify(fields) !== JSON.stringify(opened);
  useLeaveGuard(dirty, editing?.characterId ? "this character" : "the new character");

  /* ── What each control does ─────────────────────────────────────────────── */

  const fail = (said, e) => setFailure({ said, detail: plainError(e, "Nothing has changed. Try again.") });

  const act = async (userId, what, fn, said) => {
    setFailure(null);
    setRowBusy({ userId, what });
    try {
      return await fn();
    } catch (e) {
      fail(said, e);
      return undefined;
    } finally {
      setRowBusy(null);
    }
  };

  const busyOn = (userId, what) => rowBusy?.userId === userId && rowBusy?.what === what;

  const changeRole = (member, role) =>
    act(
      member.user_id,
      "role",
      async () => {
        const updated = await setMemberRole(campaignId, member.user_id, role);
        patchMembers((list) =>
          list.map((m) => (m.user_id === member.user_id ? { ...m, ...(updated ?? { role }) } : m)),
        );
      },
      role === "gm"
        ? `Quest Board couldn’t make ${member.display_name} GM`
        : `${member.display_name} is still GM`,
    );

  const remove = (member) =>
    act(
      member.user_id,
      "remove",
      async () => {
        await removeMember(campaignId, member.user_id);
        patchMembers((list) => list.filter((m) => m.user_id !== member.user_id));
      },
      `Quest Board couldn’t remove ${member.display_name}`,
    );

  const answer = async (request, approve) => {
    const answered = await act(
      request.id,
      approve ? "approve" : "decline",
      async () => {
        await (approve ? approveJoinRequest : declineJoinRequest)(campaignId, request.id);
        // Answered from here on, whatever the read below does (#1681).
        setData((prev) =>
          prev ? { ...prev, requests: prev.requests.filter((r) => r.id !== request.id) } : prev,
        );
        return true;
      },
      approve
        ? `Quest Board couldn’t approve ${request.display_name}`
        : `Quest Board couldn’t decline ${request.display_name}`,
    );
    if (!answered || !approve) return;
    try {
      // Re-read rather than inventing the row: it carries a role and a
      // character list the request has not got.
      patch({ members: await fetchMembers(campaignId) });
    } catch {
      setFailure({
        said: `${request.display_name} is in, but isn’t in the list below yet`,
        detail: "Quest Board couldn’t load the members again. Refresh the page to see them.",
      });
    }
  };

  const add = (userId, displayName) =>
    act(
      userId,
      "add",
      async () => {
        const member = await addMember(campaignId, userId);
        patchMembers((list) => [...list, member]);
        setPanel(null);
      },
      `Quest Board couldn’t add ${displayName}`,
    );

  const attach = (stub, userId, displayName) =>
    act(
      userId,
      "attach",
      async () => {
        const member = await assignUnlinkedMember(campaignId, stub.id, userId);
        setData((prev) =>
          prev
            ? { ...prev, members: [...prev.members, member], stubs: prev.stubs.filter((s) => s.id !== stub.id) }
            : prev,
        );
        setAsking(null);
      },
      `Quest Board couldn’t attach ${stub.display_name} to ${displayName}`,
    );

  /* One form at a time: opening another over unsaved changes asks first. */
  const askEdit = (member, character) =>
    dirty ? setAsking({ kind: "swap", member, character }) : startEdit(member, character);

  const startEdit = (member, character) => {
    const next = character ? fieldsFrom(character) : emptyCharacter;
    setFields(next);
    setOpened(next);
    save.reset();
    setEditing({ userId: member.user_id, characterId: character?.id ?? null });
  };

  const save = useAsync(async () => {
    const { userId, characterId } = editing;
    let savedId = characterId;
    const forSomebodyElse = isGm && userId !== user?.id;
    const payload = {
      name: fields.name.trim(),
      pronouns: fields.pronouns.trim() || null,
      // Always a list (#579): an empty box is `[]`, which is how the list is
      // cleared; null would read as "not changing this".
      heard_as: fields.heard_as.split(",").map((a) => a.trim()).filter(Boolean),
    };
    if (!forSomebodyElse) {
      payload.sheet_url = fields.sheet_url.trim() || null;
      payload.sheet_notes = fields.sheet_notes.trim() || null;
    }
    if (characterId) {
      if (forSomebodyElse) payload.lore_entry_id = fields.lore_entry_id || null;
      const saved = await updateCharacter(campaignId, userId, characterId, payload);
      patchMembers((list) =>
        list.map((m) =>
          m.user_id === userId
            ? { ...m, characters: (m.characters ?? []).map((c) => (c.id === saved.id ? saved : c)) }
            : m,
        ),
      );
    } else {
      const saved = await createCharacter(campaignId, userId, payload);
      savedId = saved.id;
      patchMembers((list) =>
        list.map((m) => {
          if (m.user_id !== userId) return m;
          const existing = m.characters ?? [];
          return {
            ...m,
            characters: saved.is_active
              ? [...existing.map((c) => ({ ...c, is_active: false })), saved]
              : [...existing, saved],
          };
        }),
      );
    }
    setLanded({ form: editing, sent: fields, characterId: savedId });
  });

  /* A save closes its form, unless something was typed while it was on its way:
     then the form stays open on what is now an existing character, holding what
     was typed (#1682). */
  if (landed) {
    setLanded(null);
    if (editing === landed.form) {
      if (JSON.stringify(fields) === JSON.stringify(landed.sent)) {
        setEditing(null);
      } else {
        setEditing({ ...editing, characterId: landed.characterId });
        setOpened(landed.sent);
      }
    }
  }

  const drop = useAsync(async (member, character) => {
    await deleteCharacter(campaignId, member.user_id, character.id);
    patchMembers((list) =>
      list.map((m) => {
        if (m.user_id !== member.user_id) return m;
        const left = (m.characters ?? []).filter((c) => c.id !== character.id);
        // The backend promotes the lowest `position` when the active one goes.
        if (character.is_active && left.length > 0) {
          const next = left.reduce((min, c) => (c.position < min.position ? c : min));
          return { ...m, characters: left.map((c) => ({ ...c, is_active: c.id === next.id })) };
        }
        return { ...m, characters: left };
      }),
    );
    setEditing(null);
    setAsking(null);
  });

  const play = (member, character) =>
    act(
      character.id,
      "play",
      async () => {
        const active = await activateCharacter(campaignId, member.user_id, character.id);
        patchMembers((list) =>
          list.map((m) =>
            m.user_id === member.user_id
              ? { ...m, characters: (m.characters ?? []).map((c) => ({ ...c, is_active: c.id === active.id })) }
              : m,
          ),
        );
      },
      `${character.name} isn’t the one being played`,
    );

  const stepDown = useAsync(async () => {
    const updated = await setMemberRole(campaignId, user.id, "player");
    patchMembers((list) =>
      list.map((m) => (m.user_id === user.id ? { ...m, ...(updated ?? { role: "player" }) } : m)),
    );
    setAsking(null);
  });

  const offer = useAsync(async () => {
    const created = await offerOwnership(campaignId, recipient);
    patch({ offer: created });
    setTransfer(false);
    setRecipient("");
  });

  const cancelOffer = useAsync(async () => {
    await cancelOwnershipOffer(campaignId);
    patch({ offer: null });
  });

  const erase = useAsync(async (member) => {
    await eraseMemberRecordings(campaignId, member.user_id);
    setAsking(null);
    setQueued(member.display_name);
  });

  // What the erase would take, counted by the erase's own plan (#778) and
  // read as its confirmation opens — so "Ade's audio from 11 sessions" is the
  // erase's number, not an estimate beside it.
  const reach = useAsync(async (member) => fetchMemberRecordings(campaignId, member.user_id));

  const leave = useAsync(async () => {
    await leaveCampaign(campaignId);
    navigate("/dashboard");
  });

  /* ── Drawing it ─────────────────────────────────────────────────────────── */

  const askErase = (member) => {
    // CA-004: the banner stays until the next erase is opened, not on a timer
    // — it is still there if the GM looks away and comes back.
    setQueued(null);
    erase.reset();
    reach.run(member);
    setAsking({ kind: "erase", member });
  };

  /* ── Foundry (#8) ───────────────────────────────────────────────────────── */

  const [foundry, setFoundry] = useState(null); // the actors answer; null when there is nothing to show
  const [foundryNote, setFoundryNote] = useState(null);
  const [foundryError, setFoundryError] = useState(null);
  const [picking, setPicking] = useState(null); // an actor's document id, or a character id

  const actorsLoad = useAsync(async () => {
    try {
      setFoundry(await fetchFoundryActors(campaignId));
    } catch {
      setFoundry(null);
    }
  });
  const { run: loadActors } = actorsLoad;
  useEffect(() => {
    if (isGm) loadActors();
  }, [isGm, campaignId, loadActors]);

  // After the list has redrawn, put focus where the action was, not on <body>.
  const focusSoon = (id) => setTimeout(() => document.getElementById(id)?.focus(), 0);

  const refetchTimer = useRef(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      clearTimeout(refetchTimer.current);
    };
  }, []);

  const refreshActors = useAsync(async () => {
    setFoundryNote(null);
    setFoundryError(null);
    try {
      await refreshFoundryActors(campaignId);
    } catch (err) {
      setFoundryError(plainError(err, FOUNDRY_REFRESH_FAILED));
      return;
    }
    setFoundryNote(FOUNDRY_ASKED);
    clearTimeout(refetchTimer.current);
    refetchTimer.current = setTimeout(async () => {
      // A refresh can auto-link characters, so the members change too.
      const [fresh] = await Promise.all([fetchMembers(campaignId).catch(() => null), loadActors()]);
      if (fresh && mounted.current) patchMembers(() => fresh);
    }, FOUNDRY_REFETCH_MS);
  });

  const relink = useAsync(async (characterId, documentId, focusTo) => {
    setFoundryError(null);
    try {
      await linkFoundryActor(campaignId, characterId, documentId);
    } catch (err) {
      setFoundryError(plainError(err, FOUNDRY_LINK_FAILED));
      return;
    }
    setPicking(null);
    const [fresh] = await Promise.all([fetchMembers(campaignId).catch(() => null), loadActors()]);
    if (fresh) patchMembers(() => fresh);
    focusSoon(focusTo);
  });

  const relinkUser = useAsync(async (foundryUserId, memberId, focusTo) => {
    setFoundryError(null);
    try {
      await linkFoundryUser(campaignId, foundryUserId, memberId);
    } catch (err) {
      setFoundryError(plainError(err, FOUNDRY_USER_LINK_FAILED));
      return;
    }
    setPicking(null);
    await loadActors();
    focusSoon(focusTo);
  });

  const allCharacters = members.flatMap((m) =>
    (m.characters ?? []).map((c) => ({ value: c.id, label: `${c.name} (${m.display_name})` })),
  );
  const actors = foundry?.supported ? foundry.actors ?? [] : [];
  const unlinkedActors = actors.filter((a) => !a.character_id);
  const actorOptions = actors.map((a) => ({ value: a.document_id, label: a.name }));

  const foundryUsers = foundry?.supported ? foundry.users ?? [] : [];
  const memberOptions = members.map((m) => ({ value: m.user_id, label: m.display_name }));
  const memberName = (id) => members.find((m) => m.user_id === id)?.display_name ?? null;

  const foundryLine = (c) => {
    const text = foundryText(c.foundry);
    const lineId = `foundry-line-${c.id}`;
    return (
      <div className="char char--foundry" id={lineId} tabIndex={-1}>
        <span className="char__meta">{text}</span>
        {isGm && foundry?.supported && picking !== c.id && (
          <span className="char__acts">
            <Button size="sm" variant="ghost" aria-label={`${FOUNDRY_CHANGE}, ${c.name}`} onClick={() => setPicking(c.id)}>
              {FOUNDRY_CHANGE}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              aria-label={`${FOUNDRY_UNLINK}, ${c.name}`}
              onClick={() => relink.run(c.id, null, lineId)}
            >
              {FOUNDRY_UNLINK}
            </Button>
          </span>
        )}
        {isGm && picking === c.id && (
          <FoundryPicker
            label={`${FOUNDRY_PICK_ACTOR} for ${c.name}`}
            placeholder={FOUNDRY_PICK_ACTOR}
            options={actorOptions}
            busy={relink.busy}
            failed={foundryError}
            onLink={(documentId) => relink.run(c.id, documentId, lineId)}
            onCancel={() => setPicking(null)}
          />
        )}
      </div>
    );
  };

  const foundryBlock = () => {
    if (!isGm || !foundry?.supported) return null;
    const ago = agoText(foundry.synced_at);
    return (
      <div className="qb-mem__foundry" id="foundry-block" tabIndex={-1}>
        <div className="char">
          <span className="char__name">
            {FOUNDRY_BLOCK_TITLE} · <span className="char__meta">{ago ? `refreshed ${ago}` : FOUNDRY_NOT_REFRESHED}</span>
          </span>
          <span className="char__acts">
            <Button size="sm" busy={refreshActors.busy} onClick={() => refreshActors.run()}>
              {FOUNDRY_REFRESH}
            </Button>
          </span>
        </div>
        {foundryNote && (
          <p className="char__meta qb-mem__flat" role="status">
            {foundryNote}
          </p>
        )}
        {foundryError && picking === null && <InlineError>{foundryError}</InlineError>}
        {foundry.synced_at && actors.length === 0 && (
          <p className="char__meta qb-mem__flat">{FOUNDRY_NO_CHARACTERS}</p>
        )}
        {foundryUsers.length > 0 && (
          <div className="qb-mem__unlinked">
            <p className="qb-mem__flat">{FOUNDRY_USERS_TITLE}</p>
            <ul className="qb-mem__actors">
              {foundryUsers.map((u) => {
                const key = `user:${u.user_id}`;
                const who = u.member_id ? memberName(u.member_id) : null;
                return (
                  <li key={u.user_id} className="char" id={`foundry-user-${u.user_id}`} tabIndex={-1}>
                    <span className="char__name">
                      {u.name}
                      {u.is_gm ? ` (${FOUNDRY_USER_GM})` : ""}
                    </span>
                    <span className="char__meta">{who ?? FOUNDRY_USER_NOT_LINKED}</span>
                    {picking === key ? (
                      <FoundryPicker
                        label={`${FOUNDRY_PICK_MEMBER} for ${u.name}`}
                        placeholder={FOUNDRY_PICK_MEMBER}
                        options={memberOptions}
                        busy={relinkUser.busy}
                        failed={foundryError}
                        onLink={(memberId) => relinkUser.run(u.user_id, memberId, `foundry-user-${u.user_id}`)}
                        onCancel={() => setPicking(null)}
                      />
                    ) : (
                      <span className="char__acts">
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={`${who ? FOUNDRY_CHANGE : FOUNDRY_LINK_TO}, ${u.name}`}
                          onClick={() => setPicking(key)}
                        >
                          {who ? FOUNDRY_CHANGE : FOUNDRY_LINK_TO}
                        </Button>
                        {who && (
                          <Button
                            size="sm"
                            variant="ghost"
                            aria-label={`${FOUNDRY_UNLINK}, ${u.name}`}
                            onClick={() => relinkUser.run(u.user_id, null, `foundry-user-${u.user_id}`)}
                          >
                            {FOUNDRY_UNLINK}
                          </Button>
                        )}
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {unlinkedActors.length > 0 && (
          <div className="qb-mem__unlinked">
            <p className="qb-mem__flat">{unlinkedLine(unlinkedActors.length)}</p>
            <ul className="qb-mem__actors">
              {unlinkedActors.map((a) => (
                <li key={a.document_id} className="char">
                  <span className="char__name">{a.name}</span>
                  {picking === a.document_id ? (
                    <FoundryPicker
                      label={`${FOUNDRY_PICK_CHARACTER} for ${a.name}`}
                      placeholder={FOUNDRY_PICK_CHARACTER}
                      options={allCharacters}
                      busy={relink.busy}
                      failed={foundryError}
                      onLink={(characterId) => relink.run(characterId, a.document_id, "foundry-block")}
                      onCancel={() => setPicking(null)}
                    />
                  ) : (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`${FOUNDRY_LINK_TO} ${a.name}`}
                      onClick={() => setPicking(a.document_id)}
                    >
                      {FOUNDRY_LINK_TO}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  };

  const characterLines = (member) => {
    const list = [...(member.characters ?? [])].sort((a, b) => a.position - b.position);
    return list.map((c) => {
      const entry = c.lore_entry_id ? entryById[c.lore_entry_id] : null;
      return {
        ...c,
        wikiHref: entry ? `/campaigns/${campaignId}/wiki/${c.lore_entry_id}` : null,
        // The page says whether it has a finished sheet (lane 11 PR 15) — the
        // one source for CAMP-8's "Open the sheet", so a page this reader
        // can't open offers none.
        sheetHref:
          entry?.sheet && entry.sheet.status !== "creating"
            ? `/campaigns/${campaignId}/wiki/${c.lore_entry_id}/sheet`
            : null,
      };
    });
  };

  const memberRow = (member, index) => {
    const you = member.user_id === user?.id;
    const gm = member.role === "gm";
    const owns = member.user_id === ownerId;
    const canEdit = isGm || you;
    const chars = characterLines(member);
    // Q7: what was begun for this person; a begun character that names one of their lines sits under it.
    const begun = waiting.filter((w) => w.for_user_id === member.user_id);
    const namesLine = (w, c) =>
      Boolean(w.character_id && w.character_id === c.id) ||
      Boolean(w.lore_entry_id && w.lore_entry_id === c.lore_entry_id);
    const waitingFor = (c) => begun.filter((w) => namesLine(w, c));
    const loose = begun.filter((w) => !chars.some((c) => namesLine(w, c)));
    const carryOn = (w) => (
      <div key={w.sheet_id} className="char char__carry">
        <Link className="btn btn--ghost btn--sm qb-mem__flush" to={`/campaigns/${campaignId}/sheets/${w.sheet_id}/start`}>
          {CARRY_ON_WITH} {w.name ?? "a new character"}
        </Link>
      </div>
    );
    const editingHere = editing?.userId === member.user_id;

    const acts = [];
    if (canManage && !you) {
      if (isOwner) {
        acts.push(
          <Button
            key="role"
            size="sm"
            variant="ghost"
            busy={busyOn(member.user_id, "role")}
            onClick={() => changeRole(member, gm ? "player" : "gm")}
          >
            {busyOn(member.user_id, "role")
              ? gm
                ? "Removing GM…"
                : "Making GM…"
              : gm
                ? "Remove GM"
                : "Make GM"}
          </Button>,
        );
      }
      // Erasing is the GM's, as the server has it — an owner who is only a
      // player cannot reach the recordings either.
      if (isGm) {
        acts.push(
          <Button key="erase" size="sm" variant="ghost" onClick={() => askErase(member)}>
            Erase recordings
          </Button>,
        );
      }
      // #644: nobody removes the owner; a GM who is not the owner removes
      // players only, because removing a GM also takes their role away and
      // roles are the owner's. The last GM is *not* protected — see the head.
      if (!owns && (isOwner || !gm)) {
        acts.push(
          <Button
            key="remove"
            size="sm"
            variant="ghost"
            busy={busyOn(member.user_id, "remove")}
            onClick={() => setAsking({ kind: "remove", member })}
          >
            Remove {member.display_name}
          </Button>,
        );
      }
    }
    if (you && isOwner) {
      // D57. Absent, not greyed, when nobody else is GM.
      if (gm && anotherGm) {
        acts.push(
          <Button key="step" size="sm" variant="ghost" onClick={() => setAsking({ kind: "step" })}>
            Step down as GM
          </Button>,
        );
      }
      if (!data?.offer && !transfer) {
        const alone = members.length < 2;
        acts.push(
          <Button
            key="hand"
            size="sm"
            variant="ghost"
            why={alone ? "Add another member first." : undefined}
            onClick={() => setTransfer(true)}
          >
            Hand over ownership…
          </Button>,
        );
      }
    }

    return (
      <div className="mem" key={member.user_id}>
        <div className="mem__top">
          <div className="mem__who">
            <PersonDisc initial={initialOf(member.display_name)} gm={gm} pc={(index % 6) + 1} />
            <div>
              <div className="mem__name">
                <span className="qb-mem__person">{member.display_name}</span>
                {you && <span className="faint qb-mem__you">(you)</span>}
                {/* IS-230: the person's own, never the character's. */}
                {member.pronouns && <span className="mem__pron">{member.pronouns}</span>}
                {gm ? <Chip icon="gm">GM</Chip> : <Chip>Player</Chip>}
                {owns && <Chip icon="owner">Owner</Chip>}
              </div>
              {/* #1116 (D290): the GMs and the owner read an address; the server
                  already sends none to anyone else, and a player's own is on their Profile. */}
              {canManage && member.email && (
                <div className="muted qb-mem__mail">
                  <a href={`mailto:${member.email}`}>{member.email}</a>
                </div>
              )}
            </div>
          </div>
          {acts.length > 0 && <div className="mem__acts">{acts}</div>}
        </div>

        <div className="chars">
          {chars.length === 0 && !editingHere && (
            <div className="char">
              <span className="char__meta">
                {gm ? "Runs the table. No character." : "No character yet."}
              </span>
            </div>
          )}
          {chars.map((c) => (
            <div key={c.id}>
              <CharacterLine
                character={c}
                several={chars.length > 1}
                canEdit={canEdit && editing?.characterId !== c.id}
                playing={busyOn(c.id, "play")}
                onPlay={() => play(member, c)}
                onEdit={() => askEdit(member, c)}
                startHref={
                  canEdit && c.is_active !== false && !c.sheetHref && waitingFor(c).length === 0
                    ? `/campaigns/${campaignId}/characters/new?character=${c.id}${you ? "" : `&for=${member.user_id}`}`
                    : null
                }
              />
              {c.foundry && foundryLine(c)}
              {waitingFor(c).map((w) => carryOn(w))}
              {editing?.userId === member.user_id && editing?.characterId === c.id && (
                <CharacterForm
                  fields={fields}
                  setFields={setFields}
                  entries={entries}
                  own={you}
                  whose={member.display_name}
                  existing
                  save={save}
                  onCancel={() => setEditing(null)}
                  onDelete={() => setAsking({ kind: "drop", member, character: c })}
                />
              )}
            </div>
          ))}
          {editingHere && editing.characterId === null && (
            <CharacterForm
              fields={fields}
              setFields={setFields}
              entries={entries}
              own={you}
              whose={member.display_name}
              existing={false}
              save={save}
              onCancel={() => setEditing(null)}
            />
          )}
          {/* Q7: a begun character with no line of its own yet. */}
          {loose.map((w) => carryOn(w))}
          {canEdit && !editingHere && (
            <div className="row-wrap">
              <Button variant="ghost" size="sm" className="qb-mem__flush" onClick={() => askEdit(member, null)}>
                + Add a character
              </Button>
              <Link
                className="btn btn--ghost btn--sm qb-mem__flush"
                to={`/campaigns/${campaignId}/characters/new${you ? "" : `?for=${member.user_id}`}`}
                aria-label={you ? START_A_CHARACTER : `${START_A_CHARACTER} for ${member.display_name}`}
              >
                {START_A_CHARACTER}
              </Link>
              {takesPathbuilder && (
                <Button
                  variant="ghost"
                  size="sm"
                  className="qb-mem__flush"
                  aria-haspopup="dialog"
                  aria-label={you ? `${IMPORT_FROM_PATHBUILDER}…` : `${IMPORT_FROM_PATHBUILDER} for ${member.display_name}…`}
                  onClick={() => setImportingFor(member)}
                >
                  {IMPORT_FROM_PATHBUILDER}…
                </Button>
              )}
            </div>
          )}
        </div>

        {transfer && you && isOwner && (
          <div className="mem__form">
            <Form onSubmit={offer.run}>
              <Select
                label="Offer the campaign to"
                value={recipient}
                onChange={(e) => setRecipient(e.target.value)}
              >
                <option value="">Choose someone at this table</option>
                {members
                  .filter((m) => m.user_id !== ownerId)
                  .map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.display_name}
                    </option>
                  ))}
              </Select>
              <p className="form__hint qb-mem__flat">
                Owning it means archiving, deleting, handing it on and choosing who’s GM. You
                stay GM unless the new owner changes that. They have a week to accept; nothing
                changes until they do.
              </p>
              {offer.failed && (
                <InlineError>{plainError(offer.error, "Quest Board couldn’t make the offer.")}</InlineError>
              )}
              <FormActions>
                <Button
                  type="submit"
                  variant="primary"
                  busy={offer.busy}
                  why={!recipient ? "Choose someone first." : undefined}
                >
                  {offer.busy ? "Offering…" : "Offer ownership"}
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => {
                    setTransfer(false);
                    setRecipient("");
                  }}
                >
                  Cancel
                </Button>
              </FormActions>
            </Form>
          </div>
        )}
      </div>
    );
  };

  const total = members.length;
  const playing = members.filter((m) => (m.characters ?? []).some((c) => c.is_active !== false)).length;
  const past = members.reduce(
    (n, m) => n + (m.characters ?? []).filter((c) => c.is_active === false).length,
    0,
  );

  const banners = [];
  if (queued) {
    banners.push({
      id: "queued",
      kind: "quiet",
      title: "Erasure queued",
      desc: `Quest Board is removing ${queued}’s voice from every recorded session. It continues if you leave this page.`,
    });
  }
  if (failure) {
    banners.push({
      id: "failure",
      kind: "warn",
      title: failure.said,
      desc: failure.detail,
      actions: (
        <Button size="sm" variant="ghost" onClick={() => setFailure(null)}>
          Dismiss
        </Button>
      ),
    });
  }
  if (isOwner && data?.offer) {
    banners.push({
      id: "offer",
      kind: "gm",
      icon: "owner",
      title: `You’ve offered this campaign to ${data.offer.to_user?.display_name ?? "another member"}`,
      desc: `Waiting for them to accept. The offer expires on ${dateText(data.offer.expires_at)}.`,
      actions: (
        <Button size="sm" busy={cancelOffer.busy} onClick={() => cancelOffer.run()}>
          Cancel offer
        </Button>
      ),
    });
  }

  const asked = asking?.kind;

  return (
    <Doc className="qb qb-mem" label={MEMBERS}>
      {/* The head is written out rather than handed to `Doc`'s `title`/`lead`
          props, because the drawing puts the two controls on the heading's own
          line and `Doc`'s meta row sits under the lead. Same classes, so the
          kit still owns how it looks. */}
      <div className="spread qb-mem__top">
        <h1>{MEMBERS}</h1>
        {canManage && data && (
          <div className="row-wrap">
            <Button
              size="sm"
              aria-pressed={panel === "add"}
              aria-label={panel === "add" ? "Close adding someone" : undefined}
              onClick={() => setPanel(panel === "add" ? null : "add")}
            >
              {panel === "add" ? (
                "Close"
              ) : (
                <>
                  <Icon name="add" /> Add someone
                </>
              )}
            </Button>
            <Button
              size="sm"
              variant={panel === "invite" ? "default" : "primary"}
              aria-pressed={panel === "invite"}
              onClick={() => setPanel(panel === "invite" ? null : "invite")}
            >
              {panel === "invite" ? (
                "Hide invite"
              ) : (
                <>
                  <Icon name="invite" /> Invite players
                </>
              )}
            </Button>
          </div>
        )}
      </div>
      {data && (
        <p className="doc__lead">
          {leadFor({ total, playing, past, alone: total === 1 && Boolean(mine) })}
        </p>
      )}

      {(load.status === "idle" || load.busy) && <Busy>Reading who’s at this table…</Busy>}

      {load.failed && (
        <Banner
          kind="warn"
          title="Quest Board couldn’t load who’s at this table"
          actions={
            <Button size="sm" onClick={load.retry}>
              Try again
            </Button>
          }
        >
          Try again in a moment.
        </Banner>
      )}

      {banners.length > 0 && <Banners items={banners} className="qb-mem__banners" />}

      {data && (
        <>
          {panel === "invite" && (
            <SectionBoundary name="The invite link">
              <InviteLink campaignId={campaignId} approval={campaign?.join_requires_approval} />
            </SectionBoundary>
          )}

          {panel === "add" && (
            <SectionBoundary name="Add someone">
              <FindSomeone
                campaignId={campaignId}
                label="Add someone who already has an account"
                hint={scopeLine(scope)}
                addLabel="Add"
                busyFor={rowBusy?.what === "add" ? rowBusy.userId : null}
                onPick={add}
                empty={(q) =>
                  `No account found for “${q}”. Send the link instead: they can make an account when they open it.`
                }
                invite={<InviteLink campaignId={campaignId} compact />}
              />
            </SectionBoundary>
          )}

          {canManage && data.requests.length > 0 && (
            <SectionBoundary name="Waiting for you to approve">
              <Section
                first
                title={
                  <>
                    <Icon name="needs-you" /> Waiting for you to approve{" "}
                    <span className="faint qb-mem__n">· {data.requests.length}</span>
                  </>
                }
              >
                <List>
                  {data.requests.map((r) => (
                    <ListRow
                      key={r.id}
                      leading={<PersonDisc initial={initialOf(r.display_name)} />}
                      title={r.display_name}
                      sub={[
                        r.invite_label ? `Used the link labeled “${r.invite_label}”` : "Used an invite link",
                        agoText(r.requested_at),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                      end={
                        <span className="row-wrap">
                          <Button
                            size="sm"
                            variant="primary"
                            busy={busyOn(r.id, "approve")}
                            disabled={busyOn(r.id, "decline")}
                            onClick={() => answer(r, true)}
                          >
                            {busyOn(r.id, "approve") ? "Approving…" : "Approve"}
                          </Button>
                          <Button
                            size="sm"
                            busy={busyOn(r.id, "decline")}
                            disabled={busyOn(r.id, "approve")}
                            onClick={() => answer(r, false)}
                          >
                            {busyOn(r.id, "decline") ? "Declining…" : "Decline"}
                          </Button>
                        </span>
                      }
                    />
                  ))}
                </List>
                <p className="faint qb-mem__note">
                  You haven’t approved them to view the campaign yet.
                </p>
              </Section>
            </SectionBoundary>
          )}

          <SectionBoundary name="At this table">
            <Section
              first={!(canManage && data.requests.length > 0)}
              title={
                <>
                  <Icon name="members" /> At this table{" "}
                  <span className="faint qb-mem__n">· {total}</span>
                </>
              }
            >
              {foundryBlock()}
              <div className="mlist">{members.map(memberRow)}</div>
            </Section>
          </SectionBoundary>

          {isGm && data.stubs.length > 0 && (
            <SectionBoundary name="Imported, with nobody attached">
              <Section
                title={
                  <>
                    <Icon name="warning" /> Imported, with nobody attached{" "}
                    <span className="faint qb-mem__n">· {data.stubs.length}</span>
                  </>
                }
              >
                {/* An unfinished import is a one-off flow, which D20 exempts. */}
                <p className="muted qb-mem__wide">
                  This came in with the campaign file: a character and a name, with no account.
                  Attach it to someone and it becomes an ordinary member, keeping its wiki pages.
                </p>
                <div className="mlist">
                  {data.stubs.map((stub) => (
                    <div className="mem" key={stub.id}>
                      <div className="mem__top">
                        <div className="mem__who">
                          <PersonDisc initial={initialOf(stub.display_name)} off />
                          <div>
                            <div className="mem__name">
                              <span className="qb-mem__person">{stub.display_name}</span>
                              {stub.role === "gm" ? <Chip icon="gm">GM</Chip> : <Chip>Player</Chip>}
                            </div>
                          </div>
                        </div>
                        {asking?.kind !== "attach" || asking.stub.id !== stub.id ? (
                          <div className="mem__acts">
                            <Button size="sm" onClick={() => setAsking({ kind: "attach", stub })}>
                              Attach to an account
                            </Button>
                          </div>
                        ) : null}
                      </div>
                      <div className="chars">
                        {stub.character_name && (
                          <div className="char">
                            {stub.character_lore_entry_id ? (
                              <a
                                className="char__name char__name--link"
                                href={`/campaigns/${campaignId}/wiki/${stub.character_lore_entry_id}`}
                              >
                                {stub.character_name}
                              </a>
                            ) : (
                              <span className="char__name">{stub.character_name}</span>
                            )}
                            {stub.character_pronouns && (
                              <span className="char__meta">{stub.character_pronouns}</span>
                            )}
                          </div>
                        )}
                        {stub.owner_assignments?.length > 0 && (
                          <div className="row-wrap">
                            {stub.owner_assignments.map((a) => (
                              <Chip key={`${a.lore_entry_id}-${a.owner_role}`} icon="owner">
                                {cap(a.owner_role)} owner of “{a.lore_entry_title}”
                              </Chip>
                            ))}
                          </div>
                        )}
                      </div>
                      {asking?.kind === "attach" && asking.stub.id === stub.id && (
                        <div className="mem__form">
                          <FindSomeone
                            campaignId={campaignId}
                            label={`Whose account is ${stub.display_name}?`}
                            hint={`${scopeLine(scope)} Only people who aren’t at this table yet.`}
                            addLabel="Attach"
                            busyFor={rowBusy?.what === "attach" ? rowBusy.userId : null}
                            onPick={(userId, name) => attach(stub, userId, name)}
                            empty={() =>
                              "Nobody by that name who isn’t already at this table. They may need an invite first."
                            }
                          />
                          <div className="row-wrap qb-mem__note">
                            <Button size="sm" variant="ghost" onClick={() => setAsking(null)}>
                              Cancel
                            </Button>
                          </div>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </Section>
            </SectionBoundary>
          )}

          {/* #644: anyone but the owner may leave, the last GM included. The
              owner hands the campaign over first. */}
          {mine && !isOwner && (
            <SectionBoundary name="Leaving">
              <Section
                title={
                  <>
                    <Icon name="leave" /> Leaving
                  </>
                }
              >
                <p className="muted qb-mem__wide">
                  You can leave this campaign at any time. You’d need a new invite to come back. What you’ve written stays, and so do recordings of you. To have those erased, ask a GM before you leave.
                </p>
                <Button
                  size="sm"
                  onClick={() => {
                    leave.reset();
                    setAsking({ kind: "leave" });
                  }}
                >
                  Leave the campaign
                </Button>
              </Section>
            </SectionBoundary>
          )}
        </>
      )}

      {/* ── What the page stops for ──────────────────────────────────────────
          Each is mounted only while it is being asked, rather than kept in the
          document with `open` false: four of the five are *about* somebody,
          and a dialog holding a half-written title for nobody is a sentence
          waiting to be read out by mistake. */}

      {importingFor && (
        <ImportPathbuilder
          campaignId={campaignId}
          newFor={{
            forUserId: importingFor.user_id === user?.id ? null : importingFor.user_id,
            whose: importingFor.user_id === user?.id ? null : importingFor.display_name,
          }}
          onImported={(answer) => {
            setImportingFor(null);
            if (answer?.lore_entry_id) navigate(`/campaigns/${campaignId}/wiki/${answer.lore_entry_id}/sheet`);
            else run();
          }}
          onClose={() => setImportingFor(null)}
        />
      )}

      {asked === "step" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        title="Step down as GM?"
        actions={
          <>
            <Button onClick={() => setAsking(null)}>Stay GM</Button>
            <Button variant="primary" busy={stepDown.busy} onClick={() => stepDown.run()}>
              Step down as GM
            </Button>
          </>
        }
      >
        <p>
          {members
            .filter((m) => m.role === "gm" && m.user_id !== user?.id)
            .map((m) => m.display_name)
            .join(" and ") || "The other GM"}{" "}
          stays GM and runs the table. You stay the owner and can make yourself GM again.
        </p>
        {stepDown.failed && (
          <InlineError>{plainError(stepDown.error, "You’re still GM.")}</InlineError>
        )}
      </Modal>
      )}

      {asked === "remove" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        tier="confirm"
        title={`Remove ${asking.member.display_name}?`}
        consequence="They lose access to this campaign at once, and they’d need a new invite to come back. What they’ve written stays, and so do recordings of them. To erase those, do it before you remove them."
        confirmLabel={`Remove ${asking.member.display_name}`}
        confirmVariant="danger"
        onConfirm={async () => {
          const member = asking.member;
          setAsking(null);
          await remove(member);
        }}
      />
      )}

      {asked === "drop" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        tier="confirm"
        title={`Delete ${asking.character.name}?`}
        consequence={`${asking.character.name} comes off ${asking.member.display_name}’s list, and the wiki page is no longer linked to them. The page itself stays, and so does every transcript that names ${asking.character.name}.`}
        confirmLabel={drop.busy ? "Deleting…" : "Delete the character"}
        confirmVariant="danger"
        busy={drop.busy}
        onConfirm={() => drop.run(asking.member, asking.character)}
      >
        {drop.failed && (
          <InlineError>{plainError(drop.error, "Quest Board couldn’t delete the character.")}</InlineError>
        )}
      </Modal>
      )}

      {asked === "leave" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        tier="confirm"
        title={`Leave “${campaign?.name ?? "this campaign"}”?`}
        consequence="You’d need a new invite to come back. What you’ve written stays, and so do recordings of you. To have those erased, ask a GM before you leave."
        confirmLabel="Leave the campaign"
        confirmVariant="danger"
        busy={leave.busy}
        onConfirm={() => leave.run()}
      >
        {leave.failed && (
          <InlineError>{whyNot(leave.error, "take you out of this campaign")} You’re still in it.</InlineError>
        )}
      </Modal>
      )}

      {asked === "swap" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        tier="confirm"
        title="Discard your changes?"
        consequence={
          editing?.characterId
            ? "You’ve changed another character and haven’t saved it. Opening this one discards those changes."
            : "You’ve started another character and haven’t saved it. Opening this one discards what you’ve typed."
        }
        confirmLabel="Discard the changes"
        confirmVariant="danger"
        onConfirm={() => {
          setAsking(null);
          startEdit(asking.member, asking.character);
        }}
      />
      )}

      {/* CA-203 to CA-206. The typed-name tier (D12): it reaches every session
          this campaign has recorded and it cannot be undone. */}
      {asked === "erase" && (
      <Modal
        open
        onClose={() => setAsking(null)}
        tier="typed"
        typedName={asking.member.display_name}
        title={`Erase ${asking.member.display_name}’s recordings`}
        confirmLabel={erase.busy ? "Erasing…" : "Erase the recordings"}
        confirmVariant="danger"
        busy={erase.busy}
        onConfirm={() => erase.run(asking.member)}
      >
        <p>
          This removes {asking.member.display_name}’s voice from every recording this campaign
          holds, redacts their lines from every transcript, and deletes any quote attributed to
          them. Recaps and summaries stay as written, so the story that was told stays whole.{" "}
          <b className="modal__danger">
            {eraseReach(
              asking.member.display_name,
              reach.status === "done" ? reach.result : null,
            )}
          </b>
        </p>
        {erase.failed && (
          <InlineError>
            {plainError(erase.error, "Quest Board couldn’t start the erasure. Nothing has changed. Try again.")}
          </InlineError>
        )}
      </Modal>
      )}
    </Doc>
  );
}
