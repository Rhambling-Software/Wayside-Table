/**
 * WikiText — the one renderer for a page's body (lane 8 PR P1, WIKI-3's gap,
 * built here so P2's article page has it ready).
 *
 * It renders exactly what `parseWikiDoc` (`wikiText.js`) parsed from the text
 * the server already rendered for this reader — headings, lists, a quote, a
 * table, a fenced code block, `[[links]]`, `[^footnotes]`, and the `:::`
 * asides (GM, "for X", the party) hatched and labelled. **It never decides
 * who sees what**: every block reaching this component is one the current
 * reader may already read, because the server dropped every other one
 * without a trace before this text arrived.
 *
 *   <WikiText text={entry.text} resolveLink={resolveLink} idPrefix="a1-" />
 *
 * `resolveLink(title, section)` turns a `[[Title]]`/`[[Title#Section]]`
 * target into one of:
 *   - `{ kind: "page", href, gm }` — a page this reader may open; `gm` tints
 *     the link the way the drawing does for a page only a GM could open (it
 *     is drawn plain text instead of a page a *this* reader cannot open at
 *     all — that page is never handed a link to it, since `resolveLink` is
 *     the caller's to answer honestly)
 *   - `{ kind: "rule", href }` — a rules entry (`IS-066`)
 *   - `{ kind: "wanted", title }` — no page yet; drawn dashed, with "new"
 *   - `null`/`undefined` — no resolver was given, or the target could not be
 *     resolved for another reason: rendered as plain text, the display text
 *     if the writer gave one, else the bare title. **Never a "wanted" link
 *     by default** — that would tell a reader a page does not exist when the
 *     truth may only be that this component was not given enough to say.
 *
 * With no `resolveLink` at all (every P1 surface: none of them renders a
 * page's body), every link renders as plain text. That is correct for a
 * one-line summary, which is prose and never wiki markup, and it is what
 * keeps this component usable standalone, tested, before P2 wires the first
 * real resolver in.
 *
 * `campaignId` (optional) turns `![[Map: X]]` into a small picture of the
 * campaign's map X (`MapEmbed.jsx`); without it that embed is a link as any
 * other.
 *
 * `wantedHref(title)` builds the "new" link's `href` for a `wanted` target
 * (P2's article page passes the campaign-scoped `/campaigns/:id/wiki/new`;
 * the default is the campaign-less `/wiki/new`, only ever right on a
 * standalone still). It travels through a context, not a prop, so it never
 * has to be threaded through every inline node between here and `WikiLink`.
 */

import { Fragment, createContext, useContext, useMemo } from "react";
import { Link, useInRouterContext } from "react-router";
import { cx } from "../ui/cx.js";
import { Icon } from "../ui/Icon/index.jsx";
import { slug } from "../ui/OnThisPage/index.jsx";
import { MapEmbed, MapEmbedCtx, mapEmbedLoader, mapEmbedName } from "./MapEmbed.jsx";
import { asideLabel, parseInline, parseWikiDoc, shownText } from "./wikiText.js";
import "./WikiText.css";

