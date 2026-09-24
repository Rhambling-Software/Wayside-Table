/**
 * SessionShelf — the Session Reference Shelf board (#240; glance faces #242;
 * spotlight #243; fast retrieval #246).
 *
 * A per-session, full-screen surface a GM keeps open during play. Cards
 * (generated content or pinned wiki entries — added via #241) are laid out on a
 * freeform board; the GM drags each to a fixed position (never auto-reflowed),
 * resizes it (corner grip), jots tonight-notes on it, and removes it when done.
 *
 * Each card shows a compact glance face by default (structured for NPCs, a
 * clamped gist otherwise) with full detail one tap away. One card can be put on
 * a large "now playing" spotlight stage — number keys 1-9 or the card's stage
 * button pick it, arrows/[ ] swap, Esc clears; the board card never moves.
 * Ctrl-K opens a quick-switcher over tonight's shelf (then the wiki). GM-only.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import ColdOpenPanel from "../components/ColdOpenPanel.jsx";
import InlineError from "../components/InlineError.jsx";
import { useUnsavedChangesWarning } from "../hooks/useUnsavedChangesWarning.jsx";
import ShelfPalette from "../components/ShelfPalette.jsx";
import { npcGlance } from "../components/generationPreview.js";
import { cardText, cardTitle } from "../components/shelfText.js";
import {
  copyShelfFrom, deleteShelfCard, fetchSessionReveals, fetchShelf, pinShelfCard,
  promoteShelfCard, revealShelfCard, revokeSessionReveal, unpinShelfCard, updateShelfCard,
} from "../api/shelf.js";
import { fetchSession, fetchSessions } from "../api/sessions.js";
import { useDeclareCampaign } from "../components/CampaignContext.jsx";
import { THE_SHELF } from "../vocabulary.js";

// Reveal surfaces (#245). The backend registry is authoritative about which
// exist; these are the ones with a control here. A new surface (a Foundry scene)
// becomes another entry once the backend accepts its name.
const REVEAL_PLAYERS = "players";
const REVEAL_TARGET_OPTIONS = [
  { value: REVEAL_PLAYERS, label: "Players", hint: "in Quest Board" },
  { value: "discord", label: "Discord", hint: "the campaign channel" },
];

const KIND_BADGES = {
  generation: { label: "Generated", color: "text-indigo-400" },
  lore: { label: "Wiki", color: "text-emerald-400" },
  note: { label: "Note", color: "text-amber-400" },
};

const DEFAULT_W = 240;
const DEFAULT_H = 220;
const MIN_W = 180;
const MIN_H = 120;
// A gist shorter than this fits the glance with nothing hidden, so no toggle.
const GIST_EXPAND_THRESHOLD = 140;

// A placed card uses its stored geometry; a never-placed one cascades by index
// so cards don't stack at the origin. Width/height fall back to the defaults.
function positionFor(card, index) {
  const p = card.position || {};
  const x = typeof p.x === "number" ? p.x : 24 + (index % 4) * 280;
  const y = typeof p.y === "number" ? p.y : 24 + Math.floor(index / 4) * 250;
  const w = typeof p.w === "number" ? p.w : DEFAULT_W;
  const h = typeof p.h === "number" ? p.h : DEFAULT_H;
  return { x, y, w, h };
}

// Sessions for the header switcher, oldest first by scheduled time; sessions
// with no confirmed_time (proposed, undated) sort after all dated ones —
// mirrors AddToShelf's ordering intent for its target-session picker.
function orderedForSwitcher(sessions) {
  const dated = [];
  const undated = [];
  for (const s of sessions || []) {
    (s.confirmed_time ? dated : undated).push(s);
  }
  dated.sort((a, b) => new Date(a.confirmed_time) - new Date(b.confirmed_time));
  return [...dated, ...undated];
}

function switcherLabel(session) {
  const base =
    session.title ||
    (session.confirmed_time ? new Date(session.confirmed_time).toLocaleDateString() : "Untitled session");
  return session.status ? `${base} (${session.status})` : base;
}

// "Copy from…" (#254 PR 2) — a placeholder-select of the *other* campaign
// sessions, ordered/labeled the same as the header's session switcher.
// Controlled and always reset to the placeholder: picking an option fires
// `onPick` once, and the next render snaps the select back to "".
function CopyFromSelect({ sessions, disabled, onPick, id, className = "" }) {
  if (sessions.length === 0) return null;
  return (
    <select
      id={id}
      aria-label="Copy from…"
      value=""
      disabled={disabled}
      onChange={(e) => {
        const sourceId = e.target.value;
        if (sourceId) onPick(sourceId);
      }}
      className={`rounded border border-gray-300 dark:border-gray-700 bg-transparent px-2 py-1 text-xs text-gray-500 dark:text-gray-400 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50 ${className}`}
    >
      <option value="">Copy from…</option>
      {sessions.map((s) => (
        <option key={s.id} value={s.id}>
          {switcherLabel(s)}
        </option>
      ))}
    </select>
  );
}

// ── Scene packs (#244) ───────────────────────────────────────────────────────
//
// A "scene" is just a free-text tag on a card (`card.scene`) — there is no scene
// table. Creating one is tagging a card; a scene stops existing when its last
// card leaves it. The bar swaps which scene the board shows.
//
// Filtering hides cards, it never moves them: a hidden card's stored x/y is
// untouched, so swapping back restores the exact layout the GM left. That is the
// spatial-memory guardrail from #235 ("never auto-move the GM's cards").

const ALL_SCENES = null; // the "All" chip — every card, whatever its tag
// Sentinels for select/chip values that aren't real scene names. NUL can't
// appear in a name the GM types, so neither can collide with one.
const UNFILED = "\u0000unfiled";
const NEW_SCENE = "\u0000new";

function sceneNames(cards) {
  return [...new Set(cards.map((c) => c.scene).filter(Boolean))].sort((a, b) =>
    a.localeCompare(b),
  );
}

function matchesScene(card, activeScene) {
  if (activeScene === ALL_SCENES) return true;
  if (activeScene === UNFILED) return !card.scene;
  return card.scene === activeScene;
}

function SceneBar({ cards, scenes, active, onPick }) {
  // Nothing to swap between until the GM has tagged something.
  if (scenes.length === 0) return null;

  const unfiled = cards.filter((c) => !c.scene).length;
  const chips = [
    { key: ALL_SCENES, label: "All", count: cards.length },
    ...scenes.map((s) => ({
      key: s,
      label: s,
      count: cards.filter((c) => c.scene === s).length,
    })),
  ];
  if (unfiled > 0) chips.push({ key: UNFILED, label: "Unfiled", count: unfiled });

  return (
    <div
      role="tablist"
      aria-label="Scenes"
      className="flex flex-wrap items-center gap-1.5 border-b border-gray-200 dark:border-gray-800 px-6 py-2"
    >
      {chips.map(({ key, label, count }) => {
        const isActive = key === active;
        return (
          <button
            key={key ?? "all"}
            type="button"
            role="tab"
            aria-selected={isActive}
            onClick={() => onPick(key)}
            className={`rounded-full px-2.5 py-1 text-xs transition ${
              isActive
                ? "bg-indigo-500 text-white"
                : "border border-gray-300 dark:border-gray-700 text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white"
            }`}
          >
            {label}
            <span
              className={`ml-1.5 ${
                isActive ? "text-indigo-100" : "text-gray-500 dark:text-gray-400"
              }`}
            >
              {count}
            </span>
          </button>
        );
      })}
    </div>
  );
}

// Per-card scene control. A native select over the known scenes (matching
// CopyFromSelect's idiom, and keyboard-reachable on a card) plus "New scene…",
// which swaps in a text input. Clearing sends "" — the API's sentinel for "no
// scene", since null there means "leave unchanged".
/** The shelf's tonight-notes field, saved on a debounce rather than on blur.
 *
 * This is the app's primary at-the-table writing surface: a GM types into it
 * between scenes, during play. It saved only on `onBlur`, and `Ctrl+W` with
 * focus still in the field never fires `onBlur` — so closing the tab mid-note
 * discarded everything typed since the last accidental blur, silently (#410).
 *
 * Debounced rather than per-keystroke because every save is a PATCH; and still
 * saved on blur, so leaving the field commits immediately instead of waiting
 * out the timer. `beforeunload` covers the remaining gap — the second or two
 * between the last keystroke and the debounce firing.
 */
