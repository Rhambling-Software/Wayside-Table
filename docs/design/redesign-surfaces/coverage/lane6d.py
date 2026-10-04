"""Lane 6d: every placement on the party and its world (WIKI-11 to WIKI-15), classified.

Lane 6 is split four ways: 6a talking (lane6.py), 6b reading the wiki (lane6b.py), 6c writing it (lane6c.py),
and 6d the map, the party, quests, handouts and the rules (this script).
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
undo = (C, 'D12: removed, with an undo, instead of a browser confirm')
tracker = (C, 'D6: the quest log and the quest page replace Prep’s Quest Tracker')
prep = (E, 'PREP-2, lane 5')
A = {
  'WIKI-11': {
    'IS-070': (D, 'Atlas · The Amber Coast: each place marked + opens its own map, with a trail back up'),
    'IS-071': (D, 'A travel link: a marker at each end, working both ways'),
    'IS-072': (D, 'A place with no map of its own: its marker opens its page'),
    'IS-073': (D, 'A deeper map: the Drowned Halls, their own atlas through the entrance marker'),
    'IS-074': (D, 'Adding a map: an image, no drawing tool'),
    'IS-075': (D, 'A GM-only marker, and Reveal it…; Revealed, with an undo'),
    'IS-076': (D, 'Adding a marker: a player’s three choices; Priya’s own note'),
    'IS-077': (D, 'Where the party ended; A stop on the trail, linked to its session'),
    'IS-078': (D, 'the trail: one stop per place (Amberwake 1·3·4·6·8), on underground to Fogshore'),
    'IS-079': (D, 'the filters; Only quest markers'),
    'IS-080': (D, 'Cutting it into tiles'),
    'IS-489': (X, '#991 part 2, built without a drawing, on IS-080’s banner: a map that came in an import waits for its picture to be checked, and says so when it could not be used; still to be drawn'),
    'IS-490': (X, '#1074, built without a drawing, on IS-080’s banner and IS-489’s states: a map’s uploaded picture is refused by the form for what its header says, or waits for the server’s check and says so when it could not be used; still to be drawn'),
    'IS-082': (D, 'the party marker in Fogshore sits in the town’s label'),
    'IS-087': (D, 'Tidewatch holdings: markers, a filter and a legend entry'),
    'IS-093': (D, 'A stop on the trail: 12 days on the road'),
    'IS-112': (D, 'The party is here · Fogshore, and its trail'),
  },
  'WIKI-12': {
    'CA-161': (C, 'D6: What we carry and XP and gold, on the party page'),
    'CA-162': (D, 'Everyone, Party pool, each character, Tamsin Reed'),
    'CA-163': (D, 'Add something'), 'CA-164': (D, 'Adding something'),
    'CA-165': (D, 'the ledger: what, how many, worth, held by, notes'),
    'CA-166': (D, 'Giving it to someone'), 'CA-167': (D, 'Changing a line'), 'CA-168': undo,
    'CA-169': (D, 'Award XP'), 'CA-170': (D, '480 XP in the party’s pool · splitting it is Dana’s call'),
    'CA-171': (D, 'Each: Ossian Vale 520 · everyone else 480'), 'CA-172': (D, 'Awarding XP'), 'CA-173': undo,
    'CA-174': (D, 'Add gold'), 'CA-175': (D, '312 gp in all · 1,250 sp in the party fund'),
    'CA-176': (D, 'Each: signed, green in and red out'), 'CA-177': (D, 'Adding gold'), 'CA-178': undo,
    'CA-179': (D, 'It did not save'),
    'SE-133': (E, 'SESS-3, lane 3: Loot & XP, itemised'),
    'SE-134': (D, 'On a session’s page: Session 13’s loot did not load'),
    'SE-135': (B, 'no panel at all when nothing was given'),
    'IS-107': (D, 'The Lowmoor Irregulars and The Tuesday Watch; A new party'),
    'IS-108': (D, 'Who has been in it: joined, left, died, at a session and a place'),
    'IS-109': (D, 'Current, then Former'), 'IS-110': (D, 'A character moves party'),
    'IS-111': (D, 'members with a companion (Pike) and a hireling (Garrow)'),
    'IS-112': (D, 'Home base; where the party is and its trail are on the map'),
    'IS-113': (D, 'Active quests'), 'IS-114': (D, 'Party fund; What we carry'),
    'IS-115': (D, 'Level 6, 480 / 1000 XP'), 'IS-116': (D, 'Where we stand'), 'IS-117': (D, 'Allies; Enemies'),
    'IS-118': (D, 'Who has been in it: the party session by session'),
    'IS-119': (D, 'Notable items as pages; Make it a page, on a ledger line'),
    'IS-120': (D, 'Giving it to someone: a character, the pool, an NPC or a place'),
    'IS-206': (D, 'Downtime, below What we carry (D3)'), 'IS-218': (D, 'Logging downtime'),
    'IS-219': (D, 'Pathfinder’s activities to pick from'), 'IS-220': (D, 'Approve; Edit first'),
    'IS-221': (D, 'Days spent: Ossian 4, Wren 2, Nix 3'), 'IS-234': (D, 'pronouns beside each member, in Who has been in it'),
    'CA-066': (E, 'CAMP-13, lane 2b: who may add loot'),
    'IS-480': (D, 'XP history / Gold history: a small History beside each figure opens the entries (#1020)'),
    'IS-088': (D, 'Where we stand: the Pathfinder 2e scale, each change against a session'),
    'PR-135': prep,
  },
  'WIKI-13': {
    'CA-156': (D, 'No quests yet'), 'CA-157': (D, 'the quest log: title, status, summary, objectives, session'),
    'CA-158': (D, 'Rumours waiting for the GM'),
    'CA-159': (C, 'concluded chapters, listed below the one in progress'),
    'CA-160': (D, 'Rumour, Active, Completed, Failed, Abandoned, each its own colour'),
    'PR-020': (C, 'D12: a quest is a page, so it waits in Deleted articles, with an undo'),
    'PR-070': tracker, 'PR-071': (C, 'concluded chapters stay listed, below'), 'PR-072': (D, 'No quests yet'),
    'PR-073': (C, 'Who sees the quest: lane 6a’s picker'),
    'PR-074': (D, 'status colour; a failed quest struck through'), 'PR-075': (D, 'Started: Session 13'),
    'PR-076': (C, 'the quest page itself: its summary, and GM blocks for the notes'),
    'PR-077': (C, 'Edit, on the quest page; Editing it'),
    'PR-078': (C, 'D12: Deleted, with an undo'),
    'PR-079': (C, 'A new quest is a new page (WIKI-8, lane 6c)'),
    'PR-080': (D, 'The log did not load'),
    'IS-100': (D, 'Status'), 'IS-101': (D, 'Objectives, two for GMs only, shown when revealed'),
    'IS-102': (D, 'Given by; Reward; On the map'), 'IS-103': (D, 'Chapters; Main or side'),
    'IS-104': (D, 'Timeline'), 'IS-105': (D, 'Priya, on a phone'),
    'IS-106': (C, 'superseded by #654’s Rumour thread (IS-136)'),
    'IS-136': (D, 'Talk about this quest: A rumour'),
    'IS-153': (D, 'Talk about this quest: the ferrymen’s rumour'),
    'IS-155': (D, 'Confirm as quest; Not canon'),
    'IS-025': (D, 'Quest · Quests: a quest is a page'),
    'IS-345': prep, 'PR-069': prep, 'PR-085': prep,
    'SE-007': (E, 'SESS-2, lane 3'),
  },
  'WIKI-14': {
    'IS-095': (D, 'an image, a PDF and a text handout, each a page'),
    'IS-096': (D, 'Showing one; Taking one back'), 'IS-097': (D, 'Priya: by session, Just you'),
    'IS-098': (D, 'A torn letter, in pieces'), 'IS-099': (D, 'Add one, on Priya’s list'),
    'IS-217': (C, 'D61: #593’s handout page, keeping #123’s Discord post and PDF preview'),
  },
  'WIKI-15': {
    'IS-433': (E, 'WIKI-19, lane 9'),
    'API-008': (D, 'Searching'), 'API-009': (D, 'A rule, with its source; A creature, as a stat block'),
    'IS-067': (D, 'Rules & bestiary, a chapter of the wiki'), 'IS-068': (D, 'Making it ours'),
    'IS-069': (D, 'House rules'), 'IS-171': (D, 'Searching; Nothing found; No rules loaded'),
    'IS-175': (D, 'A creature, as a stat block'), 'IS-176': (D, 'A rule, with its source'),
    'IS-178': (D, 'used under the ORC licence · Licences & notices'),
    'IS-392': (D, 'the required notice at the foot of the chapter, to members, and on no public page (D64)'),
    'IS-189': (X, 'speculative, a later phase: not drawn alongside search'),
    'IS-035': (E, 'WIKI-3, lane 6b'), 'IS-065': (E, 'WIKI-1, lane 6b'),
    'IS-123': (D, 'Based on rules entry Rapier, on the +1 striking rapier'), 'IS-134': (E, 'WIKI-3, lane 6b'),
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