export function InlineTokens({ tokens, resolveLink, footnoteIndex }) {
  return tokens.map((tok, i) => {
    const key = i;
    switch (tok.type) {
      case "text":
        return <Fragment key={key}>{tok.value}</Fragment>;
      case "strong":
        return (
          <strong key={key}>
            <InlineTokens tokens={tok.children} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
          </strong>
        );
      case "em":
        return (
          <em key={key}>
            <InlineTokens tokens={tok.children} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
          </em>
        );
      case "del":
        return (
          <del key={key}>
            <InlineTokens tokens={tok.children} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
          </del>
        );
      case "code":
        return <code key={key}>{tok.value}</code>;
      case "footnoteRef": {
        const n = footnoteIndex.get(tok.label);
        return n == null ? null : (
          <sup key={key} className="wtx-fnref">
            <a href={`#wtx-fn-${tok.label}`}>{n}</a>
          </sup>
        );
      }
      case "link":
        // `wantedHref` reaches `WikiLink` through `WantedHrefCtx`, not a prop.
        return <WikiLink key={key} token={tok} resolveLink={resolveLink} />;
      case "weblink":
        // Only an http(s) or mailto address reaches here (`wikiText.js`).
        return (
          <a key={key} className="wtx-link wtx-link--web" href={tok.href} target="_blank" rel="noopener noreferrer">
            {tok.value}
          </a>
        );
      case "outsideImage":
        // A picture from an outside address (#1138, D297): a link a reader
        // may follow, never a request made as the page opens.
        return (
          <a key={key} className="wtx-link wtx-link--web" href={tok.href} target="_blank" rel="noopener noreferrer">
            {tok.alt || tok.src}
          </a>
        );
      case "image":
        return <img key={key} className="wtx-img" src={tok.src} alt={tok.alt} loading="lazy" />;
      default:
        return null;
    }
  });
}

// `wantedHref` is a caller-scoped builder for a not-yet-written page's link
// (default: the campaign-less `/wiki/new`, which is only ever right on a
// standalone still — a real page is always under `/campaigns/:id/...`). A
// context rather than one more prop threaded through every inline node.
const WantedHrefCtx = createContext(null);

/** A link inside the app: the router's where there is one, so the app isn't
 * loaded again; `/design` draws this with no router at all. */
function AppLink({ href, ...rest }) {
  return useInRouterContext() ? <Link to={href} {...rest} /> : <a href={href} {...rest} />;
}

function WikiLink({ token, resolveLink }) {
  const wantedHref = useContext(WantedHrefCtx);
  const mapEmbeds = useContext(MapEmbedCtx);
  const shown = token.display || token.title;
  const mapName = token.embed && mapEmbeds ? mapEmbedName(token.title) : null;
  if (mapName) return <MapEmbed name={mapName} shown={token.display || `Map: ${mapName}`} />;
  const resolved = resolveLink ? resolveLink(token.title, token.section) : null;
  if (!resolved) return <>{shown}</>;
  if (resolved.kind === "wanted") {
    const href = wantedHref ? wantedHref(token.title) : `/wiki/new?title=${encodeURIComponent(token.title)}`;
    return (
      <AppLink className="wtx-link wtx-link--wanted" href={href}>
        {shown}
        <span className="wtx-tag" aria-hidden="true">
          new
        </span>
      </AppLink>
    );
  }
  if (resolved.kind === "rule") {
    return (
      <AppLink className="wtx-link wtx-link--rule" href={resolved.href}>
        {shown}
        <span className="wtx-tag" aria-hidden="true">
          Rules
        </span>
      </AppLink>
    );
  }
  // [[Salt Road#History]] opens at the heading: its anchor is the heading's slug.
  const at = token.section && !resolved.href.includes("#") ? `#${slug(token.section)}` : "";
  return (
    <AppLink className={cx("wtx-link", resolved.gm && "wtx-link--gm")} href={`${resolved.href}${at}`}>
      {shown}
      {resolved.gm && <span className="wtx-vh"> (GMs only)</span>}
    </AppLink>
  );
}

function Paragraph({ text, resolveLink, footnoteIndex }) {
  return (
    <p>
      <InlineTokens tokens={parseInline(text)} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
    </p>
  );
}

function Blocks({ nodes, resolveLink, footnoteIndex, idPrefix }) {
  return nodes.map((node, i) => (
    <Block key={i} node={node} resolveLink={resolveLink} footnoteIndex={footnoteIndex} idPrefix={idPrefix} />
  ));
}