const NOTES_SAVE_DEBOUNCE_MS = 1500;

function TonightNotes({ card, onSaveNotes, ...textareaProps }) {
  const stored = card.tonight_notes || "";
  const [value, setValue] = useState(stored);
  const timer = useRef(null);

  // Follow the card when it changes underneath us (a reload, a sweep), but
  // never clobber what is being typed right now.
  useEffect(() => {
    if (timer.current === null) setValue(stored);
  }, [stored]);

  useUnsavedChangesWarning(value !== stored);

  const flush = useCallback(
    (next) => {
      if (timer.current !== null) {
        clearTimeout(timer.current);
        timer.current = null;
      }
      if (next !== stored) onSaveNotes(card, next);
    },
    [card, onSaveNotes, stored],
  );

  useEffect(() => () => {
    if (timer.current !== null) clearTimeout(timer.current);
  }, []);

  return (
    <textarea
      {...textareaProps}
      value={value}
      onChange={(e) => {
        const next = e.target.value;
        setValue(next);
        if (timer.current !== null) clearTimeout(timer.current);
        timer.current = setTimeout(() => {
          timer.current = null;
          if (next !== stored) onSaveNotes(card, next);
        }, NOTES_SAVE_DEBOUNCE_MS);
      }}
      onBlur={(e) => flush(e.target.value)}
    />
  );
}

function SceneSelect({ card, scenes, onAssign }) {
  const [creating, setCreating] = useState(false);
  const [draft, setDraft] = useState("");

  const commit = () => {
    const name = draft.trim();
    setCreating(false);
    setDraft("");
    if (name && name !== card.scene) onAssign(card, name);
  };

  if (creating) {
    return (
      <input
        autoFocus
        value={draft}
        aria-label={`New scene for ${cardTitle(card)}`}
        placeholder="Scene name…"
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          } else if (e.key === "Escape") {
            e.preventDefault();
            setCreating(false);
            setDraft("");
          }
        }}
        className="w-full rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-[11px] text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
      />
    );
  }

  return (
    <select
      value={card.scene || ""}
      aria-label={`Scene for ${cardTitle(card)}`}
      onChange={(e) => {
        const next = e.target.value;
        if (next === NEW_SCENE) {
          setCreating(true);
        } else if (next !== (card.scene || "")) {
          onAssign(card, next);
        }
      }}
      className="w-full rounded border border-gray-200 dark:border-gray-700 bg-transparent px-1.5 py-1 text-[11px] text-gray-500 dark:text-gray-400 focus:outline-none focus:ring-1 focus:ring-indigo-500"
    >
      <option value="">No scene</option>
      {scenes.map((s) => (
        <option key={s} value={s}>
          {s}
        </option>
      ))}
      <option value={NEW_SCENE}>+ New scene…</option>
    </select>
  );
}

