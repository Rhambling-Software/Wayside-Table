"""Lane 9: every placement on the sheet (WIKI-19), classified.

The stat block and character sheet editor, drawn after research (D73 to D85); the shape is
docs/design/character-sheets-spec.md and the drawing is the prototype's lane9.html.
"""
import collections, re
from pathlib import Path

cat = (Path(__file__).resolve().parent.parent / 'CATALOGUE.md').read_text(encoding='utf-8')


def surface(sid):
    m = re.search(r'^### ' + re.escape(sid) + r' ·.*$', cat, re.M)
    end = re.search(r'^(### |## )', cat[m.end():], re.M)
    body = cat[m.end(): m.end() + end.start()] if end else cat[m.end():]
    rows = re.findall(r'^\| ([A-Z]+-\d+) \|', body, re.M)
    am = re.search(r'\*\*Also shown or reached here\*\* \(\d+\): (.*)$', body, re.M)
    also = re.findall(r'([A-Z]+-\d+) \(', am.group(1)) if am else []
    return rows, also


D, C, B, E, X = 'drawn', 'replaced', 'behaviour', 'elsewhere', 'deferred'
A = {
  'WIKI-19': {
    'IS-400': (D, 'The sheet: Ossian Vale, Statistics; Abilities & inventory; Notes & actions; Odile Marsh, the block'),
    'IS-401': (D, 'Add to the sheet; an entry row with its pack; Spells by rank'),
    'IS-402': (D, 'From the page, written once, on the page: Edit on the page'),
    'IS-403': (D, 'Start a character: boosts; the standard array; point buy; roll 4d6, drop the lowest; HP at a new level'),
    'IS-404': (D, 'the sheet page, desktop and phone; its pages in the Contents; Loading, and would not load'),
    'IS-405': (D, 'the derivation under every computed value: 10 + Dex 4 + Prof 8 (Trained, light) + Item 1 = 23'),
    'IS-406': (D, 'Saved at 21:14; Saving; Not saved; Changed elsewhere'),
    'IS-407': (D, 'Just Priya and the GM; Choosing who sees a field; A field locked by the GM'),
    'IS-408': (D, 'Priya, editing; Not yours to edit'),
    'IS-409': (D, 'Add to the sheet: the search, the results with their kind, the card, quantity and where'),
    'IS-410': (D, 'Inventory rows with From; Strikes from the inventory; each feat and item opens its pack entry'),
    'IS-411': (D, 'A row whose pack is gone'),
    'IS-412': (D, 'Spells by rank: slots, expended, Cast, cantrips, focus'),
    'IS-413': (D, 'Conditions: Frightened 1 in the Reflex sum; Off-guard'),
    'IS-414': (D, 'HP − and +, temp, hero points, Dying and Wounded; Ossian\u2019s HP, from his own phone'),
    'IS-415': (D, 'From the page: Appearance, Backstory, Edit on the page'),
    'IS-416': (D, 'Start a character: the steps in order; Finished'),
    'IS-417': (D, 'boosts by source with the cap; the standard array; point buy; 4d6 with the dropped die; a fixed value'),
    'IS-418': (D, 'Hit points at a new level, a step of Level up: rolled 7, or Take 6; Keep the roll'),
    'IS-419': (D, 'Odile Marsh, the block on her page, in Monster Core\u2019s order, with the legend'),
    'IS-420': (D, 'Show Odile Marsh to the table: by field; GM notes never; where'),
    'IS-421': (D, 'Make a block from Ossian Vale'),
    'IS-422': (D, 'Find, with the block in the preview; the GM side; The player side; no roll buttons (D85)'),
    'IS-423': (X, 'Update to version n: deferred (D200, #958); the page still draws it'),
    'IS-424': (X, 'Convert to another system: deferred (D200, #958); the page still draws it'),
    'IS-425': (D, 'The generic sheet: Vasko, Mothership; Add a row; Formulas kept as text'),
    'IS-426': (D, 'A kind with no sheet: Kettlebridge (town); Not yours to edit'),
    'IS-427': (X, 'Import from Foundry: deferred (D200, #958); the page still draws it'),
    'IS-428': (D, 'Export: Quest Board JSON and Print the sheet; the Foundry half is deferred (#958)'),
    'IS-429': (X, 'Import from Pathbuilder: deferred (D200, #958); the page still draws it'),
    'IS-430': (D, 'A pack with definitions; The upload report'),
    'IS-431': (D, 'The definition, an excerpt: data, not code'),
    'IS-432': (D, 'Instant NPC: Save as a page, with a block'),
    'IS-433': (D, 'A rules result: Add to a sheet'),
    'IS-434': (D, 'Reminders at the foot of the sheet'),
    'IS-435': (D, 'Versions: Put back'),
    'IS-436': (X, 'a group or party sheet: phase 3, nothing drawn'),
    'IS-459': (D, 'Notes & actions: Actions, with cost and full text, no roll buttons; the basic actions fold (D209)'),
    'IS-460': (D, 'Rest… in the header: Daily preparations, Refocus (off, and why); 5e short and long rest (D209)'),
    'IS-461': (B, 'CAMP-9, lane 2b: levels by XP or by milestone (D204); not drawn, built in lane 11 PR 16'),
    'IS-462': (B, 'a "reached level n" milestone (D210); the level-up What changes step says so; built in lane 11 PR 16'),
    'IS-463': (B, '"Make a sheet" on a page that has none (D202, IS-426); not drawn, built in lane 11 PR 10'),
    'IS-464': (B, '"Carry on with …" on Members and on the page a sheet is being started for (Q7); not drawn, built in lane 11 PR 15'),
    'IS-437': (D, 'Level 7 is waiting; the class\u2019s own, then a general feat; Skill increase; What changes; 5e: an improvement or a feat'),
    'IS-466': (B, 'a milestone campaign\u2019s GM: "Let Priya level up" beside Level up, then "Level 4 is waiting for Priya" and Take it back (D255, #1007); not drawn, built from the header\u2019s own pieces'),
    'IS-467': (B, 'a milestone campaign\u2019s player, once the GM has said so: IS-437\u2019s own Level n is waiting, and a row in the bell (D255, #1007); not drawn'),
  },
}
n = collections.Counter(); unc = []; extra = []
for sid, cls in A.items():
    rows, also = surface(sid)
    ids = rows + also
    for rid in ids:
        if rid not in cls: unc.append((sid, rid))
        else: n[cls[rid][0]] += 1
    extra += [(sid, k) for k in cls if k not in ids]
assert not unc, unc
assert not extra, extra
print(dict(n), 'total', sum(n.values()), '- unclassified: none')
