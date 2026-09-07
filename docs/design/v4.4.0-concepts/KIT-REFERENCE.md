# Wireframe kit reference

You are rendering low-fidelity wireframes as HTML fragments. The page that
assembles them supplies `kit.css` (read it once; it is the whole vocabulary).
**Use only the classes below. No inline styles, no other classes, no colours,
no images, no scripts.** Monochrome boxes with real labels — a wireframe, not a
mockup. Every piece of text inside a frame is a real label from the product
(section names, button labels, states); never lorem, never "Item 1".

## Fragment shape

One file per concept, containing one `<section class="surface" data-surface="…">`
per structural surface, in this order and with these `data-surface` values:
`home`, `campaign`, `session`, `prep`, `table`, `review`.

```html
<section class="surface" data-surface="home">
  <header><h4>Home</h4><p class="cap-text">One sentence: what this surface is for in THIS concept.</p></header>
  <div class="pair">
    <div class="frame desktop"> …desktop wireframe at 680px… <div class="fold"></div></div>
    <div class="frame phone">  …phone wireframe at 224px…  <div class="fold"></div></div>
  </div>
  <ol class="callouts">
    <li>What callout ① points at and why it matters in this concept.</li>
    <li>…</li>
  </ol>
</section>
```

- Always include `<div class="fold"></div>` as the LAST child of every frame. It
  draws the dashed "first screen ends" line (400px desktop, 470px phone). What
  sits above the fold is what a user sees without scrolling — scroll order on
  the phone is a first-class design fact, so let phone frames grow as tall as
  the content genuinely is. Do not fake brevity by omitting sections.
- Desktop frames may also grow past 420px if the content really continues.
- Put callout numbers with `<span class="n">1</span>` right after the element's
  label, and explain each in the `.callouts` list in order. Two to five callouts
  per surface; each one says why, not what.
- Mark role-gated regions: `<span class="gm">GM</span>` for GM-only,
  `<span class="pl">player</span>` when a region is what players see instead,
  `<span class="adm">admin</span>`, `<span class="cond">if in progress</span>`
  for conditional regions (write the condition).
- `class="hi"` on the ONE element per surface that embodies the concept's
  position (the thing this concept does differently). At most one per frame.

## Chrome

| class | what |
|---|---|
| `.topbar` | top bar. Children: `<span class="brand">Quest Board</span>`, plain `<span>` links, `<span class="badge">3</span>` counts, `<span class="sp"></span>` spacer, `<span class="me"></span>` avatar. |
| `.nowbar` | a slim strip under the top bar (for "Now" bars, context bars). |
| `.layout` | horizontal flex: put `.sidebar` / `.main` / `.aside` inside it. |
| `.sidebar` | left navigation column (132px). Children `.grp` (group label), `.item` (+`.on`). Add `.rail` for an icon-only 36px rail (items are one or two characters, e.g. `⌂`, `S`, `P`, `W`). |
| `.main` | the content column inside `.layout`. |
| `.aside` | right column (180px). `.aside.left` puts it on the left. Hidden automatically on phone frames. |
| `.tabbar` | phone bottom tab bar (absolute, bottom of frame). Children `.item` (+`.on`) each with `<span class="ic"></span>` then a label. Add class `with-tabbar` to the phone `.body` so content clears it. |
| `.body` | padded content area when there is no `.layout`. |
| `.fs` | full-screen dark overlay filling the frame (table mode, focused modes). Put content inside it; use `.card`, `.btn`, `.clock`, `.lines` as usual. |

## Structure

`.cols` (flex row; children equal; add `.w2`/`.w3` on a child for 2:1 / 3:1),
`.split` (two equal columns, becomes one on phone), `.stack` (vertical, 6px gap),
`.row` (wrapping horizontal), `.right` (push to the end), `.deck` (horizontal
card row with an overflow hint — for swipeable decks), `.hr` (rule).
On phone frames `.cols` and `.split` collapse to one column automatically.

## Text

`.h1` page title, `.h2` section title, `.cap` uppercase caption, `.txt`, `.muted`,
`.lines` — placeholder prose: `<div class="lines"><span></span><span></span><span></span></div>`
(3–6 spans; 3 = a short paragraph, 6 = a long one).

## Objects

| class | what |
|---|---|
| `.card` | bordered box. `.fill` grey, `.ghost` dashed (empty state / drop zone). |
| `.cards` | responsive grid of `.card`s (two columns on phone). |
| `.panel` | titled box: `<div class="panel"><div class="ph">Title</div><div class="pb">…</div></div>` |
| `.list` | rows separated by rules: `<ul class="list"><li>…</li></ul>`; `.tight` for dense. |
| `.table` | grid rows: `<div class="table"><div>Header cells</div><div>row</div>…</div>`; cells are plain spans. |
| `.btn` | button. `.primary` filled, `.big` touch-sized, `.icon` compact, `.dis` disabled. |
| `.pill` | status: `<span class="pill">Ready for review</span>`; `.solid` for the active/most important state. |
| `.chip` | tag / filter chip. |
| `.badge` | count bubble. |
| `.dot` / `.dot.o` | filled / outlined dot (presence, yes/no). |
| `.input`, `.input.area`, `.search` | form fields. |
| `.tabs` | `<div class="tabs"><span class="on">Plan</span><span>Play</span><span>Review</span></div>` |
| `.img` | image placeholder (portrait, map). |
| `.banner` | attention strip (delivery failure, connection lost). |
| `.timeline` | vertical timeline; children get a dot; `.now` fills it. |
| `.fab` | floating action button (phone). |
| `.kbd` | keyboard key. |
| `.clock` | big tabular clock text (`01:42:07`). |
| `.bar` | progress bar: `<div class="bar"><i style="width:60%"></i></div>` — the ONE permitted inline style, width only. |
| `.steps` | step progress: `<div class="steps"><span class="done"></span><span class="done"></span><span></span></div>` |
| `.grid-vote` | the voting grid: cells `.h` (row header), `.y` yes, `.m` maybe, plain = no/blank. Header row first. |
| `.board` | the free-form shelf board (absolutely positioned `.card`s inside, `style="left:…;top:…"` is the second permitted inline style, position only). |

