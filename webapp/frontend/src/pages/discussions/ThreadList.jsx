/**
 * The list of threads — the board's (CAMP-19) and each Talk tab's (WIKI-4,
 * SESS-6), which are the same rows (the drawing's `threadRow`).
 *
 * A row: the kind as a chip and a word, the title as the link, then who
 * started it, when, how many replies, and what it is about. Who can see it is
 * said only when that is narrower than the party — a pill in the GM tint — so
 * the ordinary row stays quiet. A row with posts this reader has not read is
 * bold and says how many ("2 new"), in words as well as weight.
 */

import { AudiencePill, Chip, Icon, isNarrow } from "../../ui/index.js";
import { useMinute } from "../../utils/when.js";
import { ABOUT_ICON, agoText, authorName, replies, threadHref, typeChip } from "./talk.js";

export function ThreadRow({ thread, campaignId, me, routed, hideAbout = false, now }) {
  const chip = typeChip(thread);
  const fresh = thread.unread > 0;
  const who = thread.started_by_you ? "You" : authorName(thread.started_by);
  const about = !hideAbout && thread.about;
  return (
    <li className={fresh ? "trow trow--new" : "trow"}>
      <div className="trow__main">
        <div className="trow__top">
          <Chip kind={chip.kind} icon={chip.icon}>
            {chip.label}
          </Chip>
          <a className="trow__title" {...routed(threadHref(campaignId, thread.id))}>
            {thread.title}
          </a>
        </div>
        <div className="trow__meta">
          {who} · {agoText(thread.created_at, now)} · {replies(thread.reply_count)}
          {about && (
            <>
              {" · "}
              <span className="trow__on">
                <Icon name={ABOUT_ICON[about.kind]} />
                {about.label}
              </span>
            </>
          )}
          {thread.locked && <span className="sr-only"> · locked</span>}
        </div>
      </div>
      {(isNarrow(thread.audience?.kind) || fresh) && (
        <div className="trow__side">
          {isNarrow(thread.audience?.kind) && <AudiencePill audience={thread.audience} me={me} />}
          {fresh && <span className="trow__new">{thread.unread} new</span>}
        </div>
      )}
    </li>
  );
}

export function ThreadList({ threads, campaignId, me, routed, hideAbout = false }) {
  const now = useMinute();
  return (
    <ul className="tlist">
      {threads.map((t) => (
        <ThreadRow
          key={t.id}
          thread={t}
          campaignId={campaignId}
          me={me}
          routed={routed}
          hideAbout={hideAbout}
          now={now}
        />
      ))}
    </ul>
  );
}
