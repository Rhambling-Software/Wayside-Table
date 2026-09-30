# Writing content for the demo seed

Two kinds of file, both plain Markdown with a small front-matter block, both read and **strictly validated**
by the seed before it writes a single row. You do not need to read any code to write them; you need
`BIBLE.md` (the fiction, the fixed list of articles, who was at each session) and this page.

| What | Where | How many |
|---|---|---|
| A wiki article | `content/wiki/<slug>.md` | one per slug in `BIBLE.md` → "The wiki" (106) |
| A session script | `content/sessions/session-NN.md` | one per played session in `BIBLE.md` (21) |

**Check your file** before handing it in (from the repo root, with the backend test image):

```sh
docker run --rm -v "$PWD:/repo" -w /repo/webapp/backend qb-backend-test:latest \
  python -c "from demo import content; c = content.load(); print(len(c.articles), 'articles,', len(c.scripts), 'scripts, all valid')"
```

A problem is reported as `path:line: what is wrong`, and the seed refuses to run until it is fixed. A file that
does not exist yet is fine: the seed writes whatever is there and reports what is missing.

Hard rules for both kinds:

- **UTF-8.** Curly quotes and dashes are fine. (On Windows, do not round-trip a file through PowerShell 5.1
  `Get-Content`/`Set-Content`; it corrupts non-ASCII.)
- **Invented only.** No real people, real transcripts, real brands. Never the surname "Okafor".
- **Wiki links use exact titles from the list**: `[[Tidewatch Company]]`, `[[The sea wall]]`. To show different
  text: `[[The sea wall|the sea wall]]`. To point at a section: `[[Kettlebridge#The weighhouse|the weighhouse]]`.
  A title not in the list fails. Linking to an article nobody has written yet is fine.

---

## 1. A wiki article: `content/wiki/<slug>.md`

The file name is the slug. The front matter's `title` and `kind` must match the list exactly.

### Front matter

| Key | Required | What |
|---|---|---|
| `title` | yes | Exactly as in the list. |
| `kind` | yes | Exactly as in the list (`npc`, `settlement`, `artifact`, …). |
| `summary` | yes | One line, at most 300 characters. Shown in lists, cards and search. |
| `pronouns` | no | For people and deities. At most 40 characters. |
| `aliases` | no | Comma-separated other names: `Odile, Surveyor Odile`. |
| `sessions` | no | Comma-separated played session numbers the article appears in. The seed also adds every session whose paragraph in `BIBLE.md` lists this slug under **Wiki**. |

Anything else in the front matter is an error.

### Body, then optional sections

Everything after the front matter is the article body, in Markdown: paragraphs, `## Headings` of your own,
lists, `> quotes`, **bold**, *italic*. Aim for 150–400 words.

Six `##` headings are special. Each is optional, and anything under one of them is taken out of the body:

| Heading | Lines under it | Becomes |
|---|---|---|
| `## Sidebar` | `- <public, gm or private> \| Label \| Value` | The fact box. Label ≤ 80, value ≤ 300 characters. |
| `## Timeline` | `- <sN or -> \| <public, gm or private> \| Title \| details (optional)` | The article's timeline. `s13` = Session 13; `-` = no session (history). Title ≤ 120 characters. |
| `## Relationships` | `- label \| [[Target]] \| inverse label (optional)` | A link between two articles: "works for" / "employs". |
| `## Stats (gm)` or `## Stats (public)` | `- key: value` | A Pathfinder 2e stat block, `npc` and `creature` articles only. Keys: `creature_level`, `armor_class`, `hit_points`, `perception`, `speed`, `strength`, `dexterity`, `constitution`, `intelligence`, `wisdom`, `charisma`, `size` (Tiny … Gargantuan). |
| `## GM notes` | free text | GM-only notes, as a `:::gm` block at the top. For a secret mid-text, use a block (below). |
| `## Player notes` | free text | `player_character` only: notes only that character's player and the GM see. |

Visibility: `public` = everyone in the campaign; `gm` = GMs only; `private` = the GM and the player who owns
the page. Inside sidebar and timeline lines the `|` separates fields, so do not use the `[[Title|shown]]` form
there — use a plain `[[Title]]`.