## Worked example — a home surface (desktop + phone)

```html
<section class="surface" data-surface="home">
  <header><h4>Home</h4><p class="cap-text">The dashboard: what needs you, then your campaigns.</p></header>
  <div class="pair">
    <div class="frame desktop">
      <div class="topbar"><span class="brand">Quest Board</span><span>Dashboard</span><span class="sp"></span><span>Help</span><span class="me"></span></div>
      <div class="body">
        <div class="h1">Dashboard</div>
        <div class="panel hi"><div class="ph">Needs you <span class="badge">3</span><span class="n">1</span></div>
          <div class="pb"><ul class="list tight">
            <li><span class="pill">Vote</span> Session 13 · pick a time <span class="right btn">Vote</span></li>
            <li><span class="pill">RSVP</span> Session 12 · Tue 19:30 <span class="right btn">Are you in?</span></li>
            <li><span class="pill solid">Review</span><span class="gm">GM</span> Session 11 transcript ready <span class="right btn primary">Review</span></li>
          </ul></div></div>
        <div class="h2">Your campaigns <span class="n">2</span></div>
        <div class="cards">
          <div class="card"><b>Ashes of Varn</b><div class="muted">Next: Tue 19:30 · in 3d 4h</div><div class="row"><span class="chip">GM</span><span class="chip">6 members</span></div></div>
          <div class="card"><b>Saltmarsh Irregulars</b><div class="muted">Vote open · 3 of 5 answered</div><div class="row"><span class="chip">player</span></div></div>
          <div class="card ghost">+ New campaign · Join with a code</div>
        </div>
        <div class="h2">Deleted campaigns <span class="cond">if any</span></div>
        <div class="lines"><span></span><span></span></div>
      </div>
      <div class="fold"></div>
    </div>
    <div class="frame phone">
      <div class="topbar"><span class="brand">Quest Board</span><span class="sp"></span><span class="me"></span></div>
      <div class="body">
        <div class="h1">Dashboard</div>
        <div class="panel hi"><div class="ph">Needs you <span class="badge">3</span></div>
          <div class="pb"><ul class="list tight">
            <li><span class="pill">Vote</span> Session 13</li>
            <li><span class="pill">RSVP</span> Session 12 · Tue</li>
            <li><span class="pill solid">Review</span> S11 transcript</li>
          </ul></div></div>
        <div class="h2">Your campaigns</div>
        <div class="stack">
          <div class="card"><b>Ashes of Varn</b><div class="muted">Next: Tue 19:30 · in 3d 4h</div></div>
          <div class="card"><b>Saltmarsh Irregulars</b><div class="muted">Vote open · 3 of 5</div></div>
          <div class="card ghost">+ New · Join</div>
        </div>
      </div>
      <div class="fold"></div>
    </div>
  </div>
  <ol class="callouts">
    <li>Attention lives in one place, above everything else, and only appears when something is waiting.</li>
    <li>Campaign cards carry the one fact that changes week to week: the next session and its state.</li>
  </ol>
</section>
```

## Rules of thumb

- Real section names come from the concept spec and the surface inventory; if
  the spec lists sections in an order, that order is the DOM order — it is the
  phone scroll order, and that is what is being judged.
- Prefer many small labelled boxes over one big grey rectangle. A reader must
  be able to tell *what is where* without the callouts.
- A desktop frame should look different from the phone frame in structure
  (columns, sidebars, asides), not just narrower.
- Keep each frame's HTML under ~90 lines. Six surfaces × two frames per concept.
- Validate mentally that every tag is closed; the fragment is inserted verbatim.

## Addendum: shared-screen faces and the player pages

- `.huge` (24px) and `.xl` (16px) exist for the **shared table screen** face: a
  desktop frame repurposed as a TV across the table. Use them for the current
  reveal's title and for "who's here"; keep everything else off that frame
  (no nav, no buttons, no inputs). `.screen-note` is a small uppercase label
  for things like "Paired · Ashes of Varn · S12".
- Inside `.fs` every object is now legible on the dark ground (dots, chips,
  inputs, bars, panels, images), so dark faces can use the whole kit.
- The player pages use a different surface set: `home`, `session`, `table`,
  `after` (four sections, in that order) instead of the six GM surfaces. Same
  fragment shape otherwise.
