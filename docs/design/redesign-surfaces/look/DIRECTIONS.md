# Look and feel: three directions (#661)

This is step 0 of the full mockup (#659). All three directions use the same structure, Design A (Book & Table) with the shell decisions from #656, and the same screens and content. They differ only in colour, icons, type and shape, so they can be judged on look alone. They are drawn at `/feedback/prototype/look`.

## The brief the directions answer

- **What Quest Board is.** The group's guild board: where a GM and four to six friends schedule the next session, run it at the table, and remember what happened in a wiki of their own world.
- **Who uses it.**
  - Players mostly on a phone, often at a dim table with the phone flat on the wood.
  - The GM on a laptop for prep and review.
  - Mixed comfort with apps.
  - Many groups also play remotely over Discord.
- **What the feedback asked for.** Design A's structure; "a bit more color and maybe some custom icons" (a player); nothing extra to confuse (a player).
- **Fixed constraints:**
  - WCAG 2.2 AA contrast.
  - Status never shown by colour alone.
  - Light and dark themes.
  - Table mode dark whatever the theme.
  - Fonts and icons that the real app can ship itself (no CDN at runtime; mockups may load Google Fonts, but only open-licence families that can be self-hosted later).

## Defaults avoided

Design A's round-two kit leaned on several stock looks:
- warm cream paper, a serif display face and a single muted accent
- tracked ALL-CAPS labels
- meta strings joined with middle dots

It was right for round two, where the looks had to be plain and identical so people judged structure. For the real look, every direction:
- takes its colour from something in the subject (a notice board, dice and felt, a manuscript), not from a generic palette
- sets labels in sentence case (**no all-caps eyebrows**)
- gives colour a job: each colour means something (a kind of thing, a person, a status), rather than decorating
- spends its boldness in **one** place, and keeps the rest quiet

## Shared across all three

- **One icon set,** drawn once on a 24px grid in two layers: a primary stroke and a secondary shape. Each direction renders the same geometry in its own style, so choosing a direction does not mean redrawing icons.
- **Player colours:** six, one per member, so a person reads as the same colour everywhere they appear (roster, "who's here", speakers, reveals, posts). Always paired with the person's initial or name.
- **Kind colours:** six, one per wiki group (People, Places, Groups, Things, Events, Lore), used on links, chips and article heads. Always paired with the group's icon or name.
- **Status:** live, warning, good and GM-only, each with an icon as well as a colour.

## Direction 1: Notice Board

**Idea.** The app *is* the guild's quest board. The chrome is the painted board, content is notices pinned to it, status is wax seals.

- **Palette:**
  - painted-board green `#2f4a44` (the app bar and Contents)
  - lime-plaster wall `#dde3dc` (the page)
  - notice paper `#fdfcf9`
  - iron-gall ink `#1d2531`
  - lapis ink `#2a4d9c` (actions and links)
  - seal red `#a3262d` (live)
  - brass `#7a4f0e` (GM-only)
  - dark theme: the board at night, `#121a18` page, `#1b2522` notices
- **Type:** Young Serif for headings, a heavy poster serif like a hand-lettered notice. Instrument Sans for everything else, including prose.
- **Shape:**
  - notices have small radii (2–4px) and a paper-stack edge, not a soft floating shadow
  - chips are round wax seals
  - campaign and session notices carry a brass pin
- **Icons:** stamped. A heavy stroke with square ends, and the secondary shape filled solid.
- **The bold element:** notices and wax seals on Home and This week.

## Direction 2: Game Night

**Idea.** The table itself. Everyone's colour is their dice, the app around them stays clean and bright, and Table mode is green baize.

- **Palette:**
  - baize `#0f3a2e` (app bar and Contents; Table mode `#0c2e24`)
  - page `#eef1ef`, cards `#ffffff`
  - ink `#15201b`
  - felt emerald `#0b6e55` (actions)
  - ember `#c2410c` (live)
  - amethyst `#6b3fb8` (GM-only)
  - player dice: cobalt, ember, jade, amethyst, citrine, rose
- **Type:** Unbounded for headings, a wide rounded geometric like a game box. Figtree for everything else.
- **Shape:**
  - generous radii (6–20px) and firm 1.5px borders
  - chips are round tokens
  - people are **hexagonal dice tokens in their own colour**
- **Icons:** rounded duotone. A 2px round stroke, with the secondary shape filled at a quarter strength.
- **The bold element:** player colours everywhere a person appears, and the felt table.

## Direction 3: Illuminated

**Idea.** The campaign's chronicle, a manuscript. Colour is rubrication in manuscript pigments, one pigment per kind of thing, and articles and recaps open with an illuminated initial.

- **Palette:**
  - page `#f4f3ef`, leaf `#fdfdfb` (cooler than cream)
  - violet iron-gall ink `#1f1c29`
  - lapis `#1d4ea6` (actions and links)
  - vermilion `#b1261c` (live, and Groups)
  - gold `#7c5a0a` (GM-only)
  - pigments for kinds: lapis for People, malachite for Places, vermilion for Groups, ochre for Things, tyrian for Events, ink for Lore
  - dark theme: the night scriptorium, `#14121b`
- **Type:** Alegreya for headings and prose (a literary serif made for long reading). Alegreya Sans for the interface. Labels are sentence-case italic, like a gloss in the margin.
- **Shape:**
  - small radii (2–8px), hairline rules, no shadows
  - an article's kind shows as a pigment rule at its head
- **Icons:** engraved. A fine 1.5px line, with the secondary shape lightly tinted.
- **The bold element:** illuminated initials and pigment-coded kinds in the wiki and recaps.

## How the look page works

- **One page** at `/feedback/prototype/look` shows Design A's screens with a switcher for **Direction** (Notice Board / Game Night / Illuminated), **Theme** (auto / light / dark) and, where a screen has both, **Phone / Desktop**.
- **Each direction is a set of token overrides** in `prototype/shared/looks.css`, plus a few component rules (chips, avatars, labels, initials). The screens themselves are the same markup for all three.
- **A palette panel** for the current direction and theme lists the colour pairs the app relies on (text on page, links, buttons, status, player and kind colours). It computes each pair's WCAG contrast from the live CSS, so the check is always true to what's on screen.

## Round two of the look (owner, 2026-09-15)

After seeing the three directions the owner asked for two changes.

**The brand flips.** "Quest" now takes the accent colour and "Board" the chrome's ink, in every direction.

**Three hybrids of Illuminated and Game Night.** The owner liked both: Illuminated's bluer tones and its opening initial, and Game Night's type. All three hybrids therefore share:
- **Illuminated's blues,** with pigments weighted towards blue: lapis for People, deep teal for Places, plum for Groups, ochre for Things, indigo-violet for Events, slate for Lore.
- **Game Night's type:** Unbounded for headings, Figtree for everything else.
- **The opening initial,** kept in a serif (Alegreya) so the manuscript's one letterform survives in a sans design.

They differ in chrome and in how much colour they carry.

| | Lapis Book | Lapis Table | Lapis Bright |
|---|---|---|---|
| **Chrome** | light, like the page | deep navy | deep navy, richer |
| **Icons** | engraved, fine | duotone | duotone, fuller |
| **Shape** | small radii, hairlines | rounded | roundest |
| **People** | a filled disc | hexagonal dice tokens | hexagonal dice tokens |
| **Colour** | pigments on links and heads | pigments, plus player colours | kinds colour article heads and chips |
| **The initial** | pigment letter | pigment letter | letter in a tinted block |
| **Table mode** | midnight blue | midnight blue | midnight blue |

Every pairing in all six directions passes WCAG AA, and 3:1 for UI edges, in light, dark and Table mode.

## Decided: Lapis Table (owner, 2026-09-15)

**The redesign is drawn in Lapis Table.** Illuminated's blues and its opening initial, Game Night's type and shape: deep navy chrome, hexagonal dice tokens for people, rounded cards, duotone icons, and a midnight-blue Table mode.

- The prototype and the look page open in it; the other five stay up for comparison.
- Every surface in the full mockup (#659) is drawn in it.
- The icon set has its own catalogue for review at `/feedback/prototype/icons`.