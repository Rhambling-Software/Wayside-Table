/**
 * WikiArticle — Wikipedia-style article view for a single lore entry.
 *
 * Layout:
 *   Left sidebar  — collapsible category browser (shared with CampaignWiki)
 *   Main area     — title, body with [[link]] syntax rendered as clickable links
 *   Right infobox — image, quick facts, relationships, session appearances
 *
 * URL: /campaigns/:id/wiki/:entryId
 */

import { useEffect, useState, useCallback, useRef } from "react";
import ReactMarkdown from "react-markdown";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { ArticleTabs } from "./discussions/ArticleTalk.jsx";
import { useTalkCount } from "./discussions/useTalk.js";
import { useRouted } from "./session/useRouted.js";
import { useAuth } from "../hooks/useAuth.jsx";
import BlockedState from "../components/BlockedState.jsx";
import AddToShelf from "../components/AddToShelf.jsx";
import WikiSearch from "../components/WikiSearch.jsx";
import { HOME, WIKI, WIKI_HOME } from "../vocabulary.js";
import {
  ENTRY_TYPES as LORE_TYPES,
  ENTRY_TYPE_LABELS as TYPE_LABELS,
  ENTRY_TYPE_COLOURS as TYPE_COLOURS,
} from "../entryTypes.js";
import {
  fetchCampaign,
  fetchMembers,
  fetchMilestones,
  fetchLoreEntry,
  fetchLoreEntriesPage,
  fetchLoreOwners,
  fetchLoreVersions,
  createRelationship,
  updateRelationship,
  deleteRelationship,
  replaceLoreOwners,
  updateLoreEntry,
  deleteLoreEntry,
  uploadLoreImage,
  importLoreImageFromUrl,
  deleteLoreImage,
  fetchLoreDraft,
  startLoreDraft,
} from "../api/campaigns.js";
import { fetchSessions } from "../api/sessions.js";
import { fetchGameSystemSchema } from "../api/gameSystems.js";
import StatBlockEditor, {
  statFieldLabel,
  formatStatValue,
} from "../components/StatBlockEditor.jsx";
import {
  buildLinkSuggestions,
  applySuggestionToBody,
  applySuggestionsToBody,
} from "../utils/wikiLinkSuggestions.js";

// ── Constants (mirrored from CampaignWiki) ─────────────────────────────────────

const BLANK_REL_FORM = { to_entry_id: "", relation_label: "", inverse_label: "" };
// One empty list, so "nobody owns this" is the same value every render.
const NO_OWNERS = [];

// ── Formatting toolbar ─────────────────────────────────────────────────────────

function ToolbarButton({ title, onClick, children }) {
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      className="px-2 py-1 rounded text-xs font-medium text-gray-300 hover:bg-gray-700 hover:text-white transition select-none"
    >
      {children}
    </button>
  );
}

function FormatToolbar({ textareaRef, value, onChange }) {
  function wrap(before, after = before, placeholder = "") {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const selected = value.slice(start, end) || placeholder;
    const next = value.slice(0, start) + before + selected + after + value.slice(end);
    onChange(next);
    // Restore cursor inside the inserted content
    requestAnimationFrame(() => {
      el.focus();
      const newStart = start + before.length;
      const newEnd = newStart + selected.length;
      el.setSelectionRange(newStart, newEnd);
    });
  }

  function insertAtLineStart(prefix) {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const lineStart = value.lastIndexOf("\n", start - 1) + 1;
    const next = value.slice(0, lineStart) + prefix + value.slice(lineStart);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(start + prefix.length, start + prefix.length);
    });
  }

  function insertBlock(text) {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const needsNewline = start > 0 && value[start - 1] !== "\n";
    const insertion = (needsNewline ? "\n" : "") + text + "\n";
    const next = value.slice(0, start) + insertion + value.slice(start);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      const pos = start + insertion.length;
      el.setSelectionRange(pos, pos);
    });
  }

  function insertLink() {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const selected = value.slice(start, end);
    const text = selected || "link text";
    const insertion = `[${text}](https://)`;
    const next = value.slice(0, start) + insertion + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      // Select the URL placeholder so the user can type over it
      const urlStart = start + text.length + 3;
      el.setSelectionRange(urlStart, urlStart + "https://".length);
    });
  }

  function insertImage() {
    const el = textareaRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const selected = value.slice(start, el.selectionEnd) || "alt text";
    const insertion = `![${selected}](https://)`;
    const next = value.slice(0, start) + insertion + value.slice(el.selectionEnd);
    onChange(next);
    requestAnimationFrame(() => {
      el.focus();
      const urlStart = start + selected.length + 4;
      el.setSelectionRange(urlStart, urlStart + "https://".length);
    });
  }

  function insertTable() {
    insertBlock("| Column 1 | Column 2 | Column 3 |\n| --- | --- | --- |\n| Cell | Cell | Cell |");
  }

  return (
    <div className="flex flex-wrap items-center gap-0.5 px-2 py-1.5 rounded-t-lg border border-b-0 border-gray-300 dark:border-gray-700 bg-gray-900/60">
      {/* Text style */}
      <ToolbarButton title="Bold" onClick={() => wrap("**", "**", "bold text")}><strong>B</strong></ToolbarButton>
      <ToolbarButton title="Italic" onClick={() => wrap("_", "_", "italic text")}><em>I</em></ToolbarButton>
      <ToolbarButton title="Underline" onClick={() => wrap("<u>", "</u>", "underlined text")}><u>U</u></ToolbarButton>
      <span className="w-px h-4 bg-gray-700 mx-1" />
      {/* Headings */}
      <ToolbarButton title="Heading 1" onClick={() => insertAtLineStart("# ")}>H1</ToolbarButton>
      <ToolbarButton title="Heading 2" onClick={() => insertAtLineStart("## ")}>H2</ToolbarButton>
      <ToolbarButton title="Heading 3" onClick={() => insertAtLineStart("### ")}>H3</ToolbarButton>
      <span className="w-px h-4 bg-gray-700 mx-1" />
      {/* Lists */}
      <ToolbarButton title="Bullet list" onClick={() => insertAtLineStart("- ")}>• List</ToolbarButton>
      <ToolbarButton title="Numbered list" onClick={() => insertAtLineStart("1. ")}>1. List</ToolbarButton>
      <span className="w-px h-4 bg-gray-700 mx-1" />
      {/* Links, images, table */}
      <ToolbarButton title="External link" onClick={insertLink}>Link</ToolbarButton>
      <ToolbarButton title="Inline image" onClick={insertImage}>Image</ToolbarButton>
      <ToolbarButton title="Insert table" onClick={insertTable}>Table</ToolbarButton>
    </div>
  );
}

// ── Markdown + [[link]] body renderer ─────────────────────────────────────────

// Converts [[Title]] and [[Title|Display]] tokens to placeholder links that
// react-markdown's custom `a` renderer then resolves to React Router Links.
const WIKI_LINK_RE = /\[\[([^\]]+)\]\]/g;
const WIKI_LINK_PREFIX = "__qb_wiki_link__/";

function normaliseWikiRef(value) {
  return (value ?? "").trim().toLowerCase().replace(/\s+/g, " ");
}

function preprocessWikiLinks(body) {
  return body.replace(WIKI_LINK_RE, (_, inner) => {
    const [ref, display] = inner.includes("|") ? inner.split("|", 2) : [inner, inner];
    return `[${display.trim()}](${WIKI_LINK_PREFIX}${encodeURIComponent(ref.trim())})`;
  });
}

export function buildWikiEntryLookup(entries) {
  const lookup = {};
  for (const entry of entries ?? []) {
    if (!entry) continue;
    const keys = [
      entry.id,
      entry.title,
      normaliseWikiRef(entry.title),
      ...(entry.aliases ?? []).map((alias) => alias.alias),
      ...(entry.aliases ?? []).map((alias) => normaliseWikiRef(alias.alias)),
    ];
    for (const key of keys) {
      if (key) lookup[key] = entry;
    }
  }
  return lookup;
}

export function BodyWithLinks({ body, entryByTitle, campaignId }) {
  if (!body) return null;

  const processed = preprocessWikiLinks(body);
  const entryLookup = entryByTitle ?? {};

  const components = {
    // Intercept synthetic relative wiki links; external links stay plain anchors.
    a({ href, children }) {
      if (href?.startsWith(WIKI_LINK_PREFIX)) {
        const ref = decodeURIComponent(href.slice(WIKI_LINK_PREFIX.length));
        const target = entryLookup[ref] ?? entryLookup[normaliseWikiRef(ref)];
        if (target) {
          const colour = TYPE_COLOURS[target.entry_type]?.split(" ").slice(0, 2).join(" ") ?? "text-indigo-700 dark:text-indigo-400";
          return (
            <Link to={`/campaigns/${campaignId}/wiki/${target.id}`} className={`${colour} hover:underline font-medium`}>
              {children}
            </Link>
          );
        }
        return <span className="text-gray-500 dark:text-gray-600" title="No matching wiki entry">{children}</span>;
      }
      return <a href={href} target="_blank" rel="noopener noreferrer" className="text-indigo-400 hover:underline">{children}</a>;
    },
    // Prose styling for Markdown elements
    p: ({ children }) => <p className="text-sm text-gray-700 dark:text-gray-300 leading-relaxed mb-3 last:mb-0">{children}</p>,
    h1: ({ children }) => <h1 className="text-2xl font-bold text-gray-100 mt-6 mb-2 border-b border-gray-700 pb-1">{children}</h1>,
    h2: ({ children }) => <h2 className="text-xl font-semibold text-gray-100 mt-5 mb-2 border-b border-gray-700 pb-1">{children}</h2>,
    h3: ({ children }) => <h3 className="text-lg font-semibold text-gray-200 mt-4 mb-1.5">{children}</h3>,
    h4: ({ children }) => <h4 className="text-base font-semibold text-gray-200 mt-3 mb-1">{children}</h4>,
    ul: ({ children }) => <ul className="list-disc list-inside text-sm text-gray-300 space-y-0.5 mb-3 pl-2">{children}</ul>,
    ol: ({ children }) => <ol className="list-decimal list-inside text-sm text-gray-300 space-y-0.5 mb-3 pl-2">{children}</ol>,
    li: ({ children }) => <li className="leading-relaxed">{children}</li>,
    strong: ({ children }) => <strong className="font-semibold text-gray-100">{children}</strong>,
    em: ({ children }) => <em className="italic text-gray-200">{children}</em>,
    u: ({ children }) => <u className="underline">{children}</u>,
    blockquote: ({ children }) => <blockquote className="border-l-4 border-gray-600 pl-4 italic text-gray-400 my-3">{children}</blockquote>,
    hr: () => <hr className="border-gray-700 my-4" />,
    img: ({ src, alt }) => (
      <figure className="my-4">
        <img src={src} alt={alt ?? ""} className="rounded-lg max-w-full h-auto border border-gray-700" />
        {alt && <figcaption className="text-xs text-gray-500 mt-1 text-center">{alt}</figcaption>}
      </figure>
    ),
    table: ({ children }) => (
      <div className="overflow-x-auto my-4">
        <table className="min-w-full text-sm border border-gray-700 rounded-lg overflow-hidden">{children}</table>
      </div>
    ),
    thead: ({ children }) => <thead className="bg-gray-800 text-gray-300">{children}</thead>,
    tbody: ({ children }) => <tbody className="divide-y divide-gray-700">{children}</tbody>,
    tr: ({ children }) => <tr>{children}</tr>,
    th: ({ children }) => <th className="px-3 py-2 text-left font-medium text-gray-300 border-b border-gray-700">{children}</th>,
    td: ({ children }) => <td className="px-3 py-2 text-gray-300">{children}</td>,
  };

  return (
    <div className="wiki-body">
      <ReactMarkdown components={components}>{processed}</ReactMarkdown>
    </div>
  );
}

