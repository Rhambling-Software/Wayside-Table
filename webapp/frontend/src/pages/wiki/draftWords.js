/**
 * What each kind of draft is called, what its heading says, the one line
 * under it, and what its Approve does (WIKI-9, WK-158 and WK-179, lane 8
 * PR P4) — the drawing's `KINDS` (6c:590-604), in one place.
 *
 * The words have to match what `draft_service.approve_draft` actually does:
 *
 *   rephrase / promote   the text is replaced (every block the table can't
 *                        read goes back where it was: the draft never held one)
 *   merge (a proposal)   the text is replaced by the merged one; the proposal goes
 *   merge (two pages)    IS-060: also moves the other page's links, aliases,
 *                        relationships and threads here, and trashes it
 *   expand_backstory     the text comes back whole with a section added
 *   generate_statblock   stat rows (or a stat block) are added; the text is not
 *   convert_stats        a stat block is written; the text is not touched
 *   suggestion           a player's edit, merged in **as theirs** (IS-054)
 *
 * `source_proposal_id` wins over `mode` because merge drafts made before
 * #130 defaulted their mode to "rephrase" (the worker makes the same
 * fallback).
 */

export function draftKind(draft) {
  if (!draft) return "rephrase";
  if (draft.mode === "suggestion" || draft.suggested_by) return "suggestion";
  if (draft.source_proposal_id) return "merge";
  const known = ["rephrase", "merge", "expand_backstory", "generate_statblock", "convert_stats", "promote"];
  return known.includes(draft.mode) ? draft.mode : "rephrase";
}

/**
 * `{label, heading, line, approve}` for a draft of `title`.
 *
 *   system    the campaign's game system, for the stat drafts ("Pathfinder 2e")
 *   session   the session number an update came from, when known
 *   other     a page merge's other page title (IS-060), when it is one
 *   who       who suggested it, for a suggestion
 */
export function draftWords(kind, { title, system, session, other, who } = {}) {
  const name = who || "A player";
  switch (kind) {
    case "suggestion":
      return {
        label: `${name} suggests`,
        heading: `${name}’s change to ${title}`,
        line: `The page as ${name} reads it, and what ${name} would change. Nothing ${name} can’t see is touched.`,
        approve: "Put it in the page",
      };
    case "merge":
      if (other) {
        return {
          label: "Merging 2 pages",
          heading: `${other}, merged into ${title}`,
          line: `The 2 pages’ text, merged. Approving moves ${other}’s links, other names and relationships here, and puts ${other} in Deleted articles.`,
          approve: "Merge the pages",
        };
      }
      return {
        label: "An update to merge",
        heading: `${title}, with ${session ? `Session ${session}’s` : "a session’s"} update`,
        line: "What the recording heard, merged into the page as it stands. Suggested wiki updates sent it here rather than changing the page itself.",
        approve: "Replace the page with the merged one",
      };
    case "expand_backstory":
      return {
        label: "A backstory",
        heading: `A backstory for ${title}`,
        line: "Drafted from what the wiki and the sessions already say. It is added to the page, under its own heading.",
        approve: "Add it to the page",
      };
    case "generate_statblock":
      return {
        label: "A stat block",
        heading: `A stat block for ${title}`,
        line: `${system ? `${system} stats` : "Stats"} that fit what the page says. Wayside Table doesn’t rewrite the text.`,
        approve: "Save the stat block",
      };
    case "convert_stats":
      return {
        label: "Converting the stats",
        heading: `${title}, in ${system || "the campaign’s game system"}`,
        line: "The stats in the text, read into the campaign’s game system. Wayside Table doesn’t touch the text itself.",
        approve: "Save the converted stats",
      };
    case "promote":
      return {
        label: "From the table",
        heading: `${title}, from the shelf`,
        line: "A card from the shelf, tidied into a page of its own.",
        approve: "Make it a page",
      };
    default:
      return {
        label: "Rephrase",
        heading: `${title}, rephrased`,
        line: "The page in plainer words. The GM blocks were never sent; they stay where they are.",
        approve: "Replace the page with this",
      };
  }
}

/** How sure a convert-stats mapping is (#145), in the drawing's words. */
export function sureWord(confidence) {
  if (confidence === "high") return "sure";
  if (confidence === "medium") return "fairly sure";
  if (confidence === "low") return "guessed";
  return confidence || "";
}

/**
 * The convert-stats tool reports a well-formed but empty mapping as a failure
 * (`convert_lore_entry_stats`: "did not contain any stats"). That is an
 * answer, not a failure (WK-165), so it is told apart here.
 */
export function nothingToConvert(draft) {
  return (
    draft?.status === "failed" &&
    typeof draft.last_error === "string" &&
    draft.last_error.includes("did not contain any stats")
  );
}
