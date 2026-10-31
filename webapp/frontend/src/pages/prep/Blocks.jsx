/**
 * What a sheet keeps, one block each (D39): an item put into it — under
 * Generated, Rules & bestiary or Wiki (P10) — and a pin carried onto it from
 * an earlier sheet.
 *
 * A block renders from its snapshot, the source as a shelf card keeps it, so
 * a run that has been swept or an article that has gone still reads as its
 * last words. The words for what a block *is* are Table mode's
 * (`cardKinds.js`): "Creature 3", "Place", "NPC".
 */

import { Button, Icon, cx } from "../../ui/index.js";
import { kindOf, statsOf, textOf, titleOf } from "../table/cardKinds.js";
import { AddToShelf } from "./AddToShelf.jsx";
import { carriedFrom, madeAt, pinLine, toolName } from "./prepText.js";

const str = (v) => (Array.isArray(v) ? v.join(", ") : v == null ? "" : String(v).trim());
const humanKey = (key) => {
  const s = String(key).replace(/_/g, " ");
  return s.length <= 3 ? s.toUpperCase() : s.charAt(0).toUpperCase() + s.slice(1);
};

/** A stat block as one mono line of pairs, as the drawing sets it. */
function StatLine({ source }) {
  const rows = statsOf(source);
  if (!rows.length) return null;
  return (
    <div className="statline" aria-label="Stats">
      {rows.map(([k, v]) => (
        <span key={k}>
          {humanKey(k)} {str(v)}
        </span>
      ))}
    </div>
  );
}

export const OnTheShelf = () => (
  <span className="ins__state">
    <Icon name="good" /> On the shelf
  </span>
);

export function Block({ label, src, title, text, href, routed, extra, actions, carried = false }) {
  const lines = Boolean(text && text.includes("\n"));
  return (
    <div className={cx("ins", carried && "ins--carried")}>
      <div className="ins__head">
        <span className="label">{label}</span>
        {src && <span className="ins__src">{src}</span>}
      </div>
      {/* A tool's output of several lines starts under its title, not
          after a dash on the title's line. */}
      <div className={cx("ins__out", lines && "ins__out--lines")}>
        {title &&
          (href ? (
            <a className="ins__title" {...routed(href)}>
              {title}
            </a>
          ) : (
            <b>{title}</b>
          ))}
        {title && text && !lines ? " — " : null}
        {text}
      </div>
      {extra}
      {actions && <div className="ins__actions">{actions}</div>}
    </div>
  );
}

/** What a block is called, by where it sits. */
function labelOf(item) {
  if (item.section === "generated") {
    return item.kind === "note" ? "Note" : toolName(item.snapshot?.tool_id);
  }
  return kindOf(item);
}

/**
 * An item kept in this sheet: Pin (which is carry forward, D39), Add to shelf
 * or "On the shelf", and Remove.
 */
export function ItemBlock({ item, session, campaignId, scenes, busy, routed, on }) {
  const title = titleOf(item);
  const name = title || labelOf(item);
  const pinned = Boolean(item.pin?.pinned);
  const pinWords = pinLine(item.pin, session);
  const src =
    item.section === "rules" ? (
      <>
        {pinWords && <span className="ins__state">{pinWords}</span>}
        {pinWords && " · "}
        {/* The pack, its swatch saying whose (the campaign's own, or the
            instance's), and "GM only" in words where the record is. A record
            put in before the snapshot carried these has the name alone. */}
        {item.snapshot?.source && (
          <span className={cx("pack", item.snapshot.scope && `pack--${item.snapshot.scope}`)}>
            {item.snapshot.source}
            {item.snapshot.gm ? " · GMs only" : ""}
          </span>
        )}
      </>
    ) : (
      <>
        {pinWords && <span className="ins__state">{pinWords}</span>}
        {pinWords && " · "}
        {item.section === "wiki" ? "From the wiki" : madeAt(item.created_at)}
      </>
    );
  const href =
    item.section === "wiki" && item.lore_entry_id
      ? `/campaigns/${campaignId}/wiki/${item.lore_entry_id}`
      : null;

  return (
    <Block
      label={labelOf(item)}
      src={src}
      title={title}
      text={textOf(item)}
      href={href}
      routed={routed}
      extra={item.section === "generated" ? null : <StatLine source={item} />}
      actions={
        <>
          <Button
            size="sm"
            aria-pressed={pinned}
            busy={busy === `pin:${item.id}`}
            onClick={() => (pinned ? on.unpin(item, name) : on.pin(item))}
          >
            {pinned ? "Pinned" : "Pin"}
          </Button>
          {item.on_shelf ? (
            <OnTheShelf />
          ) : (
            <AddToShelf
              what={name}
              scenes={scenes}
              busy={busy === `shelf:${item.id}`}
              onAdd={(sceneId) => on.shelve(item, sceneId)}
              onNewScene={on.newScene}
            />
          )}
          <Button
            size="sm"
            variant="ghost"
            busy={busy === `remove:${item.id}`}
            aria-label={`Remove: ${name}`}
            onClick={() => on.remove(item, name)}
          >
            Remove
          </Button>
        </>
      }
    />
  );
}

/**
 * A pin riding onto this sheet from an earlier one (IS-333 to IS-335).
 *
 * Its buttons are the pin's, at this sheet: Pinned (pressed) ends it here;
 * Pin again reopens one that was ended here. A pin that ended on a later
 * sheet is a record of what this sheet carried, and has none — "Carried from
 * Session 8 · pinned until Session 11".
 */
export function CarriedBlock({ pin, session, scenes, busy, routed, on }) {
  const title = titleOf(pin);
  const name = title || kindOf(pin);
  const endedHere = !pin.pinned && pin.end?.session_id === session.id;
  const live = pin.pinned || endedHere;
  return (
    <Block
      carried
      label={kindOf(pin)}
      src={carriedFrom(pin)}
      title={title}
      text={textOf(pin)}
      routed={routed}
      extra={<StatLine source={pin} />}
      actions={
        live ? (
          <>
            {pin.pinned ? (
              <Button
                size="sm"
                aria-pressed="true"
                busy={busy === `unpin:${pin.pin_id}`}
                onClick={() => on.unpin(pin, name)}
              >
                Pinned
              </Button>
            ) : (
              <Button size="sm" busy={busy === `again:${pin.pin_id}`} onClick={() => on.pinAgain(pin)}>
                Pin again
              </Button>
            )}
            {pin.on_shelf ? (
              <OnTheShelf />
            ) : (
              <AddToShelf
                what={name}
                scenes={scenes}
                busy={busy === `shelf:${pin.pin_id}`}
                onAdd={(sceneId) => on.shelve(pin, sceneId)}
                onNewScene={on.newScene}
              />
            )}
          </>
        ) : null
      }
    />
  );
}
