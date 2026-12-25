# Browse filters for each game system (#1242)

Stage 3 of Browse the Rules. Stages 1 and 2 (#1240, #1241) filter every kind
by level, and search. Real browsing goes by the system's own properties: a
spell's tradition and rank, a creature's size and traits, an item's price and
bulk, a 5e spell's class list. This note settles where those filters are
declared, how their values are stored, and what the page shows. The drawing
follows it; nothing is built until the owner has signed both off.

The investigation is on #1242 (31 Oct): which fields the two starter packs
carry, where, and how fast they can be queried.

## 1. The filters are declared, per system, as data

**A browse definition** sits beside each system's sheet definitions:
`app/sheets/builtin/<system>/browse.json`. It is data, not code, for the same
reason D76 gave for sheets: a third system then needs a file, not a release.
A pack may carry one for a system Wayside Table ships none for, and it is
validated on upload like a sheet definition.

```json
{
  "browse": { "id": "pf2e-browse", "system": "pf2e", "version": 1 },
  "kinds": {
    "spell": {
      "filters": [
        { "key": "tradition", "label": "Tradition", "type": "multi",
          "from": "fields.traditions",
          "values": ["arcane", "divine", "occult", "primal"] },
        { "key": "rank", "label": "Rank", "type": "range", "from": "fields.rank",
          "replaces": "level" },
        { "key": "cantrip", "label": "Cantrips", "type": "flag", "from": "fields.cantrip" },
        { "key": "focus", "label": "Focus spells", "type": "flag", "from": "fields.focus" },
        { "key": "rarity", "label": "Rarity", "type": "choice",
          "from": "extra.traits.rarity", "absent": "common",
          "values": ["common", "uncommon", "rare", "unique"] }
      ],
      "sorts": [
        { "key": "name", "label": "A–Z" },
        { "key": "rank", "label": "Rank" }
      ]
    }
  }
}
```

A filter has:

- `key`: its name in the stored facets and in the page's address
  (`?tradition=occult&rank=1-3`).
- `label`: what the filter row says.
- `type`:
  - `range`: two numbers (level, rank, CR, price, bulk);
  - `choice`: one value (rarity, size);
  - `multi`: any of several values, from a list field (traditions, a 5e
    spell's classes) or from the traits;
  - `flag`: yes or no (cantrip, ritual, concentration).
- `from`: where the value is in a reference row: a column (`level`, `traits`)
  or a path (`fields.rank`, `stats.values.size`, `extra.traits.rarity`).
- Optional:
  - `values`: the choices and their order. Sizes run Tiny to Gargantuan, not
    A–Z. Without it, the choices are the values the loaded packs hold.
  - `absent`: the value a row without the field has. PF2e marks rarity only
    when it is not common, so `"absent": "common"` makes "Common" a choice
    like the others.
  - `only`: for `multi` over the traits, the traits that count. A PF2e feat's
    class or ancestry is only a trait (fighter, goblin…), so "Class" is the
    traits from the class list.
  - `scale` and `unit`: for showing a stored number. A price stored in copper
    shows in gold.
  - `replaces`: `"level"`, when the system's own range takes the place of the
    generic level filter. A spell's rank is its level, and two sliders for one
    number would be one too many.

Sorts beyond A–Z are declared the same way, and only where they mean
something: level, rank, price, CR.

Rejected:
- **The filters in `app/reference/fields.py`.** It is code, a branch per
  system. It checks the shape of `fields` and knows nothing of where 5e keeps
  CR (`level` and `stats`) or PF2e keeps rarity (`extra`).
- **In each pack.** Two packs for one system would disagree, and the filter row
  would change with what happened to be loaded.

## 2. The values are stored apart, in `facets`

Reading `fields->>'rank'` unpacks every row's `fields`, and `fields` carries
the record's whole description. On the PF2e pack, a spell filter took
115–121 ms on PostgreSQL 16, and 42 ms with expression indexes. The traits
column and `stats` are already fast (1–5 ms).

So the import writes each record's filter values into a small column of their
own:

- `reference_entries.facets JSONB NOT NULL DEFAULT '{}'`.
- One GIN index, `(facets jsonb_path_ops)`.
- An expression index for each range filter, only where a plan shows one is
  needed.

Measured on PostgreSQL 18.6 (2 Nov). Both starter packs were loaded, 6,155
records, with the prod indexes, plus `facets` and its one GIN index. These are
execution times, best of four warm runs. Each query returned the same rows
both ways.

| Query | `fields` today | `facets` |
|---|---|---|
| PF2e spells, occult, rank 1–3, page of 50 | 101.7 ms | 5.2 ms |
| the same, its count | 157.9 ms | 5.7 ms |
| PF2e items, 100–1000 gp, Bulk ≤ 1, uncommon | 14.4 ms | 2.5 ms |
| PF2e creatures, level 3–8, undead, Medium | 1.9 ms | 1.2 ms |
| PF2e feats, fighter, page 5 | 3.7 ms | 1.3 ms |
| 5e spells, wizard, concentration, level 1–3 | 2.4 ms | 2.4 ms |
| choice counts: spell traditions | 72.4 ms | 17.8 ms |
| choice counts: creature size | 1.2 ms | 1.3 ms |

What the run showed:
- `facets` is 572 kB for the lot, against 2.97 MB of `fields`, and its index
  is 128 kB.
- Filling it took 0.8 s for 6,155 rows. That is the import's cost.
- No range filter needed its own index at this size.
- The slowest thing left is counting the choices of a list field (traditions,
  18 ms). If it ever matters, those counts can be kept per pack at import.
- Postgres misjudges the row counts of the range filters (it guesses 1 row
  where there are 299). That is harmless at this size. A pack ten times
  larger would want statistics or extracted columns.

`facets` is filled **from the browse definition**, by the same code that reads
the filters:

- at import, for every record;
- when a system's browse definition changes, by a one-off job over that
  system's rows.

The stored values and the filters therefore cannot drift apart. A migration
adds the column. The values are filled by that job from the shipped
definitions, not by the migration, so a re-fill is the same code path every
time.

## 3. What the page shows

- **The filter row** of an open kind: stage 1's level (unless a filter
  `replaces` it) and search, then the kind's declared filters, in order.
  - Choices show their counts ("Occult 211"), counted with the other filters
    applied.
  - A choice with no records left reads 0 and stays, so the row doesn't jump.
- **A filter whose field no loaded record has is not shown.** The 5e SRD pack
  has no magic items, so no Rarity or Attunement appears; a pack that adds
  them brings the filters with it. This is the "hidden, not broken" case the
  issue asks for.
- **Sort:** a choice beside the page count when the kind declares more than
  A–Z.
- **The address** carries every filter (`?kind=spell&tradition=occult&rank=1-3`),
  so a filtered list can be linked or bookmarked. Stage 2's
  "Copy a link to it" carries them too.
- **On a phone**, the declared filters fold behind "Filters (3)", where the
  count is how many are set. Level and search stay out.
- Inside a campaign, outside one (the library) and in Admin's Browse on a
  pack: the same row everywhere, as stages 1 and 2 share their parts.

## 4. The two first-party definitions

From what the starter packs carry (the #1242 report):

| System | Kind | Filters |
|---|---|---|
| PF2e | spell | tradition (multi), rank (range, replaces level), cantrip, focus, rarity |
| PF2e | creature | level, size, traits (multi), rarity |
| PF2e | item | level, price (range, in gp), bulk (range, L = 0.1), category, traits, rarity |
| PF2e | feat | level, type (ancestry, class, general, skill), class or ancestry (traits, `only`), rarity |
| PF2e | heritage | ancestry |
| 5e | spell | level, school, class (multi), ritual, concentration |
| 5e | creature | CR (range, replaces level), type, size |
| 5e | item | category (rarity and attunement are declared, and hidden until a pack has them) |
| 5e | feat | category |

## 5. Decided

The owner answered Q199–Q202 on 2 Nov, all as drawn and recorded as D310–D313. The questions were:

1. **Which filters, per kind.** The table above: anything missing, or anything
   that would only be clutter?
2. **Counts on choices** ("Occult 211"): yes, or names alone?
3. **Phone:** "Filters (3)" folding the declared filters, as drawn?
4. **Sorts:** level, rank, price and CR where they apply, or A–Z only?

## 6. Tests, when built

- Per system:
  - each declared filter narrows the list;
  - its counts are right;
  - it combines with level, search and the others.
- A pack without a declared field: the filter is hidden, and the page still
  works.
- `absent` ("common"), `only` (feat classes), `scale` (price), and `replaces`
  (one range, not two).
- A changed browse definition re-fills `facets`.
- The address round-trips every filter.
- A malformed browse definition is refused on upload, with the reason.
