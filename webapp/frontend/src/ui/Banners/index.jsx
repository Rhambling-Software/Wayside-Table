/**
 * Banners — the stack at the top of a campaign (SH-8): one at a time, worst
 * first, the rest folded behind a line that names them.
 *
 *   <Banners items={[
 *     { id: "archived", kind: "quiet", title: "This campaign is archived",
 *       name: "this campaign is archived", desc: "…", actions: <Button …/> },
 *     { id: "nogm", kind: "warn", title: "This campaign has no GM", … },
 *   ]} />
 *
 * Five conditions can independently apply to one campaign at once — no GM, an
 * offer to you, an offer from you, Discord not delivering, the campaign
 * archived — and the ledger never settled how they stack. This is the answer,
 * and the reason is that five stacked banners is a wall between a person and
 * their campaign.
 *
 * Worst first is ranked by what it costs you to miss it, which is what `kind`
 * already says: `live` (something is happening now) > `warn` (something is
 * broken or read-only) > `gm` (a decision addressed to you) > `quiet` (a
 * standing fact). Ties keep the order they were given in, so a caller can
 * decide between two warnings itself.
 *
 * An item may also carry its own `rank` (lower is worse), which is how a
 * condition outranks its own kind. The kit puts an archived campaign first of
 * all — the page is read-only and you need to know why — while drawing it as a
 * quiet banner, and a component that only sees kinds cannot know that.
 *
 * The fold **names** what is behind it rather than counting it: "Also: nobody
 * is GM; Discord is not receiving notices" is a sentence someone can act on,
 * where "2 more notices" is a thing to dismiss. An item may carry a short
 * `name` for that line; otherwise its title is used.
 */

import { useState } from "react";
import { cx } from "../cx.js";
import { Banner } from "../Banner/index.jsx";
import "./Banners.css";

const RANK = { live: 1, warn: 2, gm: 3, quiet: 4 };
const rankOf = (b) => b.rank ?? RANK[b.kind] ?? 9;

export function Banners({ items = [], className, ...rest }) {
  const [open, setOpen] = useState(false);
  if (!items.length) return null;

  // Array#sort is stable, so equal ranks keep the order they arrived in.
  const sorted = [...items].sort((a, b) => rankOf(a) - rankOf(b));
  const folded = sorted.slice(1);
  const shown = open ? sorted : sorted.slice(0, 1);

  return (
    <div className={cx("banners", className)} {...rest}>
      {shown.map((b) => (
        <Banner key={b.id} kind={b.kind} icon={b.icon} title={b.title} actions={b.actions}>
          {b.children ?? b.desc}
        </Banner>
      ))}
      {folded.length > 0 && (
        <button
          type="button"
          className="banner__more"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          {open
            ? `Fold the other ${folded.length} back`
            : `Also: ${folded.map((b) => b.name ?? b.title).join("; ")}`}
        </button>
      )}
    </div>
  );
}