**Blocks in the body (lane 8, #734).** A paragraph only some people read goes in a block, opened on its own
line and closed by a line of `:::`:

```markdown
:::gm
Only the GMs read this.
:::

:::for Hollis Fenwright
The GMs, and whoever plays Hollis now. Name characters from the cast, comma-separated.
:::

:::party
The GMs and the Lowmoor Irregulars (the main party). `:::party The Tuesday Watch` names the other.
:::
```

No block inside another, and every block closed. The validator refuses a name that is not a character in the
cast or a party the seed makes, because the app reads an unknown name as "the GMs only" without saying so.
`## GM notes` still works, and becomes a `:::gm` block at the top of the page.

### Worked example

```markdown
---
title: Odile Marsh
kind: npc
summary: Tidewatch surveyor. Polite, thorough, and writes down more than she is asked to.
pronouns: she/her
aliases: Odile, Surveyor Odile
sessions: 2, 8, 14, 17, 19, 23
---
Odile Marsh is a surveyor for the [[Tidewatch Company]], working [[The coast road|the coast road]]
between [[Amberwake]] and [[Fogshore]].

## First meeting

The party met her in Session 2, when she came to [[Lowmoor]] to take Bastian's statement.

## Sidebar
- public | Status | Alive
- gm | Reports to | [[Mercy Adlam]], Provost of Tides

## Timeline
- s2 | public | Takes Bastian's statement at Lowmoor | About the charter behind the bar.
- - | gm | Sent to recover the ledger | Quietly, and without a warrant.

## Relationships
- works for | [[Tidewatch Company]] | employs

## Stats (gm)
- creature_level: 4
- armor_class: 20
- size: Medium

## GM notes
Her real orders: recover the ledger before it reaches Kettlebridge.
```

The ten finished articles in `content/wiki/` are the model: match their length and voice.

---

## 2. A session script: `content/sessions/session-NN.md`

One file per played session, `NN` two digits (`session-07.md`). The script is **the story of the evening in
25 to 40 spoken lines** (20 to 60 are accepted). The seed lays them out across an hour and fills the gaps
with table talk — rules questions, dice, snacks, cross-talk — so do not write any of that yourself.

### Front matter

```
---
number: 7
title: Marsh Hound
---
```

Both must match `BIBLE.md` exactly.

### Scenes and lines

```
# Scene: The Amber road, in the Blackfen

GM: The reeds close over the road behind you.
Wren: I stop. Everybody stop.
```

- `# Scene: <where>` starts a scene. The first line must come after one. Three or four scenes is typical.
- `Speaker: what they say` is one spoken line. Speakers are `GM` or a character's short name (`Ossian`, `Wren`,
  `Bastian`, `Nix`, `Quill`, `Aldous` until Session 15, `Idra` from 16, `Keir`, `Hollis`) or full name.
  **Only characters at the table that session** — `BIBLE.md` lists who was there. An absent character, Hesper
  Doyle (erased), Pike or an NPC as a speaker is an error. NPCs speak through the GM.
- Players speak in character and out, as people do at a table ("Twenty-two.", "I take the seat with its back to
  the wall."). Give the GM the descriptions and the NPCs.

### Annotations

Indent two spaces and start with `+` to annotate the line above:

| Annotation | Means |
|---|---|
| `  + quote` | This line goes on the quote board. |
| `  + moment \| what happened` | A key moment at this point (a highlight with no speaker). |
| `  + event <kind> \| actor, actor \| one past-tense sentence` | An event the summary is built from, citing this line's time. |
| `  + event! <kind> \| actor \| sentence` | The same, but **it failed verification**: it cites a time no line has, and the review page flags it. Write something plausible but wrong. |

Event kinds: `combat`, `decision`, `reveal`, `travel`, `social`, `other`, and `table_admin` for the table running
the game (a rules call, "roll Perception") rather than the story. Actors are full character names, `GM` or
`the party`, and must be at the table.

**Every script needs:** at least one `table_admin` event, at least one `event!`, events of at least three
story kinds, at least two `+ quote` lines and at least one `+ moment`. Eight to twelve events is about right.

### Sections after the script

| Heading | Required | What |
|---|---|---|
| `## Recap` | yes | The summary, 2–4 paragraphs, past tense, in order, no table talk. Wiki links welcome. |
| `## Table note` | no | The shared note anyone at the table edits: loot split, who has what, what's next. |
| `## GM note` | no | The GM's private note: secrets, prep for next time. |
| `## Private notes` | no | `- <character>: note`, one each, from that character's player. |
| `## Stars and wishes` | no | `- <character> \| star \| wish \| signed, unsigned or dismissed`. Leave star and wish empty for `dismissed`. |

Missing optional sections are filled in by the seed with plain defaults. **In Session 23 (the most recent), Hollis
must not answer stars and wishes** — the owner has to see that prompt themselves.

### Worked example (abridged; see `session-01.md` for a whole one)

```markdown
---
number: 1
title: Five Strangers, One Ledger
---

# Scene: The Brass Kettle, Amberwake

GM: The rain has been coming sideways off the harbour for an hour.
Ossian: I take the seat with its back to the wall. Nobody else gets that seat.
  + event social | Ossian Vale | Claimed the corner seat with his back to the wall.
Quill: Medicine check to stop it. That's a nineteen.
  + event table_admin | GM | Called for a Medicine check to treat the courier.
Nix: I'm not saying it's a conspiracy. I'm saying the sevens are crossed.
  + quote
Bastian: Somewhere with a lock and a landlord who doesn't ask. I know a place in Lowmoor.
  + event! decision | Bastian Crowe | Promised to lead the party to the customs house to hand in the page.

## Recap

A storm drove nine strangers into the corner booth of the Brass Kettle in [[Amberwake]]...

## Stars and wishes

- Nix | The courier coming through the door in the rain. | Fewer strangers next time. | signed
- Keir | | | dismissed
```

---

## What the seed does with your files

- An article becomes a wiki entry with its sidebar, timeline, relationships, stats, aliases and session
  appearances; the seed also invents one to three earlier versions of it (the article growing over time).
  Relationships to articles nobody has written yet wait until they are.
- A script becomes an hour of per-speaker transcript lines, an event list (with its citations), quotes and
  moments, the recap, notes and star-and-wish answers. The session's state afterwards (approved, awaiting
  review, rewritten) is the bible's, not yours.
- Everything else — attendance, loot, gold, XP, quests, NPC cards, the shelf, votes — comes from `world.py`.
