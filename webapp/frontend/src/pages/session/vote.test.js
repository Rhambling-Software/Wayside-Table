/**
 * Reading a vote (SESS-1, #730): who is asked, the scores, and which times
 * are ahead.
 */

import { readVote } from "./vote.js";
import { MEMBERS, VOTES, votesFrom, voteSession } from "./testData.js";

const read = (o = {}) =>
  readVote({ session: voteSession(), members: MEMBERS, votes: VOTES, me: "u-priya", ...o });

it("asks the players and not the GM, and counts who has answered", () => {
  const v = read();
  expect(v.asked).toBe(5);
  expect(v.answered).toBe(4);
  expect(v.people.map((p) => p.user_id)).not.toContain("u-dana");
});

it("puts the reader's own row first", () => {
  expect(read({ me: "u-ines" }).people[0].user_id).toBe("u-ines");
});

it("scores two for a yes and one for a maybe, and stars the top", () => {
  const v = read();
  expect(v.scores.get("t-mon")).toBe(7);
  expect(v.scores.get("t-sat")).toBe(3);
  expect([...v.ahead]).toEqual(["t-mon"]);
  expect(v.leader.id).toBe("t-mon");
});

it("stars every time tied for the top, and names the earliest to confirm", () => {
  const v = read({
    votes: votesFrom({
      "t-mon": { "u-priya": "yes" },
      "t-tue": { "u-priya": "yes" },
      "t-wed": { "u-priya": "maybe" },
    }),
  });
  expect([...v.ahead]).toEqual(["t-mon", "t-tue"]);
  expect(v.leader.id).toBe("t-mon");
});

it("stars nothing while every answer is a no", () => {
  const v = read({ votes: votesFrom({ "t-mon": { "u-priya": "no" }, "t-tue": { "u-marcus": "no" } }) });
  expect(v.ahead.size).toBe(0);
  expect(v.leader).toBeNull();
});

it("shows a GM who voted anyway, so the score is the sum of what is drawn", () => {
  const v = read({ votes: votesFrom({ "t-mon": { "u-dana": "yes" } }) });
  expect(v.people.map((p) => p.user_id)).toContain("u-dana");
  expect(v.scores.get("t-mon")).toBe(2);
  // …and still does not count them as somebody who was asked.
  expect(v.answered).toBe(0);
});

it("counts no vote from somebody no longer in the campaign", () => {
  const v = read({ votes: votesFrom({ "t-mon": { "u-gone": "yes" } }) });
  expect(v.scores.get("t-mon")).toBe(0);
});
