/**
 * ArticleMore — the article's ⋯ More menu (WIKI-6, lane 8 PR P2, #734,
 * 6b:935-1018). The GM's; a player's article carries no More at all (only
 * the tabs, and Edit on their own character) — the caller decides whether to
 * render this at all.
 *
 * Add to a session's shelf, three LLM drafts (rephrase / a backstory / a
 * stat block — the last two only for an NPC or a creature), Convert the
 * stats (D5, npc/creature), Merge a page into this one (IS-060), and Delete
 * with an undo. Foundry (IS-279 to IS-288) is not drawn here: W6's ruling
 * defers it, same as Table mode (D113).
 *
 * Deleting used to be a `confirm()` the survey calls out as the last
 * `alert()`-shaped flow in the product (WK-049); it is now direct, because
 * the trash makes it undoable — the drawing's own D12 tier: "waits in
 * Deleted articles, so this is an undo, not a 'cannot be undone' confirm."
 */

import { useEffect, useId, useState } from "react";
import { Link } from "react-router";
import { Banner, Button, Field, InlineError, Menu, MenuGroup, MenuItem, Modal, Textarea, useAsync } from "../../ui/index.js";
import { focusIfLost } from "../../utils/focusSoon.js";
import AddToShelf from "../../components/AddToShelf.jsx";
import {
  deleteLoreEntry,
  fetchLoreEntries,
  startLoreDraft,
  startLoreMerge,
} from "../../api/campaigns.js";

const DRAFT_META = {
  rephrase: {
    heading: "Rephrase this article with the LLM",
    description:
      "Rewrites the page in plainer words, keeping every fact, link and GM block. You read the draft before anything changes.",
    placeholder: "For example: keep it under 200 words.",
  },
  expand_backstory: {
    heading: "Write a backstory with the LLM",
    description:
      "Drafts where they came from, from what the wiki and sessions already say. You read it first.",
    placeholder: "For example: she grew up in Fogshore, and doesn’t talk about it.",
  },
  generate_statblock: {
    heading: "Write a stat block with the LLM",
    description: "Drafts stats to fit what the page says. You read them before they are saved.",
    placeholder: "For example: level 3, better at talking than fighting.",
  },
  convert_stats: {
    heading: "Convert the stats",
    description: "Maps the prose already on this page into a stat block for review. It never rewrites the body.",
    placeholder: "",
  },
};

function DraftModal({ mode, onClose, onStarted, campaignId, entryId }) {
  const meta = DRAFT_META[mode];
  const [directives, setDirectives] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      await startLoreDraft(campaignId, entryId, { mode, directives: directives.trim() || null });
      onStarted();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open title={meta.heading} onClose={onClose} confirmLabel={busy ? "Starting…" : "Start the draft"} onConfirm={start} busy={busy}>
      <p>{meta.description}</p>
      {mode !== "convert_stats" && (
        <Textarea
          label="Directions"
          hint="Optional"
          rows={3}
          placeholder={meta.placeholder}
          value={directives}
          onChange={(e) => setDirectives(e.target.value)}
        />
      )}
      {error && (
        <Banner kind="warn" title="The draft didn’t start">
          Your directions are still here; try again.
        </Banner>
      )}
    </Modal>
  );
}

function ShelfModal({ open, onClose, entry, sessions, campaignId }) {
  return (
    <Modal open={open} title={`Add ${entry.title} to a shelf`} onClose={onClose} actions={<Button onClick={onClose}>Close</Button>}>
      <AddToShelf sessions={sessions} campaignId={campaignId} card={{ card_kind: "lore", lore_entry_id: entry.id }} />
    </Modal>
  );
}

function MergeModal({ open, onClose, entry, campaignId, onMerged }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async () => {
    const trimmed = name.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      const matches = await fetchLoreEntries(campaignId, { search: trimmed });
      const others = (matches ?? []).filter((m) => m.id !== entry.id);
      const other = others.find((m) => m.title.toLowerCase() === trimmed.toLowerCase());
      if (!other) {
        // Never the nearest one: the GM names the page, in full (#1725).
        const near = others.slice(0, 3).map((m) => `“${m.title}”`);
        setError(`No other page is called “${trimmed}”.${near.length ? ` The nearest: ${near.join(", ")}. Type its whole name.` : ""}`);
        return;
      }
      await startLoreMerge(campaignId, entry.id, other.id);
      onMerged();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      title={`Merge a page into ${entry.title}`}
      onClose={onClose}
      confirmLabel={busy ? "Merging…" : "Merge them"}
      onConfirm={submit}
      busy={busy}
    >
      <Field label="Which page" value={name} onChange={(e) => setName(e.target.value)} error={error} autoFocus />
      <p>Its name becomes another name for this one, and its links follow. You review it as a draft before anything changes.</p>
    </Modal>
  );
}