// ── What is currently up (#245, taking it back down #389) ────────────────────
//
// Revealing had no inverse in the UI: once a card was shown, it stayed on the
// players' table view for the rest of the session, and the backend's revoke
// endpoint had no caller. This strip is the list of live reveals — which is
// also the only place an orphan can be reached, since a reveal outlives the
// card it came from — with a way to take each one back down.
//
// The player table picks the change up on its own poll, exactly as it does a
// reveal; nothing here talks to it.
function RevealedStrip({ reveals, busyId, error, onUnreveal, onRetry }) {
  if (error) {
    return (
      <InlineError
        boxed
        className="mb-4"
        message={`Couldn't read what is currently shown to the table. ${error}`}
        onRetry={onRetry}
      />
    );
  }
  if (reveals.length === 0) return null;

  return (
    <section
      aria-label="Shown to the table"
      className="mb-4 rounded-lg border border-emerald-200 dark:border-emerald-900/60 bg-emerald-50 dark:bg-emerald-950/20 px-3 py-2"
    >
      <h2 className="text-[11px] font-semibold uppercase tracking-wide text-emerald-600 dark:text-emerald-500">
        Shown to the table ({reveals.length})
      </h2>
      <ul className="mt-1 space-y-1">
        {reveals.map((reveal) => (
          <li key={reveal.id} className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate text-xs text-gray-700 dark:text-gray-300">
              {reveal.title}
              <span className="ml-2 text-gray-500 dark:text-gray-400">
                {reveal.targets?.join(", ")}
              </span>
            </span>
            <button
              type="button"
              onClick={() => onUnreveal(reveal)}
              disabled={busyId === reveal.id}
              aria-label={`Un-reveal ${reveal.title}`}
              className="shrink-0 text-xs text-gray-500 transition hover:text-gray-900 disabled:opacity-50 dark:hover:text-white"
            >
              {busyId === reveal.id ? "Taking down…" : "Un-reveal"}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

// ── Reveal to table (#245) ───────────────────────────────────────────────────
//
// A card is GM-only until revealed. This composes what the table will see and
// picks the surfaces to send it to. The player-safe text is deliberately NOT
// derived here: leaving the box blank asks the server for its conservative
// default (read-aloud fields / the wiki summary, never GM notes), so the
// redaction rule lives in exactly one place. Whatever gets shown is saved back
// onto the card, so the next reveal opens pre-filled with what the table saw.
function RevealModal({ card, sessionId, onRevealed, onError, onClose }) {
  const [playerText, setPlayerText] = useState(card.player_text || "");
  const [targets, setTargets] = useState([REVEAL_PLAYERS]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(null);

  const toggleTarget = (name) =>
    setTargets((prev) =>
      prev.includes(name) ? prev.filter((t) => t !== name) : [...prev, name],
    );

  const submit = async () => {
    setBusy(true);
    setFailed(null);
    try {
      const reveal = await revealShelfCard(sessionId, card.id, {
        // Blank means "use the server's safe default" rather than "show nothing".
        playerText: playerText.trim() ? playerText : null,
        targets,
      });
      onRevealed(card, reveal);
      onClose();
    } catch (e) {
      // 422 is the expected, actionable case (nothing safe to show, or a target
      // that can't be dispatched to) — keep it in the modal next to the fix.
      if (e.status === 422) setFailed(e.message);
      else onError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
      onClick={onClose}
    >
      <div
        className="flex w-full max-w-md flex-col overflow-hidden rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="shrink-0 border-b border-gray-200 dark:border-gray-800 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
            Reveal to the table
          </h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            Only this text is shown. The rest of{" "}
            <span className="font-medium">{cardTitle(card)}</span> stays GM-only.
          </p>
        </header>

        <div className="space-y-3 px-4 py-3">
          <textarea
            value={playerText}
            onChange={(e) => setPlayerText(e.target.value)}
            rows={5}
            aria-label="What the players see"
            placeholder="Leave blank to use the card's read-aloud text…"
            className="w-full resize-none rounded bg-gray-100 dark:bg-gray-900 px-2 py-1.5 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />

          <fieldset className="space-y-1.5">
            <legend className="text-[11px] font-medium uppercase tracking-wide text-gray-500 dark:text-gray-400">
              Show on
            </legend>
            {REVEAL_TARGET_OPTIONS.map(({ value, label, hint }) => (
              <label key={value} className="flex items-start gap-2 text-xs">
                <input
                  type="checkbox"
                  checked={targets.includes(value)}
                  onChange={() => toggleTarget(value)}
                  className="mt-0.5 accent-indigo-500"
                />
                <span>
                  <span className="text-gray-700 dark:text-gray-300">{label}</span>
                  <span className="ml-1.5 text-gray-500 dark:text-gray-400">{hint}</span>
                </span>
              </label>
            ))}
          </fieldset>

          {failed && <p className="text-[11px] text-red-400">{failed}</p>}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-gray-200 dark:border-gray-800 px-4 py-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 transition hover:text-gray-900 dark:hover:text-white"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={submit}
            disabled={busy || targets.length === 0}
            className="rounded bg-indigo-500 px-3 py-1 text-xs font-medium text-white transition hover:bg-indigo-400 disabled:opacity-50"
          >
            {busy ? "Revealing…" : "Reveal"}
          </button>
        </div>
      </div>
    </div>
  );
}

function ShelfCard({
  card, index, sessionId, scenes, isSpotlit, onSpotlight, onStartGesture, onRemove, onSaveNotes,
  onTogglePin, onAssignScene, onReveal,
}) {
  const [expanded, setExpanded] = useState(false);

  const pos = positionFor(card, index);
  const badge = KIND_BADGES[card.snapshot?.kind] ?? KIND_BADGES.note;
  const title = cardTitle(card);
  const preview = cardText(card);
  const glance =
    card.snapshot?.kind === "generation" ? npcGlance(card.snapshot.output) : null;
  const canExpand = Boolean(glance) || preview.length > GIST_EXPAND_THRESHOLD;

  return (
    <div
      className={`absolute flex flex-col overflow-hidden rounded-lg border bg-white dark:bg-gray-800/90 shadow-md ${
        isSpotlit
          ? "border-indigo-500 ring-2 ring-indigo-500/60"
          : "border-gray-300 dark:border-gray-700"
      }`}
      style={{ left: pos.x, top: pos.y, width: pos.w, height: pos.h }}
    >
      {/* Header — drag to move */}
      <div
        onPointerDown={(e) => onStartGesture(e, card, index, "move")}
        className="flex shrink-0 items-center justify-between gap-1.5 cursor-grab active:cursor-grabbing rounded-t-lg bg-gray-100 dark:bg-gray-900/60 px-3 py-1.5 select-none"
      >
        <span className="truncate text-sm font-semibold">{title}</span>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => onTogglePin(card)}
            aria-label={card.pinned ? `Unpin ${title}` : `Pin ${title}`}
            title={card.pinned ? "Unpin" : "Pin — carry forward to later sessions"}
            className={`transition ${
              card.pinned
                ? "text-indigo-400 hover:text-indigo-300"
                : "text-gray-400 hover:text-indigo-400"
            }`}
          >
            {card.pinned ? (
              <svg viewBox="0 0 16 16" className="h-3.5 w-3.5" fill="currentColor">
                <path d="M8 1.5c-1.93 0-3.5 1.57-3.5 3.5 0 2.43 3.5 6.5 3.5 6.5s3.5-4.07 3.5-6.5c0-1.93-1.57-3.5-3.5-3.5z" />
              </svg>
            ) : (
              <svg
                viewBox="0 0 16 16"
                className="h-3.5 w-3.5"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
              >
                <path d="M8 1.5c-1.93 0-3.5 1.57-3.5 3.5 0 2.43 3.5 6.5 3.5 6.5s3.5-4.07 3.5-6.5c0-1.93-1.57-3.5-3.5-3.5z" />
                <circle cx="8" cy="5" r="1.1" fill="currentColor" stroke="none" />
              </svg>
            )}
          </button>
          <button
            type="button"
            onClick={() => onReveal(card)}
            aria-label={`Reveal ${title} to the table`}
            title={
              card.revealed
                ? "Shown to the table — reveal again to update it"
                : "Reveal to the table"
            }
            className={`transition ${
              card.revealed
                ? "text-emerald-400 hover:text-emerald-300"
                : "text-gray-400 hover:text-emerald-400"
            }`}
          >
            <svg
              viewBox="0 0 16 16"
              className="h-3.5 w-3.5"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path d="M1 8s2.5-4 7-4 7 4 7 4-2.5 4-7 4-7-4-7-4z" />
              <circle cx="8" cy="8" r="1.75" />
            </svg>
          </button>
          <button
            type="button"
            onClick={() => onSpotlight(card.id)}
            aria-label={`Put ${title} on stage`}
            title="Spotlight (or press its number)"
            className="text-gray-400 hover:text-indigo-400 transition"
          >
            <svg
              viewBox="0 0 16 16"
              className="h-3.5 w-3.5"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.5"
            >
              <path d="M6 2H2v4M10 2h4v4M6 14H2v-4M10 14h4v-4" />
            </svg>
          </button>
          <button
            type="button"
            onClick={() => onRemove(card.id)}
            aria-label={`Remove ${title}`}
            className="text-gray-400 hover:text-red-400 transition"
          >
            ×
          </button>
        </div>
      </div>

      {/* Body — glance face by default, full detail when expanded; scrolls */}
      <div className="flex-1 overflow-y-auto px-3 pt-3 space-y-2">
        <span
          className={`text-[10px] font-medium uppercase tracking-wide ${badge.color}`}
        >
          {badge.label}
        </span>
        {card.pin_origin_session_id && card.pin_origin_session_id !== sessionId && (
          <span
            title="Carried forward from an earlier session"
            className="ml-1.5 text-[10px] font-normal normal-case tracking-normal text-gray-500 dark:text-gray-400"
          >
            · carried
          </span>
        )}

        {expanded ? (
          preview && (
            <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap break-words">
              {preview}
            </p>
          )
        ) : glance ? (
          <div className="space-y-1">
            {glance.lead && (
              <p className="text-sm font-medium text-gray-900 dark:text-white">
                {glance.lead}
              </p>
            )}
            {glance.facts.length > 0 && (
              <ul className="text-xs text-gray-600 dark:text-gray-400 space-y-0.5">
                {glance.facts.map((f, idx) => (
                  <li key={idx}>{f}</li>
                ))}
              </ul>
            )}
            {glance.cue && (
              <p className="text-xs italic text-gray-500 dark:text-gray-400">
                🗣 {glance.cue}
              </p>
            )}
          </div>
        ) : (
          preview && (
            <p className="text-xs text-gray-700 dark:text-gray-300 whitespace-pre-wrap break-words line-clamp-3">
              {preview}
            </p>
          )
        )}
      </div>

      {/* Show more / less */}
      {canExpand && (
        <div className="shrink-0 px-3 pt-1">
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="text-[11px] font-medium text-indigo-400 hover:text-indigo-300 transition"
          >
            {expanded ? "Show less" : "Show more"}
          </button>
        </div>
      )}

      {/* Scene tag + notes — pinned below the scroll area */}
      <div className="shrink-0 space-y-1.5 px-3 pb-3 pt-2">
        <SceneSelect card={card} scenes={scenes} onAssign={onAssignScene} />
        <TonightNotes
          card={card}
          onSaveNotes={onSaveNotes}
          placeholder="Tonight's notes…"
          rows={2}
          aria-label="Tonight's notes"
          className="w-full resize-none rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
        />
      </div>

      {/* Corner grip — drag to resize */}
      <div
        onPointerDown={(e) => onStartGesture(e, card, index, "resize")}
        className="absolute bottom-0 right-0 h-4 w-4 cursor-nwse-resize text-gray-400 dark:text-gray-600"
        style={{ touchAction: "none" }}
        title="Drag to resize"
        aria-hidden="true"
      >
        <svg
          viewBox="0 0 10 10"
          className="h-full w-full"
          fill="none"
          stroke="currentColor"
          strokeWidth="1"
        >
          <path d="M9 1 L1 9 M9 5 L5 9" />
        </svg>
      </div>
    </div>
  );
}

function SpotlightStage({ card, position, total, onClose, onPrev, onNext, onSaveNotes }) {
  const badge = KIND_BADGES[card.snapshot?.kind] ?? KIND_BADGES.note;
  const title = cardTitle(card);
  const text = cardText(card);

  return (
    <aside className="fixed right-4 top-20 bottom-4 z-40 flex w-[380px] max-w-[calc(100vw-2rem)] flex-col rounded-xl border-2 border-indigo-500/70 bg-white dark:bg-gray-900 shadow-2xl">
      <header className="flex shrink-0 items-center justify-between gap-2 border-b border-gray-200 dark:border-gray-800 px-4 py-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-[10px] font-semibold uppercase tracking-wide text-indigo-500">
            On stage
          </span>
          {/* `position` is 0 when the staged card sits outside the active scene
              — it stays on stage, but there is no position to count off. */}
          {total > 1 && position > 0 && (
            <span className="text-[10px] text-gray-500 dark:text-gray-400">
              {position} / {total}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1 text-gray-400">
          {total > 1 && (
            <>
              <button
                type="button"
                onClick={onPrev}
                aria-label="Previous card"
                className="px-1 hover:text-gray-900 dark:hover:text-white transition"
              >
                ‹
              </button>
              <button
                type="button"
                onClick={onNext}
                aria-label="Next card"
                className="px-1 hover:text-gray-900 dark:hover:text-white transition"
              >
                ›
              </button>
            </>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Clear stage"
            className="px-1 hover:text-red-400 transition"
          >
            ×
          </button>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-3 space-y-3">
        <span
          className={`text-[10px] font-medium uppercase tracking-wide ${badge.color}`}
        >
          {badge.label}
        </span>
        <h2 className="text-lg font-bold text-gray-900 dark:text-white">{title}</h2>
        {text && (
          <p className="text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap break-words">
            {text}
          </p>
        )}
      </div>

      <div className="shrink-0 border-t border-gray-200 dark:border-gray-800 px-4 py-2">
        <TonightNotes
          card={card}
          onSaveNotes={onSaveNotes}
          placeholder="Tonight's notes…"
          rows={2}
          aria-label="Tonight's notes"
          className="w-full resize-none rounded bg-gray-100 dark:bg-gray-900 px-2 py-1 text-xs text-gray-700 dark:text-gray-300 placeholder-gray-400 dark:placeholder-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500"
        />
      </div>
    </aside>
  );
}

// End-of-session sweep (a.k.a. "Strike the set", #247) — a triage pass over
// every card on tonight's shelf: promote it to the campaign wiki (kicks off an
// AI clean-up draft the GM reviews later), carry it forward (pin), or discard
// it. Follows the ShelfPalette overlay pattern (fixed inset, backdrop closes,
// inner panel stops propagation). The row list is snapshotted at open time so
// a discarded/promoted card's row keeps showing its outcome instead of
// vanishing as the live `cards` state changes underneath it.
function SweepPanel({ cards, sessionId, campaignId, setCards, setError, onClose }) {
  const [rows] = useState(() => cards);
  const [status, setStatus] = useState({});

  const patchStatus = (cardId, patch) =>
    setStatus((prev) => ({ ...prev, [cardId]: { ...prev[cardId], ...patch } }));

  const promote = async (card) => {
    patchStatus(card.id, { busy: true, error: null });
    try {
      const { entry_id } = await promoteShelfCard(sessionId, card.id);
      patchStatus(card.id, { busy: false, done: "promoted", entryId: entry_id });
    } catch (e) {
      if (e.status === 422) {
        patchStatus(card.id, { busy: false, error: e.message });
      } else {
        patchStatus(card.id, { busy: false });
        setError(e.message);
      }
    }
  };

  const carryForward = async (card) => {
    patchStatus(card.id, { busy: true, error: null });
    try {
      const updated = await pinShelfCard(sessionId, card.id);
      setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
      patchStatus(card.id, { busy: false, done: "carried" });
    } catch (e) {
      patchStatus(card.id, { busy: false });
      setError(e.message);
    }
  };

  const discard = async (card) => {
    patchStatus(card.id, { busy: true, error: null });
    try {
      await deleteShelfCard(sessionId, card.id);
      setCards((prev) => prev.filter((c) => c.id !== card.id));
      patchStatus(card.id, { busy: false, done: "discarded" });
    } catch (e) {
      patchStatus(card.id, { busy: false });
      setError(e.message);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 px-4"
      onClick={onClose}
    >
      <div
        className="flex max-h-[80vh] w-full max-w-lg flex-col overflow-hidden rounded-xl border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-900 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="shrink-0 border-b border-gray-200 dark:border-gray-800 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-900 dark:text-white">
            End-of-session sweep
          </h2>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            Triage tonight&rsquo;s cards: promote to canon, carry forward, or discard.
          </p>
        </header>

        <ul className="flex-1 overflow-y-auto divide-y divide-gray-200 dark:divide-gray-800">
          {rows.length === 0 && (
            <li className="px-4 py-3 text-xs text-gray-500 dark:text-gray-600">
              Nothing on the shelf.
            </li>
          )}
          {rows.map((card) => {
            const badge = KIND_BADGES[card.snapshot?.kind] ?? KIND_BADGES.note;
            const title = cardTitle(card);
            const st = status[card.id] || {};
            const busy = Boolean(st.busy);
            return (
              <li key={card.id} className="px-4 py-3">
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-gray-900 dark:text-white">
                      {title}
                    </p>
                    <span
                      className={`text-[10px] font-medium uppercase tracking-wide ${badge.color}`}
                    >
                      {badge.label}
                    </span>
                  </div>

                  {st.done === "promoted" ? (
                    <Link
                      to={`/campaigns/${campaignId}/wiki/${st.entryId}/draft`}
                      className="shrink-0 text-xs font-medium text-emerald-500 hover:text-emerald-400 transition"
                    >
                      ✓ Draft created — Review →
                    </Link>
                  ) : st.done === "carried" ? (
                    <span className="shrink-0 text-xs font-medium text-indigo-400">
                      Carried ✓
                    </span>
                  ) : st.done === "discarded" ? (
                    <span className="shrink-0 text-xs font-medium text-gray-500 dark:text-gray-400">
                      Discarded ✓
                    </span>
                  ) : (
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => promote(card)}
                        className="rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-600 dark:text-gray-300 hover:text-indigo-500 disabled:opacity-50 transition"
                      >
                        Promote to wiki
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => carryForward(card)}
                        className="rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-600 dark:text-gray-300 hover:text-indigo-500 disabled:opacity-50 transition"
                      >
                        Carry forward
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => discard(card)}
                        className="rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-600 dark:text-gray-300 hover:text-red-400 disabled:opacity-50 transition"
                      >
                        Discard
                      </button>
                    </div>
                  )}
                </div>
                {st.error && (
                  <p className="mt-1 text-[11px] text-red-400">{st.error}</p>
                )}
              </li>
            );
          })}
        </ul>

        <div className="flex shrink-0 justify-end border-t border-gray-200 dark:border-gray-800 px-4 py-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-gray-300 dark:border-gray-700 px-3 py-1 text-xs text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white transition"
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}

export default function SessionShelf() {
  const { id: sessionId } = useParams();
  const navigate = useNavigate();
  const [cards, setCards] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [campaignId, setCampaignId] = useState(null);
  const [campaignSessions, setCampaignSessions] = useState([]);
  const [spotlightId, setSpotlightId] = useState(null);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [sweepOpen, setSweepOpen] = useState(false);
  const [copying, setCopying] = useState(false);
  const [activeScene, setActiveScene] = useState(ALL_SCENES);
  const [revealCard, setRevealCard] = useState(null);
  // Live (un-revoked) reveals for this session, newest first — the strip above
  // the board, and the only handle on a reveal id the un-reveal call needs.
  const [reveals, setReveals] = useState([]);
  const [revealsError, setRevealsError] = useState(null);
  const [unrevealingId, setUnrevealingId] = useState(null);
  // A drag or resize whose position never reached the server (#377). The card
  // is already where the GM dropped it, so the board looks saved; without this
  // the layout is only silently lost on the next load. Holds the most recent
  // failure — { cardId, message } — because the retry re-reads the card's
  // current position rather than replaying the one that failed.
  const [positionError, setPositionError] = useState(null);

  // The URL carries a session id, not a campaign id — tell the nav bar which
  // campaign this belongs to once the session has resolved it (#378), and
  // which session, so the crumb can name it by its number (#760).
  const [named, setNamed] = useState(null);
  useDeclareCampaign(campaignId, named);

  const cardsRef = useRef(cards);
  useEffect(() => {
    cardsRef.current = cards;
  }, [cards]);

  const scenes = useMemo(() => sceneNames(cards), [cards]);

  // The cards the active scene shows, each carrying its index in the *full*
  // list. That index feeds positionFor's cascade fallback, so a never-placed
  // card keeps the same default spot no matter which scene is on screen.
  const visible = useMemo(
    () =>
      cards
        .map((card, index) => ({ card, index }))
        .filter(({ card }) => matchesScene(card, activeScene)),
    [cards, activeScene],
  );

  // Hotkeys and stage cycling run over what's on screen, not the whole shelf.
  const visibleRef = useRef([]);
  useEffect(() => {
    visibleRef.current = visible.map((v) => v.card);
  }, [visible]);

  // { mode: "move" | "resize", cardId, startX, startY, orig: {x,y,w,h} }
  const dragRef = useRef(null);

  useEffect(() => {
    let aborted = false;
    fetchShelf(sessionId)
      .then((data) => {
        if (!aborted) setCards(Array.isArray(data) ? data : []);
      })
      .catch((e) => {
        if (!aborted) setError(e.message);
      })
      .finally(() => {
        if (!aborted) setLoading(false);
      });
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  const loadReveals = useCallback(
    () =>
      fetchSessionReveals(sessionId)
        .then((data) => {
          setReveals(Array.isArray(data) ? data : []);
          setRevealsError(null);
        })
        .catch((e) => setRevealsError(e.message)),
    [sessionId],
  );

  useEffect(() => {
    let aborted = false;
    fetchSessionReveals(sessionId)
      .then((data) => {
        if (aborted) return;
        setReveals(Array.isArray(data) ? data : []);
        setRevealsError(null);
      })
      .catch((e) => {
        if (!aborted) setRevealsError(e.message);
      });
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  const unreveal = useCallback(
    async (reveal) => {
      setUnrevealingId(reveal.id);
      setRevealsError(null);
      try {
        await revokeSessionReveal(sessionId, reveal.id);
        // A card can have been revealed more than once; it is only back to
        // GM-only when none of its reveals are still up.
        setReveals((prev) => {
          const left = prev.filter((r) => r.id !== reveal.id);
          if (reveal.shelf_card_id) {
            const stillUp = left.some(
              (r) => r.shelf_card_id === reveal.shelf_card_id,
            );
            if (!stillUp) {
              setCards((cs) =>
                cs.map((c) =>
                  c.id === reveal.shelf_card_id ? { ...c, revealed: false } : c,
                ),
              );
            }
          }
          return left;
        });
      } catch (e) {
        setError(e.message);
      } finally {
        setUnrevealingId(null);
      }
    },
    [sessionId],
  );

  // Campaign id backs the palette's wiki search; best-effort (GM-only page).
  useEffect(() => {
    let aborted = false;
    fetchSession(sessionId)
      .then((s) => {
        if (aborted) return;
        setCampaignId(s.campaign_id);
        setNamed(s);
      })
      .catch(() => {});
    return () => {
      aborted = true;
    };
  }, [sessionId]);

  // Sibling sessions back the header's session switcher; best-effort.
  useEffect(() => {
    if (!campaignId) return undefined;
    let aborted = false;
    fetchSessions(campaignId)
      .then((data) => {
        if (!aborted) setCampaignSessions(Array.isArray(data) ? data : []);
      })
      .catch(() => {});
    return () => {
      aborted = true;
    };
  }, [campaignId]);

  // Reconcile the board with the server so cards added/removed in another tab
  // (Prep/wiki "Add to shelf") appear without a manual reload. Known cards
  // keep their local state — an in-progress drag or unsaved notes is never
  // clobbered — while new cards are added and removed ones drop off.
  const refresh = useCallback(() => {
    fetchShelf(sessionId)
      .then((data) => {
        if (!Array.isArray(data)) return;
        setCards((prev) => {
          const byId = new Map(prev.map((c) => [c.id, c]));
          return data.map((sc) => byId.get(sc.id) ?? sc);
        });
      })
      .catch(() => {});
  }, [sessionId]);

  // Refresh when the tab regains focus/visibility, plus a slow poll backstop.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") refresh();
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", onVisible);
    const id = setInterval(refresh, 20000);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", onVisible);
      clearInterval(id);
    };
  }, [refresh]);

  const onPointerMove = useCallback((e) => {
    const d = dragRef.current;
    if (!d) return;
    const dx = e.clientX - d.startX;
    const dy = e.clientY - d.startY;
    setCards((prev) =>
      prev.map((c) => {
        if (c.id !== d.cardId) return c;
        if (d.mode === "resize") {
          const w = Math.max(MIN_W, d.orig.w + dx);
          const h = Math.max(MIN_H, d.orig.h + dy);
          return { ...c, position: { ...d.orig, w, h } };
        }
        const x = Math.max(0, d.orig.x + dx);
        const y = Math.max(0, d.orig.y + dy);
        return { ...c, position: { ...d.orig, x, y } };
      }),
    );
  }, []);

  // Persist one card's geometry. Reads the position off the live board rather
  // than taking it as an argument, so a retry saves where the card is *now* —
  // the GM has very likely nudged it again since the failure (#377).
  const savePosition = useCallback(
    async (cardId) => {
      const card = cardsRef.current.find((c) => c.id === cardId);
      if (!card) {
        setPositionError(null);
        return;
      }
      try {
        await updateShelfCard(sessionId, cardId, { position: card.position });
        setPositionError((prev) => (prev?.cardId === cardId ? null : prev));
      } catch (e) {
        setPositionError({ cardId, message: e.message });
      }
    },
    [sessionId],
  );

  // The two window listeners come off together, through the gesture's abort
  // signal. `onPointerUp` used to detach itself by name, which reads fine but
  // is a reference to a binding that is not initialised yet — so the value it
  // removed was whichever one the closure captured, not necessarily the one
  // that is attached now (#182).
  const gestureRef = useRef(null);

  const onPointerUp = useCallback(() => {
    const d = dragRef.current;
    dragRef.current = null;
    gestureRef.current?.abort();
    gestureRef.current = null;
    if (!d) return;
    // The card is already where it was dropped, so a lost save is invisible
    // until the next load wipes the layout — hence the note, not a silent
    // catch. The local geometry still stands either way.
    savePosition(d.cardId);
  }, [savePosition]);

  // Shared pointer gesture for both moving (header) and resizing (corner grip).
  const startGesture = useCallback(
    (e, card, index, mode) => {
      e.preventDefault();
      e.stopPropagation();
      dragRef.current = {
        mode,
        cardId: card.id,
        startX: e.clientX,
        startY: e.clientY,
        orig: positionFor(card, index),
      };
      gestureRef.current?.abort();
      const gesture = new AbortController();
      gestureRef.current = gesture;
      window.addEventListener("pointermove", onPointerMove, { signal: gesture.signal });
      window.addEventListener("pointerup", onPointerUp, { signal: gesture.signal });
    },
    [onPointerMove, onPointerUp],
  );

  const removeCard = useCallback(
    async (cardId) => {
      setSpotlightId((cur) => (cur === cardId ? null : cur));
      try {
        await deleteShelfCard(sessionId, cardId);
        setCards((prev) => prev.filter((c) => c.id !== cardId));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  const saveNotes = useCallback(
    async (card, notes) => {
      if (notes === (card.tonight_notes || "")) return;
      try {
        const updated = await updateShelfCard(sessionId, card.id, {
          tonight_notes: notes,
        });
        setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  // Copy another session's shelf onto this one (#254 PR 2); the endpoint
  // returns the full merged shelf, so the board is simply replaced with it.
  const copyFrom = useCallback(
    async (sourceId) => {
      setCopying(true);
      try {
        const merged = await copyShelfFrom(sessionId, sourceId);
        setCards(Array.isArray(merged) ? merged : []);
      } catch (e) {
        setError(e.message);
      } finally {
        setCopying(false);
      }
    },
    [sessionId],
  );

  // Tag a card into a scene, or out of one (`scene` is "" to clear). Creating a
  // scene is just the first card tagged with that name (#244).
  const assignScene = useCallback(
    async (card, scene) => {
      try {
        const updated = await updateShelfCard(sessionId, card.id, { scene });
        setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  // The reveal saves the shown text back onto the card, so reflect both that and
  // the revealed flag locally instead of refetching the whole board mid-scene.
  const onRevealed = useCallback((card, reveal) => {
    setCards((prev) =>
      prev.map((c) =>
        c.id === card.id
          ? { ...c, player_text: reveal.player_text, revealed: true }
          : c,
      ),
    );
    setReveals((prev) => [reveal, ...prev.filter((r) => r.id !== reveal.id)]);
  }, []);

  const togglePin = useCallback(
    async (card) => {
      try {
        const updated = card.pinned
          ? await unpinShelfCard(sessionId, card.id)
          : await pinShelfCard(sessionId, card.id);
        setCards((prev) => prev.map((c) => (c.id === card.id ? updated : c)));
      } catch (e) {
        setError(e.message);
      }
    },
    [sessionId],
  );

  const cycleSpotlight = useCallback(
    (dir) => {
      const list = visibleRef.current;
      if (!list.length) return;
      const cur = list.findIndex((c) => c.id === spotlightId);
      const next = ((cur < 0 ? 0 : cur) + dir + list.length) % list.length;
      setSpotlightId(list[next].id);
    },
    [spotlightId],
  );

  // Live-play hotkeys: Ctrl-K palette, 1-9 to spotlight, arrows/[ ] to swap,
  // Esc to clear. Ignored while typing in a field (except Ctrl-K).
  useEffect(() => {
    const onKey = (e) => {
      const k = e.key;
      if ((e.ctrlKey || e.metaKey) && (k === "k" || k === "K")) {
        e.preventDefault();
        setPaletteOpen((v) => !v);
        return;
      }
      if (paletteOpen) return;
      const el = e.target;
      const typing =
        el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable);
      if (typing) return;
      if (k === "Escape") {
        if (spotlightId) {
          e.preventDefault();
          setSpotlightId(null);
        }
        return;
      }
      if (/^[1-9]$/.test(k)) {
        // Numbered against the scene on screen, so 1-9 always means "the Nth
        // card I can see" rather than an offset into the whole shelf.
        const c = visibleRef.current[Number(k) - 1];
        if (c) {
          e.preventDefault();
          setSpotlightId(c.id);
        }
        return;
      }
      if (spotlightId && (k === "ArrowRight" || k === "]")) {
        e.preventDefault();
        cycleSpotlight(1);
      } else if (spotlightId && (k === "ArrowLeft" || k === "[")) {
        e.preventDefault();
        cycleSpotlight(-1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [paletteOpen, spotlightId, cycleSpotlight]);

  // Resolved against every card, not just the visible ones: swapping the board
  // to another scene leaves whatever is on stage on stage. Its position counter
  // comes from the visible list and reads 0 when it isn't among them.
  const spotlightCard = spotlightId
    ? (cards.find((c) => c.id === spotlightId) ?? null)
    : null;
  const spotlightIndex = visible.findIndex(({ card }) => card.id === spotlightId);

  const otherSessions = orderedForSwitcher(campaignSessions).filter(
    (s) => s.id !== sessionId,
  );

  const positionErrorCard = positionError
    ? (cards.find((c) => c.id === positionError.cardId) ?? null)
    : null;
  const positionErrorTitle = positionErrorCard ? cardTitle(positionErrorCard) : null;

  return (
    <div className="bg-white dark:bg-gray-950 text-gray-900 dark:text-white">
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <Link
            to={`/sessions/${sessionId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition text-sm truncate"
          >
            ← Session
          </Link>
          <span className="text-gray-400 dark:text-gray-700 shrink-0">/</span>
          <h1 className="text-sm font-semibold text-gray-900 dark:text-white shrink-0">
            {THE_SHELF}
          </h1>
        </div>
        <div className="flex items-center gap-3">
          {campaignSessions.length > 0 && (
            <select
              aria-label="Switch session"
              value={sessionId}
              onChange={(e) => {
                const nextId = e.target.value;
                if (nextId && nextId !== sessionId) navigate(`/sessions/${nextId}/shelf`);
              }}
              className="hidden sm:block max-w-[12rem] rounded border border-gray-300 dark:border-gray-700 bg-transparent px-2 py-1 text-xs text-gray-500 dark:text-gray-400 focus:outline-none focus:ring-1 focus:ring-indigo-500"
            >
              {orderedForSwitcher(campaignSessions).map((s) => (
                <option key={s.id} value={s.id}>
                  {switcherLabel(s)}
                </option>
              ))}
            </select>
          )}
          <CopyFromSelect
            sessions={otherSessions}
            disabled={copying}
            onPick={copyFrom}
            id="shelf-copy-from-header"
            className="hidden sm:block max-w-[10rem]"
          />
          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            className="hidden sm:flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            Find
            <kbd className="rounded bg-gray-100 dark:bg-gray-800 px-1 text-[10px]">
              Ctrl K
            </kbd>
          </button>
          <Link
            to={`/sessions/${sessionId}/table`}
            title="What the players see — only what you've revealed"
            className="hidden sm:flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            Table view
          </Link>
          {/* The shelf is what a GM has open during play, and until now it was
              the one session surface with no way to reach the recording
              controls at all (#386). */}
          <Link
            to={`/sessions/${sessionId}#recording`}
            title="Start or stop the recording, and see who the bot can hear"
            className="hidden sm:flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            Recording
          </Link>
          <button
            type="button"
            onClick={() => setSweepOpen(true)}
            title="Triage tonight's cards: promote, carry forward, or discard"
            className="hidden sm:flex items-center gap-1.5 rounded border border-gray-300 dark:border-gray-700 px-2 py-1 text-xs text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            End-of-session sweep
          </button>
        </div>
      </header>

      <ColdOpenPanel sessionId={sessionId} />

      <SceneBar
        cards={cards}
        scenes={scenes}
        active={activeScene}
        onPick={setActiveScene}
      />

      <main className="px-4 py-4">
        {loading && <p className="text-sm text-gray-500">Loading…</p>}
        {error && (
          <p className="mb-4 rounded-lg bg-red-900/40 border border-red-800 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}
        {positionError && (
          <InlineError
            boxed
            className="mb-4"
            message={`Couldn't save where you put ${
              positionErrorTitle ? `“${positionErrorTitle}”` : "that card"
            } — the shelf will look like this until you reload it. ${positionError.message}`}
            onRetry={() => savePosition(positionError.cardId)}
          />
        )}
        {!loading && (
          <RevealedStrip
            reveals={reveals}
            busyId={unrevealingId}
            error={revealsError}
            onUnreveal={unreveal}
            onRetry={loadReveals}
          />
        )}
        {!loading && !error && cards.length === 0 && (
          <div className="max-w-md space-y-3">
            <p className="text-sm text-gray-500 dark:text-gray-600">
              Nothing on the shelf yet. Generate content in Prep, or open a
              wiki entry, and use <span className="font-medium">Add to shelf</span> to pin
              it here for this session.
            </p>
            {otherSessions.length > 0 && (
              <div className="flex items-center gap-2">
                <label
                  htmlFor="shelf-copy-from-empty"
                  className="text-xs text-gray-500 dark:text-gray-600"
                >
                  Or copy an existing shelf:
                </label>
                <CopyFromSelect
                  sessions={otherSessions}
                  disabled={copying}
                  onPick={copyFrom}
                  id="shelf-copy-from-empty"
                />
              </div>
            )}
          </div>
        )}

        {cards.length > 0 && visible.length === 0 && (
          <p className="text-sm text-gray-500 dark:text-gray-600">
            Nothing in this scene yet. Tag a card with it from the card&rsquo;s scene
            picker, or pick <span className="font-medium">All</span> above.
          </p>
        )}

        {visible.length > 0 && (
          <div
            className="relative min-h-[calc(100vh-9rem)] rounded-lg border border-dashed border-gray-200 dark:border-gray-800"
            style={{ touchAction: "none" }}
          >
            {visible.map(({ card, index }) => (
              <ShelfCard
                key={card.id}
                card={card}
                index={index}
                sessionId={sessionId}
                scenes={scenes}
                isSpotlit={card.id === spotlightId}
                onSpotlight={setSpotlightId}
                onStartGesture={startGesture}
                onRemove={removeCard}
                onSaveNotes={saveNotes}
                onTogglePin={togglePin}
                onAssignScene={assignScene}
                onReveal={setRevealCard}
              />
            ))}
          </div>
        )}
      </main>

      {spotlightCard && (
        <SpotlightStage
          key={spotlightCard.id}
          card={spotlightCard}
          position={spotlightIndex + 1}
          total={visible.length}
          onClose={() => setSpotlightId(null)}
          onPrev={() => cycleSpotlight(-1)}
          onNext={() => cycleSpotlight(1)}
          onSaveNotes={saveNotes}
        />
      )}

      {paletteOpen && (
        <ShelfPalette
          cards={cards}
          campaignId={campaignId}
          onPickCard={(id) => {
            // The palette searches the whole shelf, so a hit can live in a scene
            // that isn't on screen. Swap the board to its scene, otherwise the
            // staged card has no board card behind it.
            const picked = cards.find((c) => c.id === id);
            if (picked && activeScene !== ALL_SCENES) {
              const target = picked.scene || UNFILED;
              if (target !== activeScene) setActiveScene(target);
            }
            setSpotlightId(id);
          }}
          onClose={() => setPaletteOpen(false)}
        />
      )}

      {revealCard && (
        <RevealModal
          key={revealCard.id}
          card={revealCard}
          sessionId={sessionId}
          onRevealed={onRevealed}
          onError={setError}
          onClose={() => setRevealCard(null)}
        />
      )}

      {sweepOpen && (
        <SweepPanel
          cards={cards}
          sessionId={sessionId}
          campaignId={campaignId}
          setCards={setCards}
          setError={setError}
          onClose={() => setSweepOpen(false)}
        />
      )}
    </div>
  );
}
