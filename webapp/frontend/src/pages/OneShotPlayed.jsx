/**
 * This week, for a one-shot that has been played (#1529, D381).
 *
 * A one-shot with nothing scheduled used to fall back to "Nothing scheduled
 * yet" and the setup checklist, as if it had never started. Once a session has
 * been played, the page shows how it went instead: the premise (still first,
 * #1519), then the line of the night, the recap, every highlight, and who
 * played. With several sessions, each one in order, newest last, with its own
 * line of the night (Q291 (a)).
 *
 * Before the GM approves a session, its recap, line and highlights are held
 * back (they are drafts until then, D96), and the page says the recap is on
 * its way. Drawn in the prototype's lane 2, section `camp1-oneshot`; wording
 * approved as Wording Review part bm.
 */
import { Button, Chip, Icon } from "../ui/index.js";
import { countWord } from "../components/session/words.js";
import { sessionLabel } from "../vocabulary.js";

/** "Mon 15 Dec", in the reader's own zone (D17). */
export const playedDay = (iso) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }) : null;

/** A quote has a speaker; a moment has only when it happened. */
function Highlight({ h, best }) {
  if (h.kind === "moment" || !h.speaker) {
    return (
      <p className={`moment${best ? " quote--best" : ""}`}>
        {h.text}
        {h.timestamp_ref && <span className="moment__t">at {h.timestamp_ref}</span>}
      </p>
    );
  }
  return (
    <blockquote className={`quote${best ? " quote--best" : ""}`}>
      “{h.text}”<cite>{h.speaker}</cite>
    </blockquote>
  );
}

function Waiting({ isGm, gmName, session, routed }) {
  if (isGm) {
    return (
      <>
        {session.has_summary && <p>Quest Board has transcribed the recording, and the summary is ready for you.</p>}
        <Button variant="primary" size="sm" className="qb-week__after" {...routed(`/sessions/${session.session_id}`)}>
          <Icon name="suggestions" />
          Review the session
        </Button>
      </>
    );
  }
  return (
    <p className="muted">
      The recap isn’t ready yet.{gmName ? ` ${gmName} is reviewing it.` : ""}
    </p>
  );
}

/**
 * @param {object} props
 * @param {{sessions: object[], played_by: string[]|null}} props.one  The endpoint's `one_shot`.
 * @param {object[]} props.roster  The endpoint's roster: who is at this table.
 * @param {object} props.campaign
 * @param {string|null} props.gmName
 * @param {boolean} props.isGm
 * @param {Function} props.routed
 */
export default function OneShotPlayed({ one, roster, campaign, gmName, isGm, routed }) {
  const sessions = one.sessions;
  const multi = sessions.length > 1;
  const first = sessions[0];
  const last = sessions[sessions.length - 1];
  const players = roster.filter(
    (r) => r.role === "player" && (one.played_by == null || one.played_by.includes(r.user_id)),
  );
  const when = multi
    ? `over ${sessions.length} sessions, ${playedDay(first.played_at)} to ${playedDay(last.played_at)}`
    : playedDay(last.played_at);
  const lines = sessions.filter((s) => s.line_of_the_night);
  const highlights = sessions.flatMap((s) => s.highlights);

  return (
    <>
      <span className="label">The one-shot</span>
      <h1>{campaign.name}</h1>
      <div className="doc__meta">
        <Chip icon="good">Played</Chip>
        {when && <span>{when}</span>}
        {players.length > 0 && (
          <>
            <span aria-hidden="true">·</span>
            <span>{players.length} at the table</span>
          </>
        )}
      </div>
      {campaign.description && (
        <section className="sec sec--first qb-week__premise">
          <div className="about">
            <span className="label">
              <Icon name="campaigns" /> About the one-shot
            </span>
            <p className="about__d">{campaign.description}</p>
          </div>
        </section>
      )}
      <div className="doc__grid qb-week__oneshot">
        <div>
          {lines.length > 0 && (
            <section className="sec">
              <h2>
                <Icon name="highlights" /> {multi ? "Lines of the night" : "Line of the night"}
              </h2>
              {lines.map((s) => (
                <div key={s.session_id}>
                  {multi && <span className="label">{sessionLabel(s)}</span>}
                  <Highlight h={s.line_of_the_night} best />
                </div>
              ))}
            </section>
          )}
          <section className="sec">
            <h2>
              <Icon name="recap" /> How it went
            </h2>
            {multi ? (
              <ol className="list">
                {sessions.map((s) => (
                  <li key={s.session_id}>
                    <div className="list__main">
                      <div className="list__title">
                        {s.number != null && s.title ? `${sessionLabel(s)} · ${s.title}` : sessionLabel(s)}
                      </div>
                      <div className="list__sub">
                        {s.approved ? (
                          s.recap_line || <span className="faint">No recap yet.</span>
                        ) : (
                          <Waiting isGm={isGm} gmName={gmName} session={s} routed={routed} />
                        )}
                      </div>
                    </div>
                    {s.approved && (
                      <Button variant="ghost" size="sm" {...routed(`/sessions/${s.session_id}`)}>
                        <Icon name="recap" />
                        Read the recap
                      </Button>
                    )}
                  </li>
                ))}
              </ol>
            ) : last.approved ? (
              <>
                <p className="camp__last">{last.recap_line || <span className="faint">No recap yet.</span>}</p>
                <Button variant="ghost" size="sm" className="qb-week__after" {...routed(`/sessions/${last.session_id}`)}>
                  <Icon name="recap" />
                  Read the recap
                </Button>
              </>
            ) : (
              <Waiting isGm={isGm} gmName={gmName} session={last} routed={routed} />
            )}
          </section>
          {highlights.length > 0 && (
            <section className="sec">
              <h2>
                <Icon name="highlights" /> Highlights
              </h2>
              {highlights.map((h, i) => (
                <Highlight key={i} h={h} />
              ))}
            </section>
          )}
        </div>
        <aside className="aside">
          {players.length > 0 && (
            <section className="sec sec--first">
              <h2>
                <Icon name="members" /> Who played
              </h2>
              <ul className="list">
                {players.map((p) => (
                  <li key={p.user_id}>
                    <div className="list__main">
                      <div className="list__title">{p.character_name || p.display_name}</div>
                      {p.character_name && <div className="list__sub">{p.display_name}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {isGm && (
            <section className="sec">
              <Button variant="ghost" size="sm" {...routed(`/campaigns/${campaign.id}/sessions/new`)}>
                <Icon name="add" />
                Run the one-shot again
              </Button>
            </section>
          )}
        </aside>
      </div>
    </>
  );
}