export function ArticleMore({ campaignId, entry, sessions, currentDraft, onDeleted, navigate }) {
  const [open, setOpen] = useState(false);
  const [draftMode, setDraftMode] = useState(null);
  const [shelfOpen, setShelfOpen] = useState(false);
  const [mergeOpen, setMergeOpen] = useState(false);
  const [deleteError, setDeleteError] = useState(null);
  const isFleshOutEligible = entry.entry_type === "npc" || entry.entry_type === "creature";

  const handleDelete = async () => {
    setDeleteError(null);
    try {
      await deleteLoreEntry(campaignId, entry.id);
      onDeleted();
    } catch (e) {
      setDeleteError(e?.status && e.status < 500 ? e.message : "Wayside Table couldn’t delete the page. Try again.");
    }
  };

  const startDraft = (mode) => {
    setDraftMode(mode);
  };

  return (
    <>
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => setOpen(false)}
        label="More"
        align="right"
        trigger={({ ref, props }) => (
          <button type="button" ref={ref} className="btn btn--sm" {...props}>
            More
          </button>
        )}
      >
        <MenuGroup>
          <MenuItem icon="shelf" onSelect={() => setShelfOpen(true)}>
            Add to a session’s shelf
          </MenuItem>
        </MenuGroup>
        <MenuGroup>
          {currentDraft ? (
            <MenuItem icon="recap" onSelect={() => navigate(`/campaigns/${campaignId}/wiki/${entry.id}/draft`)}>
              Open draft review
            </MenuItem>
          ) : (
            <>
              <MenuItem icon="edit" onSelect={() => startDraft("rephrase")}>
                Rephrase with the LLM
              </MenuItem>
              {isFleshOutEligible && (
                <MenuItem icon="edit" onSelect={() => startDraft("expand_backstory")}>
                  Write a backstory
                </MenuItem>
              )}
              {isFleshOutEligible && (
                <MenuItem icon="edit" onSelect={() => startDraft("generate_statblock")}>
                  Write a stat block
                </MenuItem>
              )}
              {isFleshOutEligible && (
                <MenuItem icon="edit" onSelect={() => startDraft("convert_stats")}>
                  Convert the stats
                </MenuItem>
              )}
            </>
          )}
        </MenuGroup>
        <MenuGroup last>
          <MenuItem icon="note" onSelect={() => setMergeOpen(true)}>
            Merge a page into this one…
          </MenuItem>
          <MenuItem icon="close" onSelect={handleDelete}>
            Delete
          </MenuItem>
        </MenuGroup>
      </Menu>
      {deleteError && <InlineError>{deleteError}</InlineError>}

      {draftMode && (
        <DraftModal
          mode={draftMode}
          campaignId={campaignId}
          entryId={entry.id}
          onClose={() => setDraftMode(null)}
          onStarted={() => {
            setDraftMode(null);
            navigate(`/campaigns/${campaignId}/wiki/${entry.id}/draft`);
          }}
        />
      )}
      <ShelfModal open={shelfOpen} onClose={() => setShelfOpen(false)} entry={entry} sessions={sessions} campaignId={campaignId} />
      <MergeModal
        open={mergeOpen}
        onClose={() => setMergeOpen(false)}
        entry={entry}
        campaignId={campaignId}
        onMerged={() => {
          setMergeOpen(false);
          navigate(`/campaigns/${campaignId}/wiki/${entry.id}/draft`);
        }}
      />
    </>
  );
}

/** The quiet Banner + Undo a delete leaves behind (D12's tier one: no
 * confirm dialog, because the trash already makes it reversible). */
export function DeletedBanner({ campaignId, entry, onUndo }) {
  // The menu that deleted the page has closed: the way back is next.
  const undoId = useId();
  useEffect(() => focusIfLost(undoId), [undoId]);
  const undo = useAsync(onUndo);
  return (
    <Banner kind="info" title={`${entry.title} is in Deleted articles`}>
      It is gone for good unless you put it back.
      <div className="row-wrap" style={{ marginTop: "var(--sp-3)" }}>
        <Button id={undoId} busy={undo.busy} onClick={() => undo.run()}>Undo</Button>
        <Link className="btn btn--ghost" to={`/campaigns/${campaignId}/wiki/deleted`}>
          Deleted articles
        </Link>
      </div>
      {undo.failed && <InlineError>Wayside Table couldn’t put it back. It is still in Deleted articles.</InlineError>}
    </Banner>
  );
}
