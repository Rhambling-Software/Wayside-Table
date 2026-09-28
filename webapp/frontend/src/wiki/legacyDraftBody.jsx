/**
 * legacyDraftBody — the pre-lane-8-editor Markdown renderer used only by
 * `WikiDraftReview.jsx` to show a draft's before/after body (lane 6's LLM
 * drafts pipeline, not yet rebuilt over `wiki_text.render_for`/`WikiText`).
 *
 * Extracted verbatim from `WikiArticle.jsx` (lane 8 PR P3, #734) when that
 * page was deleted, so the draft review page keeps working exactly as it did.
 * A draft's before/after text is legacy `body`/`gm_notes`-shaped, not the
 * lane 8 block text, so it is drawn with the old `[[link]]`-only renderer
 * rather than `WikiText` (which expects `:::` block markup a draft doesn't
 * carry). Rebuilding drafts on lane 8's text is out of this PR's scope.
 */

import ReactMarkdown from "react-markdown";
import { Link } from "react-router";
import { ENTRY_TYPE_COLOURS as TYPE_COLOURS } from "../entryTypes.js";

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
