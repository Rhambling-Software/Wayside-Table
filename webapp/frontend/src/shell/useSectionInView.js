/**
 * Which section of a long page is in view, for the Contents' sub-list (D21).
 *
 * A page with sections lists them under its own entry, and the one being read
 * says so with `aria-current="location"` — "location" rather than "page",
 * because it is a place *within* the page you are already on. Working out
 * which one that is is the shell's job, not the page's: the Contents is the
 * thing that has to say it, and a page pushing its scroll position up into the
 * frame would be a second mechanism doing what an observer does in eight lines.
 *
 * Three answers, in order:
 *
 * 1. The topmost section currently intersecting the viewport, from an
 *    `IntersectionObserver`.
 * 2. The address's own fragment, when it names one of the sections — which is
 *    how a link into a section (`/profile#notifications`) is right immediately
 *    rather than after the scroll settles, and what jsdom gets, since it
 *    implements no observer.
 * 3. The first section, because a page scrolled to the top is being read at
 *    the top.
 *
 * The ids are the shell's copy of the page's (`useContents.js`'s
 * `PROFILE_SUB`), not an import from the page: the frame is on every screen
 * and must not pull a lazily-loaded page's chunk in to know what to call its
 * sections.
 */

import { useEffect, useState } from "react";

export function useSectionInView(ids, hash = "") {
  const key = ids.join(",");
  // Carried with the list it was observed against, rather than cleared when
  // the list changes: clearing would be a setState in the effect's body, and
  // a stale answer is already distinguishable from a fresh one by its key.
  const [seen, setSeen] = useState({ key: "", id: null });

  useEffect(() => {
    const names = key ? key.split(",") : [];
    if (!names.length) return undefined;
    if (typeof IntersectionObserver === "undefined") return undefined;

    const visible = new Set();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target.id);
          else visible.delete(entry.target.id);
        }
        // The topmost of whatever is on screen, in the page's own order: a tall
        // section and a short one below it are both "in view", and the one
        // being read is the one you came to first.
        setSeen({ key, id: names.find((id) => visible.has(id)) ?? null });
      },
      // The band a section has to be in to count as the one being read: the
      // top three-fifths, so a section still scrolling up out of view stops
      // claiming the highlight before its successor's heading arrives.
      { rootMargin: "0px 0px -40% 0px", threshold: 0 },
    );

    const elements = names
      .map((id) => document.getElementById(id))
      .filter(Boolean);
    elements.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
    // `key` rather than `ids`: a caller building the array inline would
    // otherwise re-observe on every render.
  }, [key]);

  const names = key ? key.split(",") : [];
  if (seen.key === key && seen.id) return seen.id;
  const fragment = hash.replace(/^#/, "");
  if (fragment && names.includes(fragment)) return fragment;
  return names[0] ?? null;
}
