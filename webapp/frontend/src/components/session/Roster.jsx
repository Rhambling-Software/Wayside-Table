/**
 * Who is at the table, one row each (#730, lane 4; from This week, CAMP-1).
 *
 * The bold name is the *character* for a player and the *person* for whoever
 * runs the table, and the pronouns follow whichever noun is on the line — a
 * player's pronouns are not their character's (IS-231). Every answer is a word
 * beside its dot, never the colour alone (IS-295), and not answering is its
 * own word, "No answer", because silence is not a no.
 *
 * `end` replaces what a row says at its end, for a roster whose question is not
 * "are you in?" — a vote's is whether someone has answered at all. It returns
 * `undefined` to keep a row's usual answer, and `null` for nothing: the GM who
 * was not asked.
 */

import { List, ListRow, PersonDisc } from "../../ui/index.js";
import { answerOf, nameOf, pronounsOf, rosterOrder } from "./roster.js";
import "./session.css";

export function AnswerMark({ dot, word }) {
  return (
    <>
      <span className={`dot dot--${dot}`} aria-hidden="true" />
      {word}
    </>
  );
}

export default function Roster({ roster, end }) {
  const rows = rosterOrder(roster);
  return (
    <List>
      {rows.map((row, i) => {
        const a = answerOf(row);
        const gm = row.role === "gm";
        const custom = end ? end(row) : undefined;
        return (
          <ListRow
            key={row.user_id}
            leading={
              <PersonDisc
                initial={(nameOf(row) || "?").trim().charAt(0).toUpperCase()}
                gm={gm}
                off={!gm && (row.status === "no" || row.status == null)}
                pc={(i % 6) + 1}
              />
            }
            title={
              <span className="roster__char">
                {nameOf(row)}
                {pronounsOf(row) && <span className="mem__pron"> {pronounsOf(row)}</span>}
              </span>
            }
            sub={gm ? "runs the table" : row.character_name ? row.display_name : "no character yet"}
            end={custom !== undefined ? custom : <AnswerMark dot={a.dot} word={a.word} />}
          />
        );
      })}
    </List>
  );
}
