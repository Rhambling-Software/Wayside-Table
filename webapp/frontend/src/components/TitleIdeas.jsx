/**
 * TitleIdeas — the session form's title suggestions, in the kit (CAMP-3:
 * `CA-125`–`CA-128`, `SE-012`; #729, lane 3).
 *
 * They are chips because they are disposable — a dropdown implies one of them
 * is correct. Each carries a line about what it would be, on hover and on
 * focus, so a title is not picked blind; picking one fills the title in, and
 * the description too when that is still empty (the caller decides, because
 * only it knows whether the description is empty).
 *
 * The drawing gives the four states different shapes, and the differences are
 * the point:
 *
 * - **Asking for new ones** keeps the chips and says "Requesting…" on the
 *   button: nothing has changed yet.
 * - **Being generated** drops them. The ask landed, the set is being replaced,
 *   and the line says to come back — there is no timer, because generation is
 *   a background job and a poll would be a fragile guess at how long it takes.
 * - **Asking failed** keeps them, and says so underneath: *these are still the
 *   ideas you had*. That sentence is the whole reason the two failure shapes
 *   are drawn apart.
 * - **The LLM is not answering** — the *read* failed, which is not "no ideas
 *   yet" (#377) — is the shared failure pattern: what happened, and a way to
 *   try again.
 *
 * This is not `components/TitleSuggestions.jsx`, which is the same feature in
 * the old pages' Tailwind and is still what `CampaignDetail` draws (the old
 * session page drew it too, until lane 4 deleted it). The two meet when lane 6
 * finishes with that page (the build plan sends `TitleSuggestions` to lane 6,
 * `IS-342`); until then a kit-classed component inside a Tailwind page would
 * draw as neither.
 */

import { Fragment, useCallback, useEffect, useId, useState } from "react";
import {
  Button,
  ChipButton,
  Icon,
  useAsync,
} from "../ui/index.js";
import {
  fetchSessionTitleSuggestions,
  regenerateSessionTitleSuggestions,
} from "../api/campaigns.js";
import "./TitleIdeas.css";

/** Where they come from. No session number: the product has none (#760). */
export const IDEAS_HINT = "From the last session’s recap. Pick one to use it.";

export default function TitleIdeas({ campaignId, isGm, onSelect }) {
  const auto = useId();
  const [ideas, setIdeas] = useState([]);
  const [shown, setShown] = useState(null);
  /* "The ask landed and the set is being rewritten" — not the same state as
     "the ask is in flight", which is `ask.busy`. */
  const [rewriting, setRewriting] = useState(false);

  const read = useAsync(async (id) => {
    const data = await fetchSessionTitleSuggestions(id);
    const list = Array.isArray(data?.suggestions) ? data.suggestions : [];
    setIdeas(list);
    return list;
  });

  const ask = useAsync(async (id) => {
    await regenerateSessionTitleSuggestions(id);
    setRewriting(true);
  });

  const { run: runRead } = read;
  useEffect(() => {
    if (campaignId) runRead(campaignId);
  }, [campaignId, runRead]);

  const refresh = useCallback(() => {
    setRewriting(false);
    setShown(null);
    runRead(campaignId);
  }, [campaignId, runRead]);

  /* A read that failed is not a campaign with no ideas: the first says so and
     offers the retry, the second draws nothing at all for someone who cannot
     ask for any. */
  if (read.failed) {
    return (
      <p className="form__hint qb-ideas__said">
        <Icon name="warning" /> Couldn’t fetch title ideas.{" "}
        <button type="button" className="linkish" onClick={read.retry}>
          Try again
        </button>
      </p>
    );
  }

  if (rewriting) {
    return (
      <p className="form__hint qb-ideas__said">
        Generating… check back in a moment.{" "}
        <button type="button" className="linkish" onClick={refresh}>
          Refresh
        </button>
      </p>
    );
  }

  if (ideas.length === 0 && !isGm) return null;
  if (ideas.length === 0 && read.status !== "done") return null;

  const tip = shown == null ? null : ideas[shown];

  return (
    <div className="qb-ideas">
      <div className="row-wrap qb-ideas__row">
        {ideas.map((idea, i) => (
          <Fragment key={`${idea.title}-${i}`}>
            <ChipButton
              aria-describedby={idea.description ? `${auto}${i}` : undefined}
              onMouseEnter={() => setShown(i)}
              onMouseLeave={() => setShown((was) => (was === i ? null : was))}
              onFocus={() => setShown(i)}
              onBlur={() => setShown((was) => (was === i ? null : was))}
              onClick={() => onSelect?.(idea.title, idea.description ?? "")}
            >
              {idea.title}
            </ChipButton>
            {/* The same sentence the bubble shows, always in the accessibility
                tree, so it is read when focus lands rather than depending on a
                hover nobody has on a phone. */}
            {idea.description && (
              <span className="sr-only" id={`${auto}${i}`}>
                {idea.description}
              </span>
            )}
          </Fragment>
        ))}
        {isGm && (
          <Button variant="ghost" size="sm" busy={ask.busy} onClick={() => ask.run(campaignId)}>
            {ask.busy ? "Requesting…" : "↻ Regenerate"}
          </Button>
        )}
      </div>

      {tip?.description && (
        <div className="tipbub" aria-hidden="true">
          <b>{tip.title}</b> — {tip.description}
        </div>
      )}

      {ask.failed ? (
        <p className="form__err qb-ideas__said">
          <Icon name="warning" /> The model did not answer, so these are still the ideas you
          had.
        </p>
      ) : (
        ideas.length > 0 && <p className="form__hint qb-ideas__said">{IDEAS_HINT}</p>
      )}
    </div>
  );
}