function Block({ node, resolveLink, footnoteIndex, idPrefix }) {
  switch (node.type) {
    case "paragraph":
      return <Paragraph text={node.text} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />;
    case "heading": {
      const Tag = `h${Math.min(6, node.level + 1)}`; // the page's own <h1> is the title
      const tokens = parseInline(node.text);
      const title = shownText(tokens).trim();
      // `data-title`: the heading without a link's "new" or a footnote's
      // number, for the list of sections beside the page (`OnThisPage`).
      return (
        <Tag id={`${idPrefix}${slug(title)}`} data-title={title}>
          <InlineTokens tokens={tokens} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
        </Tag>
      );
    }
    case "hr":
      return <hr />;
    case "code":
      return (
        <pre className="wtx-code">
          <code>{node.code}</code>
        </pre>
      );
    case "blockquote":
      return (
        <blockquote>
          <Blocks nodes={node.children} resolveLink={resolveLink} footnoteIndex={footnoteIndex} idPrefix={idPrefix} />
        </blockquote>
      );
    case "table":
      return (
        <div className="wtx-table-wrap">
          <table>
            <thead>
              <tr>
                {node.head.map((cell, i) => (
                  <th key={i} style={node.align[i] ? { textAlign: node.align[i] } : undefined}>
                    <InlineTokens tokens={parseInline(cell)} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {node.rows.map((row, r) => (
                <tr key={r}>
                  {node.head.map((_, c) => (
                    <td key={c} style={node.align[c] ? { textAlign: node.align[c] } : undefined}>
                      <InlineTokens tokens={parseInline(row[c] ?? "")} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "list": {
      const Tag = node.ordered ? "ol" : "ul";
      return (
        <Tag className={node.task ? "wtx-tasks" : undefined}>
          {node.items.map((item, i) =>
            item.done == null ? (
              <li key={i}>
                <InlineTokens tokens={parseInline(item.text)} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
              </li>
            ) : (
              <li key={i} className={cx("wtx-task", item.done && "wtx-task--done")}>
                <span className="wtx-task__box" role="img" aria-label={item.done ? "Done" : "Not done"}>
                  {item.done ? "✓" : ""}
                </span>
                <InlineTokens tokens={parseInline(item.text)} resolveLink={resolveLink} footnoteIndex={footnoteIndex} />
              </li>
            ),
          )}
        </Tag>
      );
    }
    case "aside": {
      const partyKind = node.kind === "party";
      return (
        <aside
          className={cx("wtx-aside", partyKind ? "wtx-aside--party" : "wtx-aside--gm")}
          aria-label={asideLabel(node)}
        >
          <div className="wtx-aside__label">
            <Icon name={partyKind ? "party" : node.kind === "for" ? "lock" : "gm-only"} />
            {asideLabel(node)}
          </div>
          <Blocks nodes={node.children} resolveLink={resolveLink} footnoteIndex={footnoteIndex} idPrefix={idPrefix} />
        </aside>
      );
    }
    default:
      return null;
  }
}

/**
 * `idPrefix` keeps heading and footnote anchors unique when more than one
 * `WikiText` is on a page at once (a hover preview beside the article it
 * previews, say) — never required on a page with exactly one.
 */
export function WikiText({ text, resolveLink, wantedHref, campaignId, idPrefix = "", className }) {
  // `![[Map: X]]` draws the map only when it is known whose maps to look in.
  const mapEmbeds = useMemo(() => (campaignId ? mapEmbedLoader(campaignId) : null), [campaignId]);
  const { blocks, footnotes } = parseWikiDoc(text);
  const footnoteIndex = new Map(footnotes.map((f, i) => [f.label, i + 1]));
  return (
    <WantedHrefCtx.Provider value={wantedHref ?? null}>
      <MapEmbedCtx.Provider value={mapEmbeds}>
        <div className={cx("prose", "wtx", className)}>
          <Blocks nodes={blocks} resolveLink={resolveLink} footnoteIndex={footnoteIndex} idPrefix={idPrefix} />
        </div>
      </MapEmbedCtx.Provider>
    </WantedHrefCtx.Provider>
  );
}