// ── Infobox ────────────────────────────────────────────────────────────────────

function InfoRow({ label, children }) {
  return (
    <tr className="border-b border-gray-200 dark:border-gray-700 last:border-0">
      <th className="py-1.5 pr-3 text-xs font-medium text-gray-500 dark:text-gray-400 text-left align-top whitespace-nowrap w-28">
        {label}
      </th>
      <td className="py-1.5 text-sm text-gray-800 dark:text-gray-200 align-top">{children}</td>
    </tr>
  );
}

function renderStructuredFactValue(field, relatedEntriesById, campaignId, sessionById) {
  const linkedEntry = field.related_entry_id ? relatedEntriesById[field.related_entry_id] : null;
  const startSession = field.start_session_id ? sessionById[field.start_session_id] : null;
  const endSession = field.end_session_id ? sessionById[field.end_session_id] : null;
  return (
    <div className="space-y-1">
      <div>
        {linkedEntry ? (
          <Link to={`/campaigns/${campaignId}/wiki/${linkedEntry.id}`} className="text-indigo-400 hover:underline">
            {field.value}
          </Link>
        ) : (
          <span>{field.value}</span>
        )}
      </div>
      {(startSession || endSession) && (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {startSession ? `From ${startSession.title || "Untitled session"}` : "From earlier sessions"}
          {endSession ? ` through ${endSession.title || "Untitled session"}` : ""}
        </p>
      )}
    </div>
  );
}

function VisibilityBadge({ visibility }) {
  if (!visibility || visibility === "public") return null;
  const label = visibility === "gm" ? "GM only" : "Player private";
  const classes = visibility === "gm"
    ? "border-red-800 bg-red-950/40 text-red-300"
    : "border-amber-800 bg-amber-950/40 text-amber-300";
  return (
    <span className={`inline-flex rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide ${classes}`}>
      {label}
    </span>
  );
}

function Infobox({ entry, relationships, sessions, allSessions, allEntries, campaignId, isGm, schema, schemaError, onImageSave, onImageDelete }) {
  const [editingImage, setEditingImage] = useState(false);
  const [imageTab, setImageTab] = useState("upload"); // "upload" | "url"
  const [urlInput, setUrlInput] = useState("");
  const [fileInput, setFileInput] = useState(null);
  const [preview, setPreview] = useState(null);
  const [saving, setSaving] = useState(false);
  const [imageError, setImageError] = useState(null);

  const outgoing = relationships.filter((r) => r.from_entry_id === entry.id);
  const incoming = relationships.filter((r) => r.to_entry_id === entry.id);
  const relatedEntriesById = Object.fromEntries((allEntries ?? []).map((item) => [item.id, item]));
  const sessionById = Object.fromEntries((allSessions ?? []).map((item) => [item.id, item]));

  function openEditor() {
    setImageTab("upload");
    setUrlInput("");
    setFileInput(null);
    setPreview(null);
    setImageError(null);
    setEditingImage(true);
  }

  function handleFileChange(e) {
    const f = e.target.files?.[0];
    if (!f) return;
    setFileInput(f);
    const reader = new FileReader();
    reader.onload = (ev) => setPreview(ev.target.result);
    reader.readAsDataURL(f);
  }

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setImageError(null);
    try {
      if (imageTab === "upload") {
        if (!fileInput) { setImageError("Please select a file."); setSaving(false); return; }
        await onImageSave({ type: "upload", file: fileInput });
      } else {
        if (!urlInput.trim()) { setImageError("Please enter a URL."); setSaving(false); return; }
        await onImageSave({ type: "url", url: urlInput.trim() });
      }
      setEditingImage(false);
    } catch (err) {
      setImageError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!confirm("Remove this image?")) return;
    setSaving(true);
    setImageError(null);
    try {
      await onImageDelete();
      setEditingImage(false);
    } catch (err) {
      setImageError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <aside className="shrink-0 w-full lg:w-64 xl:w-72 rounded-xl border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900 overflow-hidden self-start sticky top-6">
      {/* Image display */}
      {entry.image_url ? (
        <div className="relative group">
          <img
            src={entry.image_url}
            alt={entry.title}
            className="w-full object-cover max-h-64"
            onError={(e) => { e.target.style.display = "none"; }}
          />
          {isGm && !editingImage && (
            <button
              onClick={openEditor}
              className="absolute bottom-2 right-2 opacity-0 group-hover:opacity-100 rounded bg-black/60 px-2 py-1 text-xs text-white transition"
            >
              Change image
            </button>
          )}
        </div>
      ) : isGm && !editingImage ? (
        <div className="border-b border-gray-200 dark:border-gray-700 px-4 py-3">
          <button
            onClick={openEditor}
            className="text-xs text-indigo-400 hover:text-indigo-300 transition"
          >
            + Add image
          </button>
        </div>
      ) : null}

      {/* Image editor */}
      {isGm && editingImage && (
        <div className="border-b border-gray-200 dark:border-gray-700 px-4 py-3 space-y-3">
          {/* Tabs */}
          <div className="flex gap-1 rounded-lg bg-gray-200 dark:bg-gray-800 p-0.5">
            {["upload", "url"].map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => { setImageTab(tab); setImageError(null); }}
                className={`flex-1 rounded-md px-2 py-1 text-xs font-medium transition ${
                  imageTab === tab
                    ? "bg-white dark:bg-gray-700 text-gray-900 dark:text-white shadow-sm"
                    : "text-gray-500 hover:text-gray-700 dark:hover:text-gray-300"
                }`}
              >
                {tab === "upload" ? "Upload file" : "Import URL"}
              </button>
            ))}
          </div>

          <form onSubmit={handleSave} className="space-y-2">
            {imageTab === "upload" ? (
              <div className="space-y-2">
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp,image/gif"
                  onChange={handleFileChange}
                  className="w-full text-xs text-gray-500 file:mr-2 file:rounded file:border-0 file:bg-indigo-600 file:px-2 file:py-1 file:text-xs file:text-white file:cursor-pointer hover:file:bg-indigo-500"
                />
                {preview && (
                  <img src={preview} alt="Preview" className="w-full rounded object-cover max-h-32" />
                )}
              </div>
            ) : (
              <input
                type="url"
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://example.com/art.jpg"
                className="w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-xs"
                autoFocus
              />
            )}

            {imageError && <p className="text-xs text-red-400">{imageError}</p>}

            <div className="flex gap-2 justify-between">
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setEditingImage(false)}
                  className="text-xs text-gray-500 hover:text-gray-300 transition"
                >
                  Cancel
                </button>
                {entry.image_url && (
                  <button
                    type="button"
                    onClick={handleDelete}
                    disabled={saving}
                    className="text-xs text-red-500 hover:text-red-400 disabled:opacity-50 transition"
                  >
                    Remove
                  </button>
                )}
              </div>
              <button
                type="submit"
                disabled={saving}
                className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition"
              >
                {saving ? "Saving…" : "Save"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Title bar */}
      <div className="bg-gray-200 dark:bg-gray-800 px-4 py-2 border-b border-gray-300 dark:border-gray-700">
        <span className="text-xs font-semibold text-gray-600 dark:text-gray-300 uppercase tracking-wide">
          {TYPE_LABELS[entry.entry_type] ?? entry.entry_type}
        </span>
      </div>

      {/* Quick facts table */}
      <div className="px-4 py-3">
        <table className="w-full border-collapse">
          <tbody>
            {entry.pronouns && <InfoRow label="Pronouns">{entry.pronouns}</InfoRow>}
            {entry.aliases?.length > 0 && (
              <InfoRow label="Also known as">
                {entry.aliases.map((alias) => alias.alias).join(", ")}
              </InfoRow>
            )}
            {(entry.sidebar_fields ?? []).map((field) => (
              <InfoRow key={field.id} label={field.label}>
                <div className="space-y-1">
                  <VisibilityBadge visibility={field.visibility} />
                  {renderStructuredFactValue(field, relatedEntriesById, campaignId, sessionById)}
                </div>
              </InfoRow>
            ))}

            {/* Typed stat block projection (#140). The server already omits the
                whole envelope for viewers not permitted to see it, so anything
                present here is safe to render. */}
            {entry.stats?.values && Object.keys(entry.stats.values).length > 0 && (
              <>
                <tr className="border-b border-gray-200 dark:border-gray-700">
                  <td colSpan={2} className="pt-3 pb-1">
                    <span className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wide">
                      Stat block
                    </span>{" "}
                    <VisibilityBadge visibility={entry.stats.visibility} />
                  </td>
                </tr>
                {schemaError && (
                  <tr>
                    <td colSpan={2} className="pb-1">
                      {/* Without this the labels below are raw field keys and
                          nothing says why (#377). */}
                      <span className="text-xs text-red-400">
                        {"Stat labels unavailable: couldn't load the game-system schema."}
                      </span>
                    </td>
                  </tr>
                )}
                {Object.entries(entry.stats.values).map(([key, value]) => (
                  <InfoRow key={`stat-${key}`} label={statFieldLabel(schema, entry.entry_type, key)}>
                    {formatStatValue(value)}
                  </InfoRow>
                ))}
              </>
            )}

            {/* Outgoing relationships */}
            {outgoing.map((r) => {
              const colour = TYPE_COLOURS[r.to_entry_type]?.split(" ").slice(0, 2).join(" ") ?? "text-indigo-700 dark:text-indigo-400";
              return (
                <InfoRow key={r.id} label={r.relation_label}>
                  <Link
                    to={`/campaigns/${campaignId}/wiki/${r.to_entry_id}`}
                    className={`${colour} hover:underline`}
                  >
                    {r.to_entry_title}
                  </Link>
                </InfoRow>
              );
            })}

            {/* Incoming relationships */}
            {incoming.map((r) => {
              const label = r.inverse_label || `← ${r.relation_label}`;
              const colour = TYPE_COLOURS[r.from_entry_type]?.split(" ").slice(0, 2).join(" ") ?? "text-indigo-700 dark:text-indigo-400";
              return (
                <InfoRow key={`in-${r.id}`} label={label}>
                  <Link
                    to={`/campaigns/${campaignId}/wiki/${r.from_entry_id}`}
                    className={`${colour} hover:underline`}
                  >
                    {r.from_entry_title}
                  </Link>
                </InfoRow>
              );
            })}

            {/* Session appearances */}
            {sessions.length > 0 && (
              <InfoRow label="Sessions">
                <ul className="space-y-0.5">
                  {sessions.map((s) => (
                    <li key={s.id}>
                      <Link
                        to={`/sessions/${s.id}`}
                        className="text-indigo-400 hover:underline"
                      >
                        {s.canonical_name ?? s.title ?? "Untitled session"}
                      </Link>
                    </li>
                  ))}
                </ul>
              </InfoRow>
            )}
          </tbody>
        </table>
      </div>
    </aside>
  );
}

