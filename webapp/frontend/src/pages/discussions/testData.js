/* The shared fiction for lane 7's tests: Dana runs The Amberwake Accord;
   Priya (Ossian Vale), Marcus (Wren Halloway), Tomás (Bastian Crowe) and Ines
   (Nix Tallow) play in it. Invented, like everything in the drawing. */

export const CAMPAIGN = "c1";
export const DANA = { user_id: "u-dana", name: "Dana" };
export const PRIYA = { user_id: "u-priya", name: "Priya" };
export const GMS = [DANA];

export const author = (who, over = {}) => ({
  user_id: who.user_id,
  name: who.name,
  pronouns: who === DANA ? "she/her" : "she/they",
  character: who === DANA ? null : { name: "Ossian Vale", pronouns: "he/him" },
  is_gm: who === DANA,
  ...over,
});

export const MEMBERS = [
  { user_id: "u-dana", display_name: "Dana", role: "gm", characters: [] },
  {
    user_id: "u-priya",
    display_name: "Priya",
    role: "player",
    characters: [{ id: "ch-ossian", name: "Ossian Vale", is_active: true }],
  },
  {
    user_id: "u-marcus",
    display_name: "Marcus",
    role: "player",
    characters: [{ id: "ch-wren", name: "Wren Halloway", is_active: true }],
  },
  {
    user_id: "u-tomas",
    display_name: "Tomás",
    role: "player",
    characters: [{ id: "ch-bastian", name: "Bastian Crowe", is_active: true }],
  },
];

export const TABLE = { kind: "table", user: null, people: [], by: "players", gms: GMS };
export const MINE = { kind: "mine", user: PRIYA, people: [], by: "players", gms: GMS };

export function row(over = {}) {
  return {
    id: "t1",
    kind: "question",
    state: "open",
    title: "Did anyone actually keep the brass split-key?",
    started_by: author({ user_id: "u-marcus", name: "Marcus" }),
    started_by_you: false,
    created_at: "2026-09-26T09:00:00Z",
    last_post_at: "2026-09-26T09:20:00Z",
    reply_count: 2,
    about: null,
    audience: TABLE,
    following: false,
    locked: null,
    unread: 0,
    ...over,
  };
}

export function post(over = {}) {
  return {
    id: "p1",
    author: author(PRIYA),
    body: "Ossian has it, I think.",
    created_at: "2026-09-26T09:10:00Z",
    is_opening: false,
    is_answer: false,
    audience: null,
    hidden: null,
    edited: null,
    canon: null,
    can_edit: false,
    is_new: false,
    ...over,
  };
}

export function thread(over = {}) {
  const { posts, ...rest } = over;
  return {
    ...row(),
    campaign_id: CAMPAIGN,
    answer_post_id: null,
    verdict: null,
    seen_by: [],
    you_are_gm: false,
    read_through: null,
    posts: posts ?? [
      post({
        id: "p0",
        author: author({ user_id: "u-marcus", name: "Marcus" }, { character: { name: "Wren Halloway" } }),
        body: "Wren remembers Bastian picking it up in the Drowned Halls.",
        is_opening: true,
        created_at: "2026-09-26T09:00:00Z",
      }),
      post({ id: "p1" }),
      post({
        id: "p2",
        author: author(DANA),
        body: "It went into the river with the bridge.",
        created_at: "2026-09-26T09:20:00Z",
      }),
    ],
    ...rest,
  };
}
