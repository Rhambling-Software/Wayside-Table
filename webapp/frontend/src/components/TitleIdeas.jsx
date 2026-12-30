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
 * It replaced `components/TitleSuggestions.jsx`, the same feature in the old
 * pages' Tailwind, which went with the last of `CampaignDetail` (lane 8 PR
 * P5).
 */

import { Fragment, useCallback, useEffect, useId, useRef, useState } from "react";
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
import { useCampaignAi } from "../hooks/useCampaignAi.js";
import AiNeeds from "./AiNeeds.jsx";
import { whyNot } from "../utils/plainError.js";
import "./TitleIdeas.css";

/** Where they come from. No session number: the product has none (#760). */
export const IDEAS_HINT = "From the last session’s recap.";

export default function TitleIdeas({ campaignId, isGm, onSelect }) {
  const auto = useId();
  const ai = useCampaignAi(campaignId);
  const [ideas, setIdeas] = useState([]);
  const [shown, setShown] = useState(null);
  /* "The ask landed and the set is being rewritten" — not the same state as
     "the ask is in flight", which is `ask.busy`. */
  const [rewriting, setRewriting] = useState(false);
  /* "Try again", "Refresh" and "Regenerate" each leave the page when they are
     pressed, so the focus goes to the box around them, which stays (#1686).
     `kept` holds the box there while the answer is on its way. */
  const box = useRef(null);
  const [kept, setKept] = useState(false);

  const read = useAsync(async (id) => {
    const data = await fetchSessionTitleSuggestions(id);
    const list = Array.isArray(data?.suggestions) ? data.suggestions : [];
    setIdeas(list);
    return list;
  });

  const ask = useAsync(async (id) => {
    await regenerateSessionTitleSuggestions(id);
    if (box.current?.contains(document.activeElement)) box.current.focus();
    setRewriting(true);
  });

  const { run: runRead } = read;
  useEffect(() => {
    if (campaignId) runRead(campaignId);
  }, [campaignId, runRead]);

  const refresh = useCallback(() => {
    box.current?.focus();
    setKept(true);
    setRewriting(false);
    setShown(null);
    runRead(campaignId);
  }, [campaignId, runRead]);

  /* A read that failed is not a campaign with no ideas: the first says so and
     offers the retry, the second draws nothing at all for someone who cannot
     ask for any. */
  const quiet = !read.failed && !rewriting;
  if (!ai.on) return null;
  if (quiet && !kept && ideas.length === 0 && (!isGm || read.status !== "done")) return null;

  const said = read.failed
    ? "Wayside Table couldn’t fetch title ideas."
    : rewriting
      ? "Generating title ideas. Check back in a moment."
      : kept && read.busy
        ? "Loading title ideas…"
        : ask.failed
          ? `${whyNot(ask.error, "ask for title ideas")}${ideas.length > 0 ? " These are the earlier ideas." : ""}`
          : kept && read.status === "done" && ideas.length === 0
            ? "No title ideas yet."
            : "";
  const tip = shown == null ? null : ideas[shown];

  return (
    <div className="qb-ideas" role="group" aria-label="Title ideas" tabIndex={-1} ref={box}>
      {quiet && (ideas.length > 0 || (isGm && read.status === "done")) && (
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
          <Button variant="ghost" size="sm" busy={ask.busy} disabled={Boolean(ai.writing)} onClick={() => ask.run(campaignId)}>
            {ask.busy ? "Requesting…" : "↻ Regenerate title ideas"}
          </Button>
        )}
      </div>
      )}

      {quiet && tip?.description && (
        <div className="tipbub" aria-hidden="true">
          <b>{tip.title}</b>: {tip.description}
        </div>
      )}

      {/* One region for everything it can say, there before it says it. */}
      <p className={said ? `${quiet && ask.failed && !read.busy ? "form__err" : "form__hint"} qb-ideas__said` : "sr-only"}>
        {(read.failed || (quiet && ask.failed && !read.busy)) && <Icon name="warning" />}{" "}
        <span role="status">{said}</span>{" "}
        {(read.failed || rewriting) && (
          <button type="button" className="linkish" onClick={refresh}>
            {rewriting && !read.failed ? "Refresh" : "Try again"}
          </button>
        )}
      </p>
      {isGm && <AiNeeds reason={ai.writing} />}
      {quiet && !said && ideas.length > 0 && <p className="form__hint qb-ideas__said">{IDEAS_HINT}</p>}
    </div>
  );
}