// ── Sidebar ────────────────────────────────────────────────────────────────────

function SidebarSection({ type, entries, campaignId, activeEntryId, isOpen, onToggle }) {
  return (
    <div>
      <button
        onClick={onToggle}
        className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
      >
        <span className="font-medium">{TYPE_LABELS[type] ?? type}</span>
        <span className="flex items-center gap-1.5">
          <span className="text-xs text-gray-500">{entries.length}</span>
          <span className="text-xs text-gray-500">{isOpen ? "▲" : "▼"}</span>
        </span>
      </button>
      {isOpen && (
        <ul className="mt-0.5 ml-2 space-y-0.5">
          {entries.map((e) => (
            <li key={e.id}>
              <Link
                to={`/campaigns/${campaignId}/wiki/${e.id}`}
                className={`block rounded px-2 py-1 text-xs transition truncate ${
                  e.id === activeEntryId
                    ? "bg-indigo-600 text-white"
                    : "text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-gray-800"
                }`}
              >
                {e.title}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ── GM notes ──────────────────────────────────────────────────────────────────

function GmNotesBox({ notes, campaignId, entryId, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(notes ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const updated = await updateLoreEntry(campaignId, entryId, { gm_notes: draft.trim() || null });
      onSaved(updated);
      setEditing(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-lg border border-red-900/60 bg-red-950/20 px-4 py-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-red-400">GM notes</p>
        {!editing && (
          <button
            type="button"
            onClick={() => { setDraft(notes ?? ""); setEditing(true); setError(null); }}
            className="text-xs text-red-400 hover:text-red-300 transition"
          >
            {notes ? "Edit" : "Add"}
          </button>
        )}
      </div>
      {editing ? (
        <form onSubmit={handleSave} className="space-y-2">
          <textarea
            rows={4}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Secret motivations, hidden stats, plot hooks…"
            className="w-full rounded border border-red-900/60 bg-red-950/30 px-2 py-1.5 text-sm text-gray-100 placeholder-gray-600 resize-y focus:outline-none focus:ring-1 focus:ring-red-700"
          />
          {error && <p className="text-xs text-red-400">{error}</p>}
          <div className="flex gap-2 justify-end">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="rounded border border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-800 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded bg-red-800 hover:bg-red-700 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition"
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        </form>
      ) : notes ? (
        <p className="text-sm text-gray-300 whitespace-pre-wrap leading-relaxed">{notes}</p>
      ) : (
        <p className="text-xs text-gray-600 italic">No GM notes yet.</p>
      )}
    </div>
  );
}

function PrivateNotesBox({ notes, campaignId, entryId, onSaved }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(notes ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  async function handleSave(e) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const updated = await updateLoreEntry(campaignId, entryId, { player_private_notes: draft.trim() || null });
      onSaved(updated);
      setEditing(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-lg border border-amber-900/60 bg-amber-950/20 px-4 py-3 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-amber-300">Private character notes</p>
        {!editing && (
          <button
            type="button"
            onClick={() => { setDraft(notes ?? ""); setEditing(true); setError(null); }}
            className="text-xs text-amber-400 hover:text-amber-300 transition"
          >
            {notes ? "Edit" : "Add"}
          </button>
        )}
      </div>
      {editing ? (
        <form onSubmit={handleSave} className="space-y-2">
          <textarea
            rows={4}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Secrets, plans, and private character context…"
            className="w-full rounded border border-amber-900/60 bg-amber-950/30 px-2 py-1.5 text-sm text-gray-100 placeholder-gray-600 resize-y focus:outline-none focus:ring-1 focus:ring-amber-700"
          />
          {error && <p className="text-xs text-red-400">{error}</p>}
          <div className="flex gap-2 justify-end">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="rounded border border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-800 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded bg-amber-800 hover:bg-amber-700 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition"
            >
              {saving ? "Saving…" : "Save"}
            </button>
          </div>
        </form>
      ) : notes ? (
        <p className="text-sm text-gray-300 whitespace-pre-wrap leading-relaxed">{notes}</p>
      ) : (
        <p className="text-xs text-gray-600 italic">No private notes yet.</p>
      )}
    </div>
  );
}

function OwnerManager({ members, owners, onChange, saving, error }) {
  const [selectedUserId, setSelectedUserId] = useState("");
  const [selectedRole, setSelectedRole] = useState("secondary");
  const memberOptions = members.filter((m) => m.role !== "gm");
  const assignedIds = new Set(owners.map((o) => o.user_id));

  function handleAdd() {
    if (!selectedUserId || assignedIds.has(selectedUserId)) return;
    const member = memberOptions.find((m) => m.user_id === selectedUserId);
    if (!member) return;
    onChange([
      ...owners,
      { user_id: member.user_id, display_name: member.display_name, owner_role: selectedRole },
    ]);
    setSelectedUserId("");
    setSelectedRole("secondary");
  }

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
      <div>
        <p className="text-sm font-medium">Character Owners</p>
        <p className="text-xs text-gray-500">Primary owners can view private notes. Secondary owners cannot.</p>
      </div>
      {owners.length > 0 ? (
        <div className="space-y-2">
          {owners.map((owner) => (
            <div key={owner.user_id} className="flex items-center gap-2">
              <span className="flex-1 text-sm">{owner.display_name}</span>
              <select
                value={owner.owner_role}
                onChange={(e) => onChange(owners.map((o) => (o.user_id === owner.user_id ? { ...o, owner_role: e.target.value } : o)))}
                disabled={saving}
                className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1 text-xs"
              >
                <option value="primary">Primary</option>
                <option value="secondary">Secondary</option>
              </select>
              <button
                onClick={() => onChange(owners.filter((o) => o.user_id !== owner.user_id))}
                disabled={saving}
                className="text-xs text-red-500 hover:text-red-400 transition"
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-xs text-gray-500">No explicit owners yet.</p>
      )}
      <div className="flex gap-2">
        <select
          value={selectedUserId}
          onChange={(e) => setSelectedUserId(e.target.value)}
          disabled={saving}
          className="flex-1 rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-xs"
        >
          <option value="">Add campaign member…</option>
          {memberOptions.filter((m) => !assignedIds.has(m.user_id)).map((m) => (
            <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
          ))}
        </select>
        <select
          value={selectedRole}
          onChange={(e) => setSelectedRole(e.target.value)}
          disabled={saving}
          className="rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-xs"
        >
          <option value="secondary">Secondary</option>
          <option value="primary">Primary</option>
        </select>
        <button
          onClick={handleAdd}
          disabled={saving || !selectedUserId}
          className="rounded border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition disabled:opacity-50"
        >
          Add
        </button>
      </div>
      {error && <p className="text-xs text-red-400">{error}</p>}
    </div>
  );
}

function RelationshipManager({
  entry,
  relationships,
  entries,
  campaignId,
  canEdit,
  editingRelationshipId,
  form,
  saving,
  error,
  onFormChange,
  onStartAdd,
  onStartEdit,
  onCancel,
  onSubmit,
  onDelete,
}) {
  const outgoing = relationships.filter((r) => r.from_entry_id === entry.id);
  const incoming = relationships.filter((r) => r.to_entry_id === entry.id);
  const isAdding = editingRelationshipId === "new";
  const selectableEntries = entries
    .filter((candidate) => candidate.id !== entry.id)
    .sort((a, b) => a.title.localeCompare(b.title));

  return (
    <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-medium">Relationships</p>
          <p className="text-xs text-gray-500">
            Outgoing relationships belong to this page and can be managed here.
          </p>
        </div>
        {canEdit && !editingRelationshipId && (
          <button
            onClick={onStartAdd}
            className="rounded border border-violet-700 px-2.5 py-1 text-xs text-violet-300 hover:bg-violet-950/30 transition"
          >
            + Add relationship
          </button>
        )}
      </div>

      {outgoing.length > 0 ? (
        <div className="space-y-2">
          {outgoing.map((rel) => {
            const colour = TYPE_COLOURS[rel.to_entry_type]?.split(" ").slice(0, 2).join(" ") ?? "text-indigo-700 dark:text-indigo-400";
            const isEditing = editingRelationshipId === rel.id;
            return (
              <div key={rel.id} className="rounded border border-gray-200 dark:border-gray-800 px-3 py-2">
                {isEditing ? (
                  <form onSubmit={onSubmit} className="space-y-2">
                    <div className="grid gap-2 md:grid-cols-3">
                      <label className="text-xs text-gray-500">
                        Target entry
                        <select
                          required
                          value={form.to_entry_id}
                          onChange={(e) => onFormChange({ ...form, to_entry_id: e.target.value })}
                          className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                        >
                          <option value="">Select entry...</option>
                          {selectableEntries.map((candidate) => (
                            <option key={candidate.id} value={candidate.id}>
                              {candidate.title} ({TYPE_LABELS[candidate.entry_type] ?? candidate.entry_type})
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="text-xs text-gray-500">
                        Label
                        <input
                          required
                          type="text"
                          value={form.relation_label}
                          onChange={(e) => onFormChange({ ...form, relation_label: e.target.value })}
                          className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          placeholder="member of"
                        />
                      </label>
                      <label className="text-xs text-gray-500">
                        Inverse label
                        <input
                          type="text"
                          value={form.inverse_label}
                          onChange={(e) => onFormChange({ ...form, inverse_label: e.target.value })}
                          className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                          placeholder="has member"
                        />
                      </label>
                    </div>
                    {error && <p className="text-xs text-red-400">{error}</p>}
                    <div className="flex gap-2 justify-end">
                      <button
                        type="button"
                        onClick={onCancel}
                        className="rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={saving}
                        className="rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition"
                      >
                        {saving ? "Saving..." : "Save"}
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-sm">
                        <span className="text-gray-500">{rel.relation_label}:</span>{" "}
                        <Link
                          to={`/campaigns/${campaignId}/wiki/${rel.to_entry_id}`}
                          className={`${colour} hover:underline font-medium`}
                        >
                          {rel.to_entry_title}
                        </Link>
                      </p>
                      {rel.inverse_label && (
                        <p className="mt-1 text-xs text-gray-500">Reverse label: {rel.inverse_label}</p>
                      )}
                    </div>
                    {canEdit && (
                      <div className="flex gap-3 shrink-0">
                        <button
                          onClick={() => onStartEdit(rel)}
                          className="text-xs text-violet-400 hover:text-violet-300 transition"
                        >
                          Edit
                        </button>
                        <button
                          onClick={() => onDelete(rel)}
                          className="text-xs text-red-500 hover:text-red-400 transition"
                        >
                          Delete
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ) : (
        <p className="text-xs text-gray-500">No outgoing relationships yet.</p>
      )}

      {isAdding && (
        <form onSubmit={onSubmit} className="rounded border border-violet-800 bg-violet-950/20 p-3 space-y-2">
          <div className="grid gap-2 md:grid-cols-3">
            <label className="text-xs text-gray-500">
              Target entry
              <select
                required
                value={form.to_entry_id}
                onChange={(e) => onFormChange({ ...form, to_entry_id: e.target.value })}
                className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
              >
                <option value="">Select entry...</option>
                {selectableEntries.map((candidate) => (
                  <option key={candidate.id} value={candidate.id}>
                    {candidate.title} ({TYPE_LABELS[candidate.entry_type] ?? candidate.entry_type})
                  </option>
                ))}
              </select>
            </label>
            <label className="text-xs text-gray-500">
              Label
              <input
                required
                type="text"
                value={form.relation_label}
                onChange={(e) => onFormChange({ ...form, relation_label: e.target.value })}
                className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                placeholder="member of"
              />
            </label>
            <label className="text-xs text-gray-500">
              Inverse label
              <input
                type="text"
                value={form.inverse_label}
                onChange={(e) => onFormChange({ ...form, inverse_label: e.target.value })}
                className="mt-1 w-full rounded border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-2 py-1.5 text-sm"
                placeholder="has member"
              />
            </label>
          </div>
          {error && <p className="text-xs text-red-400">{error}</p>}
          <div className="flex gap-2 justify-end">
            <button
              type="button"
              onClick={onCancel}
              className="rounded border border-gray-300 dark:border-gray-700 px-2.5 py-1 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded bg-violet-600 hover:bg-violet-500 disabled:opacity-50 px-2.5 py-1 text-xs font-medium transition"
            >
              {saving ? "Saving..." : "Add relationship"}
            </button>
          </div>
        </form>
      )}

      {incoming.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium text-gray-500 uppercase tracking-wide">Incoming links</p>
          <div className="space-y-2">
            {incoming.map((rel) => {
              const colour = TYPE_COLOURS[rel.from_entry_type]?.split(" ").slice(0, 2).join(" ") ?? "text-indigo-700 dark:text-indigo-400";
              const label = rel.inverse_label || `← ${rel.relation_label}`;
              return (
                <div key={`incoming-${rel.id}`} className="rounded border border-gray-200 dark:border-gray-800 px-3 py-2">
                  <p className="text-sm">
                    <span className="text-gray-500">{label}:</span>{" "}
                    <Link
                      to={`/campaigns/${campaignId}/wiki/${rel.from_entry_id}`}
                      className={`${colour} hover:underline font-medium`}
                    >
                      {rel.from_entry_title}
                    </Link>
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

// ── LLM draft modal (rephrase / expand backstory / generate stat block) ───────

// Each description has to promise the same effect the draft review page then
// performs and its Approve button then names (`DRAFT_KINDS` in
// WikiDraftReview.jsx) — this modal used to promise a backstory "appended" and
// the review page then offered to "replace the article" (#385).
const DRAFT_MODE_META = {
  rephrase: {
    heading: "Rephrase this article with the LLM",
    description:
      "The LLM will produce a rewritten draft of the article body. You'll get to review, " +
      "edit, or send it back with feedback before anything replaces the current article.",
    placeholder: "e.g. Tighten the prose. Expand the section on the temple. Use a more formal tone.",
  },
  expand_backstory: {
    heading: "Flesh out this backstory with the LLM",
    description:
      "The LLM will draft a new backstory section to add to the end of this article's body — " +
      "nothing already written is taken out. You'll get to review, edit, or send it back with " +
      "feedback before anything is added.",
    placeholder: "e.g. Level 3 rogue, orphaned in the city, secretly loyal to the thieves' guild.",
  },
  generate_statblock: {
    heading: "Generate a stat block with the LLM",
    description:
      "The LLM will propose a stat block as sidebar fields; the article's text is not " +
      "rewritten. Generated rows default to GM-only visibility — you'll be able to review " +
      "and toggle visibility for each row before approving.",
    placeholder: "e.g. Level 3 thief, CR 2, favors stealth and poison.",
  },
};

function DraftStartModal({ mode, directives, onChangeDirectives, onSubmit, onCancel, submitting, error }) {
  const meta = DRAFT_MODE_META[mode] ?? DRAFT_MODE_META.rephrase;
  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/60 px-4"
      onClick={onCancel}
    >
      <div
        className="w-full max-w-lg rounded-lg border border-gray-700 bg-gray-900 p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="text-lg font-semibold text-gray-100">{meta.heading}</h3>
        <p className="mt-1 text-sm text-gray-400">{meta.description}</p>
        <label className="mt-4 block text-xs font-medium uppercase tracking-wide text-gray-500">
          Directives (optional)
        </label>
        <textarea
          value={directives}
          onChange={(e) => onChangeDirectives(e.target.value)}
          rows={4}
          placeholder={meta.placeholder}
          className="mt-1 w-full rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-sm"
        />
        {error && (
          <p className="mt-2 rounded border border-red-700 bg-red-950 px-3 py-2 text-xs text-red-200">{error}</p>
        )}
        <div className="mt-4 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="rounded-lg border border-gray-700 px-3 py-1.5 text-sm text-gray-300 hover:bg-gray-800 disabled:opacity-50 transition"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onSubmit}
            disabled={submitting}
            className="rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-3 py-1.5 text-sm font-medium text-white transition"
          >
            {submitting ? "Starting…" : "Start draft"}
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Main page ──────────────────────────────────────────────────────────────────

export default function WikiArticle({ mode = "read" }) {
  const { id: campaignId, entryId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const routed = useRouted();
  const { hash } = useLocation();
  // Talk's count of open threads about this article (IS-156, lane 7).
  const talkCount = useTalkCount(campaignId, { kind: "wiki", id: entryId });

  const [campaign, setCampaign] = useState(null);
  const [article, setArticle] = useState(null); // { entry, relationships, sessions }
  // #396 — the sidebar used the unpaginated list, which the backend caps at
  // 200, so a large campaign's rail silently ended a third of the way through
  // the alphabet. Same paginated read and same "Load more" as the wiki home.
  const [allEntries, setAllEntries] = useState([]);
  const [entriesTotal, setEntriesTotal] = useState(0);
  const [loadingMoreEntries, setLoadingMoreEntries] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState(null);
  const [allSessions, setAllSessions] = useState([]);
  const [milestones, setMilestones] = useState([]);
  const [members, setMembers] = useState([]);
  const [fetchedOwners, setFetchedOwners] = useState(NO_OWNERS);
  const [ownersSaving, setOwnersSaving] = useState(false);
  const [fetchedOwnersError, setFetchedOwnersError] = useState(null);
  const [editingRelationshipId, setEditingRelationshipId] = useState(null);
  const [relationshipForm, setRelationshipForm] = useState(BLANK_REL_FORM);
  const [relationshipSaving, setRelationshipSaving] = useState(false);
  const [relationshipError, setRelationshipError] = useState(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [versions, setVersions] = useState([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  // #395 — a failed history read or restore used to go through the page-level
  // `setError`, which replaces the entire article with one red line. The
  // article is fine; only this panel failed, so only this panel says so.
  const [versionsError, setVersionsError] = useState(null);
  const [fetchedDraft, setFetchedDraft] = useState(null);
  // null | "rephrase" | "expand_backstory" | "generate_statblock"
  const [draftModalMode, setDraftModalMode] = useState(null);
  const [draftDirectives, setDraftDirectives] = useState("");
  const [draftSubmitting, setDraftSubmitting] = useState(false);
  const [draftError, setDraftError] = useState(null);
  const [articleEditForm, setArticleEditForm] = useState({
    entry_type: "npc",
    title: "",
    pronouns: "",
    body: "",
  });
  const [articleSaving, setArticleSaving] = useState(false);
  const [articleEditError, setArticleEditError] = useState(null);
  const bodyTextareaRef = useRef(null);
  const [editSuggestions, setEditSuggestions] = useState([]);
  const [dismissedEditSuggestions, setDismissedEditSuggestions] = useState(new Set());
  // What the last check found, when it found nothing. An empty result rendered
  // as no change at all, which is what a broken button looks like (#377). The
  // note carries the body it was produced for: a body that has changed has not
  // been checked, whatever the last check said, and that is a comparison
  // rather than an effect that clears the note afterwards (#182).
  const [editCheck, setEditCheck] = useState({ body: null, note: null });
  // Which article the page in hand was built from. "Loading" is that
  // comparison rather than a flag the fetch effect raises before it starts,
  // and an aborted read no longer lowers it — which used to flash the page
  // through its loaded state on the way from one article to the next (#182).
  const articleKey = `${campaignId}|${entryId}`;
  const [loadedFor, setLoadedFor] = useState(null);
  const loading = loadedFor !== articleKey;
  const [error, setError] = useState(null);
  // Active stat schema for the campaign's linked game system (#140). null when
  // the campaign is unlinked or the system has no schema (backend 404).
  const [fetchedSchema, setFetchedSchema] = useState(null);
  // A 404 is an answer — this system has no schema — and stays silent. Any
  // other failure is not, and the stat block degrades to raw field keys
  // ("hp_max", "ac") with nothing on screen to explain why (#377).
  const [fetchedSchemaError, setFetchedSchemaError] = useState(false);

  // Sidebar: which type sections are open
  const [openSections, setOpenSections] = useState(() => {
    try {
      const stored = sessionStorage.getItem("wikiSidebarOpen");
      return stored ? new Set(JSON.parse(stored)) : new Set(LORE_TYPES);
    } catch {
      return new Set(LORE_TYPES);
    }
  });

  function toggleSection(type) {
    setOpenSections((prev) => {
      const next = new Set(prev);
      next.has(type) ? next.delete(type) : next.add(type);
      try { sessionStorage.setItem("wikiSidebarOpen", JSON.stringify([...next])); } catch { /* ignore: sessionStorage may be unavailable (e.g. private browsing quota) */ }
      return next;
    });
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    Promise.all([
      fetchCampaign(campaignId, { signal }),
      fetchLoreEntry(campaignId, entryId, { signal }),
      fetchLoreEntriesPage(campaignId, {}, { signal }),
      fetchMembers(campaignId, { signal }),
      fetchSessions(campaignId, { signal }),
      fetchMilestones(campaignId, { signal }),
    ])
      .then(([c, art, entries, m, s, ms]) => {
        setCampaign(c);
        setArticle(art);
        setArticleEditForm({
          entry_type: art.entry.entry_type,
          title: art.entry.title ?? "",
          pronouns: art.entry.pronouns ?? "",
          body: art.entry.body ?? "",
          gm_notes: art.entry.gm_notes ?? "",
          player_private_notes: art.entry.player_private_notes ?? "",
        });
        setAllEntries(entries.items ?? []);
        setEntriesTotal(entries.total ?? 0);
        setMembers(m);
        setAllSessions(s);
        setMilestones(ms);
        setError(null);
        setLoadedFor(articleKey);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setError(e.message);
        setLoadedFor(articleKey);
      });
    return () => controller.abort();
  }, [campaignId, entryId, articleKey]);

  const isGm = members.some((m) => m.user_id === user?.id && m.role === "gm");
  const canEditRelationships = article?.entry?.can_edit_relationships ?? false;
  const isEditMode = mode === "edit" && article?.entry?.can_edit;
  // `/edit` for someone who may not edit used to render the read view with no
  // comment, so the URL simply appeared not to work (#382). It still renders
  // the read view — that is the useful thing to show — but it says why.
  const editDenied = mode === "edit" && !!article?.entry && !article.entry.can_edit;

  // Fetch the linked game system's stat schema (#140). Drives the typed stat
  // editor and the infobox label lookup. A 404 (no schema — e.g. the generic
  // system) or any error leaves the schema null, which degrades gracefully:
  // the editor stays hidden and the projection falls back to raw field keys.
  const systemId = campaign?.game_system_ref?.id ?? null;
  // An unlinked campaign has no schema and nothing went wrong — which is a
  // fact about the campaign, read here, rather than a pair of values the fetch
  // effect has to go back and undo (#182).
  const systemSchema = systemId ? fetchedSchema : null;
  const schemaError = systemId ? fetchedSchemaError : false;
  useEffect(() => {
    if (!systemId) return undefined;
    const controller = new AbortController();
    fetchGameSystemSchema(systemId, { signal: controller.signal })
      .then((schema) => {
        setFetchedSchema(schema);
        setFetchedSchemaError(false);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setFetchedSchema(null);
        // 404 means "this system has no schema", which is a fact about the
        // system rather than a failure, and the fallback to raw keys is then
        // the intended rendering.
        setFetchedSchemaError(e.status !== 404);
      });
    return () => controller.abort();
  }, [systemId]);

  // Depend on the primitives this effect actually needs rather than the
  // `article.entry` object: the owner list only changes when the entry's
  // identity or type changes, so re-running on every new entry object (e.g.
  // after a save replaces it) would refetch for nothing.
  const loadedEntryId = article?.entry?.id;
  const loadedEntryType = article?.entry?.entry_type;

  // Ownership is a GM-only question about a player character; anywhere else
  // there is nothing to list and nothing that can have failed (#182).
  const ownersApply =
    isGm && Boolean(loadedEntryId) && loadedEntryType === "player_character";
  const owners = ownersApply ? fetchedOwners : NO_OWNERS;
  const ownersError = ownersApply ? fetchedOwnersError : null;

  useEffect(() => {
    if (!ownersApply) return undefined;
    const controller = new AbortController();
    fetchLoreOwners(campaignId, entryId, { signal: controller.signal })
      .then(setFetchedOwners)
      .catch((e) => {
        if (e.name !== "AbortError") setFetchedOwnersError(e.message);
      });
    return () => controller.abort();
  }, [ownersApply, campaignId, entryId]);

  // Fetch current draft (if any) so we can show the pending-review banner.
  const draftApplies = isGm && Boolean(article?.entry?.id);
  // Same shape as the owners list: a player, or an article that has not loaded,
  // has no pending draft to be told about (#182).
  const currentDraft = draftApplies ? fetchedDraft : null;

  useEffect(() => {
    if (!draftApplies) return undefined;
    const controller = new AbortController();
    fetchLoreDraft(campaignId, entryId, { signal: controller.signal })
      .then((d) => setFetchedDraft(d))
      .catch((e) => {
        if (e.name === "AbortError") return;
        // 404 from the backend means "no draft" — that's the common case.
        if (/no draft/i.test(e.message) || /not found/i.test(e.message)) {
          setFetchedDraft(null);
        }
      });
    return () => controller.abort();
  }, [draftApplies, campaignId, entryId]);

  async function handleStartDraft() {
    if (!draftModalMode || draftSubmitting) return;
    setDraftSubmitting(true);
    setDraftError(null);
    try {
      await startLoreDraft(campaignId, entryId, {
        mode: draftModalMode,
        directives: draftDirectives.trim() || null,
      });
      setDraftModalMode(null);
      setDraftDirectives("");
      navigate(`/campaigns/${campaignId}/wiki/${entryId}/draft`);
    } catch (e) {
      setDraftError(e.message);
    } finally {
      setDraftSubmitting(false);
    }
  }

  async function loadMoreEntries() {
    setLoadingMoreEntries(true);
    setLoadMoreError(null);
    try {
      const { items, total } = await fetchLoreEntriesPage(campaignId, {
        offset: allEntries.length,
      });
      setAllEntries((prev) => [...prev, ...items]);
      setEntriesTotal(total);
    } catch (e) {
      setLoadMoreError(`Couldn't load more articles: ${e.message}`);
    } finally {
      setLoadingMoreEntries(false);
    }
  }

  const entryLookup = buildWikiEntryLookup(allEntries);

  // Group entries by type for sidebar
  const byType = {};
  for (const e of allEntries) {
    if (!byType[e.entry_type]) byType[e.entry_type] = [];
    byType[e.entry_type].push(e);
  }
  for (const type of LORE_TYPES) {
    if (byType[type]) byType[type].sort((a, b) => a.title.localeCompare(b.title));
  }

  const handleImageSave = useCallback(async ({ type, file, url }) => {
    let result;
    if (type === "upload") {
      result = await uploadLoreImage(campaignId, entryId, file);
    } else {
      result = await importLoreImageFromUrl(campaignId, entryId, url);
    }
    setArticle((prev) => prev ? { ...prev, entry: { ...prev.entry, image_url: result.image_url } } : prev);
  }, [campaignId, entryId]);

  const handleImageDelete = useCallback(async () => {
    await deleteLoreImage(campaignId, entryId);
    setArticle((prev) => prev ? { ...prev, entry: { ...prev.entry, image_url: null } } : prev);
  }, [campaignId, entryId]);

  // A stat-block save/delete (#140) returns the full updated entry; swap it in
  // so both the editor and the infobox projection reflect the new stats.
  const handleStatsSaved = useCallback((updated) => {
    setArticle((prev) => prev ? { ...prev, entry: updated } : prev);
  }, []);

  const refreshArticle = useCallback(async () => {
    const refreshed = await fetchLoreEntry(campaignId, entryId);
    setArticle(refreshed);
  }, [campaignId, entryId]);

  const handleOwnersChange = useCallback(async (nextOwners) => {
    setFetchedOwnersError(null);
    setOwnersSaving(true);
    try {
      const saved = await replaceLoreOwners(
        campaignId,
        entryId,
        nextOwners.map((owner) => ({
          user_id: owner.user_id,
          owner_role: owner.owner_role,
        })),
      );
      setFetchedOwners(saved);
    } catch (e) {
      setFetchedOwnersError(e.message);
    } finally {
      setOwnersSaving(false);
    }
  }, [campaignId, entryId]);

  const handleToggleVersions = useCallback(async () => {
    if (versionsOpen) {
      setVersionsOpen(false);
      setVersions([]);
      setVersionsError(null);
      return;
    }
    setVersionsOpen(true);
    setVersionsLoading(true);
    setVersionsError(null);
    try {
      const result = await fetchLoreVersions(campaignId, entryId);
      setVersions(result);
    } catch (e) {
      setVersionsError(`Couldn't load the edit history: ${e.message}`);
    } finally {
      setVersionsLoading(false);
    }
  }, [campaignId, entryId, versionsOpen]);

  // The Talk page's History tab arrives as `#history` (T8(a), lane 7): the
  // list opens once the page knows this reader may see it. Once per visit,
  // so closing it again is the reader's choice.
  const historyAsked = useRef(false);
  const canHistory = Boolean(article && (isGm || article.entry?.viewer_owner_role === "primary"));
  useEffect(() => {
    if (hash !== "#history" || !canHistory || historyAsked.current) return;
    historyAsked.current = true;
    Promise.resolve().then(handleToggleVersions);
  }, [hash, canHistory, handleToggleVersions]);

  // Read out of `article` here rather than inside the callback: the compiler
  // infers the whole of `article` as the dependency of a member expression it
  // has to reach through, which does not match the one flag the restore
  // actually reads, and a manual dependency list it cannot verify is one it
  // will not optimise around (#182).
  const canViewPrivateNotes = article?.entry?.can_view_private_notes ?? false;
  const handleRestoreVersion = useCallback(async (version) => {
    if (!confirm(`Restore to version from ${new Date(version.created_at).toLocaleString()}?`)) return;
    setVersionsError(null);
    try {
      const payload = {
        entry_type: version.entry_type,
        title: version.title,
        pronouns: version.pronouns,
        body: version.body,
        sidebar_fields: version.sidebar_fields ?? [],
        timeline_events: version.timeline_events ?? [],
      };
      if (canViewPrivateNotes) {
        payload.player_private_notes = version.player_private_notes ?? null;
      }
      const updated = await updateLoreEntry(campaignId, entryId, payload);
      setArticle((prev) => prev ? { ...prev, entry: updated } : prev);
      setVersionsOpen(false);
      setVersions([]);
    } catch (e) {
      setVersionsError(`Couldn't restore that version: ${e.message}`);
    }
  }, [canViewPrivateNotes, campaignId, entryId]);

  const handleSaveArticle = useCallback(async (e) => {
    e.preventDefault();
    setArticleSaving(true);
    setArticleEditError(null);
    try {
      const showPronouns = articleEditForm.entry_type === "npc" || articleEditForm.entry_type === "player_character";
      const payload = {
        entry_type: articleEditForm.entry_type,
        title: articleEditForm.title.trim(),
        pronouns: showPronouns ? (articleEditForm.pronouns.trim() || null) : null,
        body: articleEditForm.body,
        gm_notes: isGm ? (articleEditForm.gm_notes.trim() || null) : (article?.entry?.gm_notes ?? null),
        sidebar_fields: article?.entry?.sidebar_fields ?? [],
        timeline_events: article?.entry?.timeline_events ?? [],
      };
      if (article?.entry?.can_view_private_notes) {
        payload.player_private_notes = articleEditForm.player_private_notes.trim() || null;
      }
      const updated = await updateLoreEntry(campaignId, entryId, payload);
      setArticle((prev) => prev ? { ...prev, entry: updated } : prev);
      navigate(`/campaigns/${campaignId}/wiki/${entryId}`, { replace: true });
    } catch (e2) {
      setArticleEditError(e2.message);
    } finally {
      setArticleSaving(false);
    }
  }, [article, articleEditForm, campaignId, entryId, isGm, navigate]);

  const handleDelete = useCallback(async () => {
    if (!confirm(`Delete "${article?.entry?.title}"? This cannot be undone.`)) return;
    try {
      await deleteLoreEntry(campaignId, entryId);
      navigate(`/campaigns/${campaignId}/wiki`, { replace: true });
    } catch (err) {
      alert(err.message);
    }
  }, [article?.entry?.title, campaignId, entryId, navigate]);

  const refreshEditSuggestions = useCallback(() => {
    const all = buildLinkSuggestions({
      body: articleEditForm.body,
      entries: allEntries,
      currentEntryId: entryId,
    });
    const fresh = all.filter((s) => !dismissedEditSuggestions.has(s.id));
    setEditSuggestions(fresh);
    setEditCheck({
      body: articleEditForm.body,
      note:
        fresh.length > 0
          ? null
          : all.length > 0
            ? "No new suggestions — you have dismissed the rest."
            : "No link suggestions found.",
    });
  }, [articleEditForm.body, allEntries, entryId, dismissedEditSuggestions]);

  const editCheckNote =
    editCheck.body === articleEditForm.body ? editCheck.note : null;

  const applyEditSuggestion = useCallback((suggestion) => {
    setArticleEditForm((prev) => ({ ...prev, body: applySuggestionToBody(prev.body, suggestion) }));
    setEditSuggestions((prev) => prev.filter((s) => s.id !== suggestion.id));
  }, []);

  const dismissEditSuggestion = useCallback((suggestion) => {
    setDismissedEditSuggestions((prev) => new Set([...prev, suggestion.id]));
    setEditSuggestions((prev) => prev.filter((s) => s.id !== suggestion.id));
  }, []);

  const applyAllEditSuggestions = useCallback(() => {
    setArticleEditForm((prev) => ({ ...prev, body: applySuggestionsToBody(prev.body, editSuggestions) }));
    setEditSuggestions([]);
  }, [editSuggestions]);

  const startAddRelationship = useCallback(() => {
    setEditingRelationshipId("new");
    setRelationshipForm(BLANK_REL_FORM);
    setRelationshipError(null);
  }, []);

  const startEditRelationship = useCallback((relationship) => {
    setEditingRelationshipId(relationship.id);
    setRelationshipForm({
      to_entry_id: relationship.to_entry_id,
      relation_label: relationship.relation_label,
      inverse_label: relationship.inverse_label ?? "",
    });
    setRelationshipError(null);
  }, []);

  const cancelRelationshipEdit = useCallback(() => {
    setEditingRelationshipId(null);
    setRelationshipForm(BLANK_REL_FORM);
    setRelationshipError(null);
  }, []);

  const handleSaveRelationship = useCallback(async (e) => {
    e.preventDefault();
    setRelationshipSaving(true);
    setRelationshipError(null);
    try {
      const payload = {
        to_entry_id: relationshipForm.to_entry_id,
        relation_label: relationshipForm.relation_label.trim(),
        inverse_label: relationshipForm.inverse_label.trim() || null,
      };
      if (editingRelationshipId === "new") {
        await createRelationship(campaignId, {
          from_entry_id: entryId,
          ...payload,
        });
      } else {
        await updateRelationship(campaignId, editingRelationshipId, payload);
      }
      await refreshArticle();
      setEditingRelationshipId(null);
      setRelationshipForm(BLANK_REL_FORM);
    } catch (e2) {
      setRelationshipError(e2.message);
    } finally {
      setRelationshipSaving(false);
    }
  }, [campaignId, entryId, editingRelationshipId, refreshArticle, relationshipForm]);

  const handleDeleteRelationship = useCallback(async (relationship) => {
    if (!confirm(`Delete relationship "${relationship.relation_label}"?`)) return;
    setRelationshipSaving(true);
    setRelationshipError(null);
    try {
      await deleteRelationship(campaignId, relationship.id);
      await refreshArticle();
      if (editingRelationshipId === relationship.id) {
        setEditingRelationshipId(null);
        setRelationshipForm(BLANK_REL_FORM);
      }
    } catch (e) {
      setRelationshipError(e.message);
    } finally {
      setRelationshipSaving(false);
    }
  }, [campaignId, editingRelationshipId, refreshArticle]);

  // ── Loading / error ──────────────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="min-h-screen bg-white dark:bg-gray-950 text-gray-900 dark:text-white flex items-center justify-center">
        <p className="text-gray-500">Loading article…</p>
      </div>
    );
  }

  if (error) {
    return (
      <BlockedState
        message={error}
        links={[
          { to: `/campaigns/${campaignId}/wiki`, label: "Back to the wiki" },
          { to: `/campaigns/${campaignId}`, label: "Back to the campaign" },
          { to: "/dashboard", label: HOME },
        ]}
      />
    );
  }

  const { entry, relationships, sessions } = article;
  const isFleshOutEligible = entry.entry_type === "npc" || entry.entry_type === "creature";

  // ── Render ───────────────────────────────────────────────────────────────────

  return (
    <div className="flex flex-1 flex-col bg-white dark:bg-gray-950 text-gray-900 dark:text-white">

      {/* Header */}
      <header className="border-b border-gray-200 dark:border-gray-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm flex-wrap">
          <Link
            to={`/campaigns/${campaignId}`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            {campaign?.name ?? "Campaign"}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <Link
            to={`/campaigns/${campaignId}/wiki`}
            className="text-gray-500 hover:text-gray-900 dark:hover:text-white transition"
          >
            {WIKI}
          </Link>
          <span className="text-gray-400 dark:text-gray-700">/</span>
          <span className="font-semibold truncate max-w-xs">{entry.title}</span>
          {isEditMode && (
            <>
              <span className="text-gray-400 dark:text-gray-700">/</span>
              <span className="font-semibold">Edit</span>
            </>
          )}
        </div>
        <div className="flex items-center gap-3">
          {isGm && (
            <Link
              to={`/campaigns/${campaignId}/wiki/new`}
              className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
            >
              New article
            </Link>
          )}
          {entry.can_edit && (
            isEditMode ? (
              <Link
                to={`/campaigns/${campaignId}/wiki/${entry.id}`}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                View article
              </Link>
            ) : (
              <Link
                to={`/campaigns/${campaignId}/wiki/${entry.id}/edit`}
                className="rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs hover:bg-gray-100 dark:hover:bg-gray-800 transition"
              >
                Edit article
              </Link>
            )
          )}
          {!isEditMode && isGm && (
            <AddToShelf
              sessions={allSessions}
              campaignId={campaignId}
              card={{ card_kind: "lore", lore_entry_id: entry.id }}
            />
          )}
          {/* History is the article's tab now (T8(a), lane 7): see the tab bar
              under the title. */}
          {!isEditMode && isGm && !currentDraft && (
            <button
              onClick={() => { setDraftError(null); setDraftModalMode("rephrase"); }}
              className="rounded-lg border border-indigo-700 text-indigo-300 hover:bg-indigo-950 px-3 py-1.5 text-xs transition"
              title="Send this article through the LLM for a rephrasing pass"
            >
              Rephrase with LLM
            </button>
          )}
          {!isEditMode && isGm && !currentDraft && isFleshOutEligible && (
            <button
              onClick={() => { setDraftError(null); setDraftModalMode("expand_backstory"); }}
              className="rounded-lg border border-indigo-700 text-indigo-300 hover:bg-indigo-950 px-3 py-1.5 text-xs transition"
              title="Draft an expanded backstory with the LLM"
            >
              Generate backstory
            </button>
          )}
          {!isEditMode && isGm && !currentDraft && isFleshOutEligible && (
            <button
              onClick={() => { setDraftError(null); setDraftModalMode("generate_statblock"); }}
              className="rounded-lg border border-indigo-700 text-indigo-300 hover:bg-indigo-950 px-3 py-1.5 text-xs transition"
              title="Draft a stat block with the LLM"
            >
              Generate stat block
            </button>
          )}
          {!isEditMode && isGm && currentDraft && (
            <Link
              to={`/campaigns/${campaignId}/wiki/${entryId}/draft`}
              className="rounded-lg border border-amber-700 text-amber-300 hover:bg-amber-950 px-3 py-1.5 text-xs transition"
            >
              Open draft review
            </Link>
          )}
          {!isEditMode && isGm && (
            <button
              onClick={handleDelete}
              className="rounded-lg border border-red-800 text-red-400 hover:bg-red-950 px-3 py-1.5 text-xs transition"
            >
              Delete
            </button>
          )}
        </div>
      </header>

      {draftModalMode && (
        <DraftStartModal
          mode={draftModalMode}
          directives={draftDirectives}
          onChangeDirectives={setDraftDirectives}
          onSubmit={handleStartDraft}
          onCancel={() => { setDraftModalMode(null); setDraftDirectives(""); setDraftError(null); }}
          submitting={draftSubmitting}
          error={draftError}
        />
      )}

      <div className="flex flex-1">

        {/* Left sidebar — category browser */}
        <aside className="hidden md:flex flex-col w-52 shrink-0 border-r border-gray-200 dark:border-gray-800 py-6 px-3 gap-1 overflow-y-auto">
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-2">{WIKI}</p>
          {/* The rail is this page's only navigation surface, so search sits
              in it here — on the wiki home it is in the main column (#396). */}
          <WikiSearch campaignId={campaignId} className="px-1 mb-2" />
          <Link
            to={`/campaigns/${campaignId}/wiki`}
            className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition mb-1"
          >
            <span>{WIKI_HOME}</span>
          </Link>
          {isGm && (
            <Link
              to={`/campaigns/${campaignId}/wiki/new`}
              className="w-full flex items-center justify-between rounded-lg px-2 py-1.5 text-sm text-gray-600 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-white transition"
            >
              <span>New article</span>
              <span className="text-xs text-gray-500">+</span>
            </Link>
          )}
          <p className="text-xs font-semibold text-gray-500 uppercase tracking-wider px-2 mb-1 mt-3">Categories</p>
          {LORE_TYPES.filter((t) => byType[t]?.length > 0).map((t) => (
            <SidebarSection
              key={t}
              type={t}
              entries={byType[t]}
              campaignId={campaignId}
              activeEntryId={entryId}
              isOpen={openSections.has(t)}
              onToggle={() => toggleSection(t)}
            />
          ))}
          {allEntries.length < entriesTotal && (
            <button
              type="button"
              onClick={loadMoreEntries}
              disabled={loadingMoreEntries}
              className="mt-2 w-full rounded-lg border border-gray-300 dark:border-gray-700 px-3 py-1.5 text-xs text-gray-600 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-400 transition disabled:opacity-50"
            >
              {loadingMoreEntries ? "Loading…" : `Load more (${allEntries.length} of ${entriesTotal})`}
            </button>
          )}
          {loadMoreError && (
            <p className="mt-1 px-2 text-xs text-red-400">{loadMoreError}</p>
          )}
        </aside>

        {/* Article area */}
        <main className="flex-1 min-w-0 px-6 py-8">
          <div className="flex flex-col lg:flex-row gap-8 w-full">

            {/* Article body */}
            <article className="flex-1 min-w-0 space-y-5">
              {editDenied && (
                <p
                  role="status"
                  className="rounded-lg border border-amber-300 dark:border-amber-900/60 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-sm text-amber-800 dark:text-amber-200"
                >
                  You can read this article but not edit it — the GM owns the
                  campaign wiki, apart from your own character's article.
                </p>
              )}
              {isEditMode ? (
                <form onSubmit={handleSaveArticle} className="space-y-5">
                  <div className="border-b border-gray-200 dark:border-gray-700 pb-4">
                    <p className="text-xs font-semibold uppercase tracking-wide text-gray-500">Editing article</p>
                    <h1 className="mt-1 text-2xl font-bold">{entry.title}</h1>
                    <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
                      Changes here update the article directly without sending you back to an entries list.
                    </p>
                  </div>

                  <div className="grid gap-4 md:grid-cols-[12rem_1fr]">
                    <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Entry type</label>
                    <select
                      value={articleEditForm.entry_type}
                      onChange={(e) => setArticleEditForm((prev) => ({ ...prev, entry_type: e.target.value }))}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
                    >
                      {LORE_TYPES.map((type) => (
                        <option key={type} value={type}>{TYPE_LABELS[type] ?? type}</option>
                      ))}
                    </select>

                    <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Name</label>
                    <input
                      required
                      value={articleEditForm.title}
                      onChange={(e) => setArticleEditForm((prev) => ({ ...prev, title: e.target.value }))}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
                    />

                    {(articleEditForm.entry_type === "npc" || articleEditForm.entry_type === "player_character") && (
                      <>
                        <label className="text-sm font-medium text-gray-600 dark:text-gray-300 pt-2">Pronouns</label>
                        <input
                          value={articleEditForm.pronouns}
                          onChange={(e) => setArticleEditForm((prev) => ({ ...prev, pronouns: e.target.value }))}
                          placeholder="e.g. they/them"
                          className="rounded-lg border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm"
                        />
                      </>
                    )}
                  </div>

                  <div>
                    <label className="block text-sm font-medium text-gray-600 dark:text-gray-300 mb-1">Body</label>
                    <div className="flex flex-col">
                      <FormatToolbar
                        textareaRef={bodyTextareaRef}
                        value={articleEditForm.body}
                        onChange={(next) => setArticleEditForm((prev) => ({ ...prev, body: next }))}
                      />
                      <textarea
                        ref={bodyTextareaRef}
                        required
                        rows={24}
                        value={articleEditForm.body}
                        onChange={(e) => setArticleEditForm((prev) => ({ ...prev, body: e.target.value }))}
                        className="rounded-b-lg rounded-t-none border border-gray-300 dark:border-gray-700 bg-white dark:bg-gray-800 px-3 py-2 text-sm leading-relaxed resize-y font-mono"
                      />
                    </div>
                  </div>

                  {isGm && (
                    <div>
                      <label className="block text-sm font-medium text-gray-600 dark:text-gray-300 mb-1">
                        GM notes <span className="text-xs text-gray-500 font-normal">(private — players never see this)</span>
                      </label>
                      <textarea
                        rows={4}
                        value={articleEditForm.gm_notes}
                        onChange={(e) => setArticleEditForm((prev) => ({ ...prev, gm_notes: e.target.value }))}
                        placeholder="Secret motivations, hidden stats, plot hooks…"
                        className="w-full rounded-lg border border-red-900/60 bg-red-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
                      />
                    </div>
                  )}

                  {article?.entry?.entry_type === "player_character" && article?.entry?.can_view_private_notes && (
                    <div>
                      <label className="block text-sm font-medium text-gray-600 dark:text-gray-300 mb-1">
                        Private character notes <span className="text-xs text-gray-500 font-normal">(visible to you and the GM)</span>
                      </label>
                      <textarea
                        rows={4}
                        value={articleEditForm.player_private_notes}
                        onChange={(e) => setArticleEditForm((prev) => ({ ...prev, player_private_notes: e.target.value }))}
                        placeholder="Secrets, plans, and private character context…"
                        className="w-full rounded-lg border border-amber-900/60 bg-amber-950/20 px-3 py-2 text-sm resize-y text-gray-100 placeholder-gray-600"
                      />
                    </div>
                  )}

                  {editSuggestions.length > 0 && (
                    <div className="rounded-lg border border-indigo-800 bg-indigo-950/30 p-4 space-y-3">
                      <div className="flex items-center justify-between gap-3">
                        <p className="text-xs font-semibold text-indigo-300 uppercase tracking-wide">
                          Link suggestions ({editSuggestions.length})
                        </p>
                        <div className="flex gap-2">
                          <button
                            type="button"
                            onClick={applyAllEditSuggestions}
                            className="rounded-lg bg-indigo-600 px-2.5 py-1 text-xs font-medium hover:bg-indigo-500 transition"
                          >
                            Apply all
                          </button>
                          <button
                            type="button"
                            onClick={refreshEditSuggestions}
                            className="rounded-lg border border-indigo-700 px-2.5 py-1 text-xs text-indigo-300 hover:bg-indigo-900/40 transition"
                          >
                            Refresh
                          </button>
                        </div>
                      </div>
                      <div className="space-y-2">
                        {editSuggestions.map((s) => (
                          <div key={s.id} className="flex items-start gap-2 text-xs">
                            <span className="flex-1 text-gray-300">
                              <span className="font-medium text-white">{s.matched_text}</span>
                              {s.context_snippet && (
                                <span className="ml-1 text-gray-500">— {s.context_snippet}</span>
                              )}
                            </span>
                            <div className="flex gap-1.5 shrink-0">
                              <button
                                type="button"
                                onClick={() => applyEditSuggestion(s)}
                                className="rounded bg-indigo-700 px-2 py-0.5 text-xs hover:bg-indigo-600 transition"
                              >
                                Apply
                              </button>
                              <button
                                type="button"
                                onClick={() => dismissEditSuggestion(s)}
                                className="rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-400 hover:bg-gray-800 transition"
                              >
                                Dismiss
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {editSuggestions.length === 0 && articleEditForm.body && (
                    <div className="flex flex-wrap items-center justify-start gap-2">
                      <button
                        type="button"
                        onClick={refreshEditSuggestions}
                        className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                      >
                        Check for link suggestions
                      </button>
                      {editCheckNote && (
                        <span role="status" className="text-xs text-gray-500 dark:text-gray-500">
                          {editCheckNote}
                        </span>
                      )}
                    </div>
                  )}

                  {articleEditError && <p className="text-sm text-red-400">{articleEditError}</p>}

                  <div className="flex items-center justify-end gap-3 border-t border-gray-200 dark:border-gray-800 pt-4">
                    <button
                      type="button"
                      onClick={() => navigate(`/campaigns/${campaignId}/wiki/${entryId}`)}
                      className="rounded-lg border border-gray-300 dark:border-gray-700 px-4 py-2 text-sm hover:bg-gray-100 dark:hover:bg-gray-800 transition"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={articleSaving}
                      className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium hover:bg-indigo-500 disabled:opacity-50 transition"
                    >
                      {articleSaving ? "Saving…" : "Save article"}
                    </button>
                  </div>
                </form>
              ) : (
                <>
                  {isGm && currentDraft && (
                    <div className="rounded-lg border border-amber-700 bg-amber-950/40 px-4 py-3 text-sm text-amber-100">
                      <div className="flex items-center justify-between gap-3">
                        <div>
                          <p className="font-medium">An LLM draft for this article is awaiting review.</p>
                          <p className="text-xs text-amber-200/80 mt-0.5">
                            {currentDraft.status === "generating"
                              ? `The LLM is working on iteration ${currentDraft.iteration_count + 1}.`
                              : currentDraft.status === "failed"
                                ? "The last LLM call failed — open the draft to retry, edit manually, or discard."
                                : `Ready for review${currentDraft.iteration_count > 0 ? ` (after ${currentDraft.iteration_count} feedback round${currentDraft.iteration_count === 1 ? "" : "s"})` : ""}.`}
                          </p>
                        </div>
                        <Link
                          to={`/campaigns/${campaignId}/wiki/${entryId}/draft`}
                          className="shrink-0 rounded-lg border border-amber-600 bg-amber-900/40 hover:bg-amber-800/60 px-3 py-1.5 text-xs font-medium text-amber-100 transition"
                        >
                          Open review →
                        </Link>
                      </div>
                    </div>
                  )}
                  {/* Title */}
                  <div className="border-b border-gray-200 dark:border-gray-700 pb-4">
                    <div className="flex items-center gap-3 flex-wrap mb-1">
                      <span className={`inline-block rounded border px-2 py-0.5 text-xs font-medium ${TYPE_COLOURS[entry.entry_type] ?? TYPE_COLOURS.concept}`}>
                        {TYPE_LABELS[entry.entry_type] ?? entry.entry_type}
                      </span>
                      {entry.pronouns && (
                        <span className="text-sm text-gray-500">({entry.pronouns})</span>
                      )}
                    </div>
                    <h1 className="text-2xl font-bold">{entry.title}</h1>
                    {entry.aliases?.length > 0 && (
                      <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
                        Also known as {entry.aliases.map((alias) => alias.alias).join(", ")}
                      </p>
                    )}
                  </div>
                  {/* Read · Talk · History (IS-201, T8(a)): the drawn bar, on
                      today's page until the wiki lane rebuilds it. */}
                  <div className="qb art-tabs-bed">
                    <ArticleTabs
                      campaignId={campaignId}
                      entryId={entry.id}
                      active="read"
                      talk={talkCount}
                      history={isGm || entry.viewer_owner_role === "primary"}
                      historyOpen={versionsOpen}
                      onHistory={handleToggleVersions}
                      routed={routed}
                    />
                  </div>

                  {/* Summary */}
                  {entry.summary && (
                    <p className="text-sm text-gray-500 dark:text-gray-400 italic border-l-2 border-gray-300 dark:border-gray-700 pl-3">
                      {entry.summary}
                    </p>
                  )}

                  {/* Body with [[link]] rendering */}
                  <BodyWithLinks
                    body={entry.body}
                    entryByTitle={entryLookup}
                    campaignId={campaignId}
                  />
                </>
              )}

              {/* Typed stat block editor (#140) — GM, edit mode, npc/creature. */}
              {isEditMode && isGm && (entry.entry_type === "npc" || entry.entry_type === "creature") && (
                <StatBlockEditor
                  campaignId={campaignId}
                  entryId={entryId}
                  entry={entry}
                  campaign={campaign}
                  schema={systemSchema}
                  onSaved={handleStatsSaved}
                />
              )}

              {/* The only place the timeline renders (#379). The infobox used
                  to carry a cramped second copy of the same events. */}
              {!isEditMode && entry.timeline_events?.length > 0 && (
                <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
                  <div>
                    <p className="text-sm font-medium">Character Timeline</p>
                    <p className="text-xs text-gray-500">Structured history captured on this wiki page.</p>
                  </div>
                  <div className="space-y-3">
                    {entry.timeline_events.map((event) => {
                      const linkedEntry = event.related_entry_id ? allEntries.find((candidate) => candidate.id === event.related_entry_id) : null;
                      const sourceSession = event.session_id ? allSessions.find((session) => session.id === event.session_id) : null;
                      const sourceMilestone = event.milestone_id ? milestones.find((milestone) => milestone.id === event.milestone_id) : null;
                      return (
                        <div key={event.id} className="border-l-2 border-indigo-500/40 pl-4">
                          <div className="flex items-center gap-2">
                            <p className="font-medium">{event.title}</p>
                            <VisibilityBadge visibility={event.visibility} />
                          </div>
                          {event.details && (
                            <p className="mt-1 text-sm text-gray-700 dark:text-gray-300 whitespace-pre-wrap">{event.details}</p>
                          )}
                          <div className="mt-1 flex flex-wrap gap-3 text-xs text-gray-500 dark:text-gray-400">
                            {linkedEntry && (
                              <Link to={`/campaigns/${campaignId}/wiki/${linkedEntry.id}`} className="text-indigo-400 hover:underline">
                                {linkedEntry.title}
                              </Link>
                            )}
                            {sourceSession && (
                              <span>Session: {sourceSession.title || "Untitled session"}</span>
                            )}
                            {sourceMilestone && (
                              <span>Milestone: {sourceMilestone.title}</span>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* GM notes */}
              {!isEditMode && isGm && (
                <GmNotesBox
                  notes={entry.gm_notes}
                  campaignId={campaignId}
                  entryId={entryId}
                  onSaved={(updated) => setArticle((prev) => prev ? { ...prev, entry: updated } : prev)}
                />
              )}
              {!isEditMode && entry.entry_type === "player_character" && entry.can_view_private_notes && (
                <PrivateNotesBox
                  notes={entry.player_private_notes}
                  campaignId={campaignId}
                  entryId={entryId}
                  onSaved={(updated) => setArticle((prev) => prev ? { ...prev, entry: updated } : prev)}
                />
              )}
              {!isEditMode && (relationships.length > 0 || canEditRelationships) && (
                <RelationshipManager
                  entry={entry}
                  relationships={relationships}
                  entries={allEntries}
                  campaignId={campaignId}
                  canEdit={canEditRelationships}
                  editingRelationshipId={editingRelationshipId}
                  form={relationshipForm}
                  saving={relationshipSaving}
                  error={relationshipError}
                  onFormChange={setRelationshipForm}
                  onStartAdd={startAddRelationship}
                  onStartEdit={startEditRelationship}
                  onCancel={cancelRelationshipEdit}
                  onSubmit={handleSaveRelationship}
                  onDelete={handleDeleteRelationship}
                />
              )}
              {!isEditMode && (isGm || entry.viewer_owner_role === "primary") && versionsOpen && (
                <div className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-50 dark:bg-gray-900 px-4 py-3 space-y-3">
                  <div>
                    <p className="text-sm font-medium">Edit History</p>
                    <p className="text-xs text-gray-500">
                      Restore a previous public version{entry.can_view_private_notes ? " and private character notes" : ""}.
                    </p>
                  </div>
                  {versionsError && (
                    <p className="text-xs text-red-400">{versionsError}</p>
                  )}
                  {versionsLoading ? (
                    <p className="text-xs text-gray-500">Loading…</p>
                  ) : versions.length === 0 ? (
                    // With an error above, "No edit history yet" would be a
                    // second, contradictory claim: we do not know either way.
                    versionsError ? null : <p className="text-xs text-gray-500">No edit history yet.</p>
                  ) : (
                    <div className="space-y-2">
                      {versions.map((version) => (
                        <div key={version.id} className="rounded border border-gray-200 dark:border-gray-800 px-3 py-2">
                          <div className="flex items-center justify-between gap-3">
                            <span className="text-xs text-gray-500">{new Date(version.created_at).toLocaleString()}</span>
                            <button
                              onClick={() => handleRestoreVersion(version)}
                              className="text-xs text-indigo-400 hover:text-indigo-300 transition"
                            >
                              Restore
                            </button>
                          </div>
                          <p className="mt-1 text-xs text-gray-600 dark:text-gray-400 whitespace-pre-wrap line-clamp-3">{version.body}</p>
                          {entry.can_view_private_notes && version.player_private_notes && (
                            <p className="mt-2 text-xs text-amber-300 whitespace-pre-wrap line-clamp-3">{version.player_private_notes}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
              {!isEditMode && isGm && entry.entry_type === "player_character" && (
                <OwnerManager
                  members={members}
                  owners={owners}
                  onChange={handleOwnersChange}
                  saving={ownersSaving}
                  error={ownersError}
                />
              )}
            </article>

            {/* Right infobox */}
            <Infobox
              entry={entry}
              relationships={relationships}
              sessions={sessions}
              allSessions={allSessions}
              allEntries={allEntries}
              campaignId={campaignId}
              isGm={isGm}
              schema={systemSchema}
              schemaError={schemaError}
              onImageSave={handleImageSave}
              onImageDelete={handleImageDelete}
            />
          </div>
        </main>
      </div>
    </div>
  );
}
