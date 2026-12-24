/**
 * OnThisPage — the sections of a word-heavy page, as links (D110).
 *
 * Built from the page's own `h2`s, read out of the rendered page rather than
 * typed beside it, so a markdown guide and a hand-written policy page get the
 * same thing and neither can go stale: a heading renamed is a link renamed.
 * `of` is a ref to the element the headings are in.
 *
 *   const body = useRef(null);
 *   <OnThisPage of={body} />
 *   <main ref={body}>…<h2>What is kept</h2>…</main>
 *
 * - **Anchors.** A heading that has an `id` keeps it — Help's guides give
 *   theirs one, so a link to a section is stable. One that has none is given
 *   one from its words (`What is kept` → `what-is-kept`), made unique on the
 *   page, which is the same every time the page is drawn.
 * - **It follows the page.** A page that fills in after a fetch, or changes
 *   under the reader, changes the list: the headings are watched, not read
 *   once.
 * - **Where you are.** As the page scrolls, the section whose heading has
 *   passed the upper third of the window is marked `aria-current`, and drawn
 *   so. Where there is no `IntersectionObserver` (a test's jsdom) nothing is
 *   marked, which is the whole of what it costs to go without.
 * - **Nothing to list, nothing drawn** — a page with one heading or none has
 *   no sections to go between.
 *
 * It is a `nav` named by its visible label, so it is a landmark a screen
 * reader can jump to and distinct from the page's other navs, and every entry
 * is an ordinary link: reachable with Tab, followed with Enter, and the
 * browser's own scroll to the fragment, in whichever element scrolls.
 */

import { useEffect, useId, useMemo, useState, useSyncExternalStore } from "react";
import { cx } from "../cx.js";
import "./OnThisPage.css";

/** "What this server keeps, and who can see it" → "what-this-server-keeps-and-who-can-see-it". */
export function slug(text) {
  return String(text)
    .toLowerCase()
    .normalize("NFKD")
    .replace(/\p{M}/gu, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/**
 * The page's headings as `[{ id, text }]`, each with the id it has or the one
 * it will be given. Pure: it reads the page and changes nothing, so it can be
 * the snapshot `useSyncExternalStore` compares.
 */
export function readHeadings(root, selector = "h2") {
  if (!root) return [];
  const taken = new Set();
  return [...root.querySelectorAll(selector)].map((h, i) => {
    let id = h.id;
    if (!id) {
      const base = slug(titleOf(h)) || `section-${i + 1}`;
      id = base;
      for (let n = 2; taken.has(id) || elsewhere(h, id); n += 1) id = `${base}-${n}`;
    }
    taken.add(id);
    return { id, text: titleOf(h).trim() };
  });
}

/** What a heading says: the title it was given, where it also holds marks that
 * are not part of it, else its text. */
function titleOf(heading) {
  return heading.dataset.title || heading.textContent;
}

/** An id already worn by something other than this heading. */
function elsewhere(heading, id) {
  const el = heading.ownerDocument.getElementById(id);
  return Boolean(el) && el !== heading;
}

/** Give each heading the id `readHeadings` said it would have. */
function anchor(root, selector) {
  const items = readHeadings(root, selector);
  root.querySelectorAll(selector).forEach((h, i) => {
    if (!h.id && items[i]) h.id = items[i].id;
  });
}

/**
 * A `useSyncExternalStore` subscription to the headings under `target`: it
 * anchors them as it starts and again on every change, then says so. The ref
 * is read when React subscribes — after the page has rendered — never while
 * rendering.
 */
function watcher(target, selector) {
  return (notify) => {
    const root = target?.current;
    if (!root || typeof MutationObserver === "undefined") return () => {};
    anchor(root, selector);
    const watch = new MutationObserver(() => {
      anchor(root, selector);
      notify();
    });
    watch.observe(root, { childList: true, subtree: true, characterData: true });
    return () => watch.disconnect();
  };
}

/** How far down the window a heading has to come to make its section current. */
const LINE = 0.3;

export function OnThisPage({ of: target, selector = "h2", label = "On this page", className }) {
  // The headings, watched. Anchoring happens where a side effect belongs — in
  // the subscription, as the page arrives and whenever it changes — and the
  // snapshot is only ever read.
  const subscribe = useMemo(() => watcher(target, selector), [target, selector]);
  const snapshot = useSyncExternalStore(
    subscribe,
    () => JSON.stringify(readHeadings(target?.current, selector)),
    () => "[]",
  );
  const items = useMemo(() => JSON.parse(snapshot), [snapshot]);

  const current = useCurrent(items);
  const name = useId();

  if (items.length < 2) return null;
  return (
    <nav className={cx("otp", className)} aria-labelledby={name}>
      <span className="label" id={name}>
        {label}
      </span>
      <ol>
        {items.map((item) => (
          <li key={item.id}>
            <a href={`#${item.id}`} aria-current={item.id === current ? "true" : undefined}>
              {item.text}
            </a>
          </li>
        ))}
      </ol>
    </nav>
  );
}

/**
 * The section being read: the last heading above the line a third of the way
 * down the window. An `IntersectionObserver` says when any heading crosses
 * that line (or the top), and the answer is worked out afresh each time, so
 * scrolling either way, or jumping, lands on the right one.
 */
function useCurrent(items) {
  const [current, setCurrent] = useState(null);
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined" || items.length === 0) return undefined;
    const heads = items.map((i) => document.getElementById(i.id)).filter(Boolean);
    const pick = () => {
      const line = window.innerHeight * LINE;
      let now = null;
      for (const h of heads) if (h.getBoundingClientRect().top <= line) now = h.id;
      setCurrent(now);
    };
    const watch = new IntersectionObserver(pick, {
      rootMargin: `0px 0px -${Math.round((1 - LINE) * 100)}% 0px`,
    });
    heads.forEach((h) => watch.observe(h));
    return () => watch.disconnect();
  }, [items]);
  return current;
}
