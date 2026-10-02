"""Lane 6b: every placement on the wiki's reading surfaces (WIKI-1 to WIKI-3, WIKI-5, WIKI-6, WIKI-17, WIKI-18), classified.

Lane 6 is split four ways: 6a is talking (lane6.py); 6b, reading the wiki, is this script; 6c is writing it and 6d
the party, quests, the map, handouts and the rules.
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
contents = (C, 'the Contents: the wiki is chapters of it, on every page and on a phone')
types = (D, 'the typemap (WIKI-2) names its group; a page of it reads as drawn for that group')
d1 = (C, 'D1: folded into People articles, whose Appearances are drawn')
A = {
  'WIKI-1': {
    'SH-006': (B, 'a redirect; nothing to draw'),
    'WK-001': (D, 'the app bar: The Amberwake Accord › Wiki'), 'WK-002': (D, 'the app bar: Wiki'),
    'WK-003': contents, 'WK-010': (D, 'The wiki'), 'WK-016': (D, 'search, first on the front page'),
    'WK-026': (D, 'Loading'), 'WK-027': (C, 'It did not load: said plainly, with Try again and a way back (IS-370)'),
    'WK-029': (D, 'Waiting; One letter'), 'WK-030': (D, 'Searching'), 'WK-031': (D, 'Nothing found'),
    'WK-032': (D, 'It did not work'),
    'WK-033': (C, 'results carry their type and one-line summary (IS-019)'),
    'WK-034': (D, '“tide”: matched by title, other name and text'),
    'IS-018': (D, 'the search box'), 'IS-019': (D, 'every result’s summary'),
    'IS-052': (D, 'Recently revealed or updated, the top of Recent changes (D60)'),
    'IS-065': (D, 'Rules · 2, in the same box'),
    'IS-483': (X, '#1033, built without a drawing: a rules hit in this box opens Find’s preview (IS-380) in a dialog; placed on SH-9'),
    'IS-124': (D, 'Where the party is; Recently revealed or updated; People the party has met'),
    'CA-181': (C, 'the Contents: the wiki’s chapters, and Suggested wiki updates with its count for the GM'),
    'CA-186': (C, 'the wiki is chapters of the Contents, not a workspace to enter'),
    'IS-023': (E, 'TABLE-1, lane 4'), 'TB-073': (E, 'TABLE-1, lane 4'),
    'IS-203': (D, 'Waiting for you · 3, the first of Suggested wiki updates'),
  },
  'WIKI-2': {
    'WK-006': (C, 'six groups, each narrowed by type (the typemap)'),
    'WK-007': (D, 'a row opens its article'), 'WK-008': (D, 'More to show; Loading more'),
    'WK-009': (D, 'The next page did not load'),
    'WK-035': (C, 'search is in the app bar on every page (SH-1)'),
    'WK-036': (C, 'the Contents’ wiki chapters, and New from a group'),
    'WK-037': (C, 'the Contents highlights the article’s group'),
    'WK-038': (D, 'the same Load more, drawn once'),
    'WK-039': (C, 'The Contents on a phone'),
    'WK-132': (C, 'each group has a colour; the type is its label'),
    'API-001': d1, 'API-002': d1, 'API-003': d1, 'API-004': d1,
    'IS-024': (D, 'People, and Browse by group'), 'IS-025': (D, 'Quests in Browse by group; the log is lane 6d'),
    'WK-003': contents, 'WK-029': (D, 'the search box, on the front page'),
  },
  'WIKI-3': {
    'IS-419': (E, 'WIKI-19, lane 9'), 'IS-420': (E, 'WIKI-19, lane 9'), 'IS-463': (E, 'WIKI-19, lane 9'),
    'IS-399': (E, 'WIKI-7, lane 6c: the disambiguation page is drawn beside the naming (D72)'),
    'WK-040': (D, 'the app bar: Wiki › People › Odile Marsh'),
    'WK-053': (D, 'A draft being written; ready; did not finish'),
    'WK-054': (D, 'the head: type, title, pronouns, other names'), 'WK-055': (D, 'the summary'),
    'WK-056': (D, 'the body, its links coloured by what they point at'),
    'WK-057': (D, 'headings, lists, strikethrough, a quote, a table'),
    'WK-058': (D, 'the Lowmoor ferry, as Priya drew it'),
    'WK-059': (D, 'Ossian’s timeline, each entry with its session and who can see it'),
    'WK-060': (D, 'the picture; No picture yet'), 'WK-061': (D, 'Changing one; From a web address'),
    'WK-062': (D, 'Saving; Not saved; Removing it'), 'WK-063': (D, 'the facts’ type line'),
    'WK-064': (D, 'Pronouns'), 'WK-065': (D, 'Also called, in the head'),
    'WK-066': (D, 'the facts, each with who can see it'), 'WK-067': (D, 'the stat block; not shared, for Priya'),
    'WK-068': (D, 'The stat names did not load'), 'WK-069': (D, 'Relationships'),
    'WK-070': (D, 'From other pages'), 'WK-071': (D, 'Appearances'),
    'WK-072': (C, 'Not yours to see and It did not load, as two screens'), 'WK-073': (D, 'Loading'),
    'WK-074': (C, 'IS-028: GM notes are a GM block in the text; Add a GM note'),
    'WK-075': (C, 'IS-127: private notes are a visibility block for the player and the GM; Add a note for Priya'),
    'WK-076': (C, 'Who plays him: plays him, or also edits'), 'WK-077': (D, 'the part, changed in Who plays him'),
    'WK-078': (C, 'Removed, with an undo (D12)'), 'WK-079': (D, 'Add someone'),
    'WK-080': (D, 'Relationships, and which page each belongs to'), 'WK-081': (D, 'Add a relationship'),
    'WK-082': (D, 'Adding a relationship; Saving it; Not saved'),
    'WK-083': (C, 'removed with an undo (D12)'), 'WK-084': (D, 'None yet'), 'WK-085': (D, 'From other pages'),
    'WK-119': (D, 'Ossian Vale'), 'WK-120': (D, 'Odile Marsh'), 'WK-121': (D, 'Kettlebridge'),
    'WK-122': types, 'WK-123': types, 'WK-124': (D, 'Tidewatch Company'), 'WK-125': types, 'WK-126': types,
    'WK-127': (D, 'An event, by two clocks'), 'WK-128': (D, 'the split-key; the ring'),
    'WK-129': (D, 'the Blackfen adder'), 'WK-130': types, 'WK-131': types,
    'IS-020': (D, 'Last seen, in the head and the facts'), 'IS-021': (D, 'Mentioned in'),
    'IS-022': (D, 'A person, previewed'), 'IS-026': (D, 'GM blocks in Odile’s text'),
    'IS-027': (D, 'Priya’s copy: no GM blocks, fetched as her'),
    'IS-029': (D, 'the facts, the timeline and the relationships each carry who can see them'),
    'IS-030': (C, 'superseded by IS-128'), 'IS-033': (B, 'the records behind Mentioned in and previews'),
    'IS-034': (D, 'A page nobody has written; Nobody has written it yet'),
    'IS-035': (D, 'Concealed in the text; A rule, previewed'),
    'IS-042': (D, 'a table and strikethrough in the text; references as numbered notes'),
    'IS-061': (D, 'A creature, from Foundry'), 'IS-063': (D, 'Without Foundry'),
    'IS-064': (D, 'From Foundry, on Ossian'), 'IS-066': (D, 'A rule, previewed'),
    'IS-083': (D, 'Nobody has written it yet'), 'IS-084': (D, 'Members, from relationships'),
    'IS-085': (D, 'Since and Until, adding a relationship'), 'IS-086': (D, 'How it sits with the others'),
    'IS-088': (D, 'Where the party stands'), 'IS-089': (D, 'The Company’s true purpose, a GM block'),
    'IS-090': (D, 'An event, by two clocks'), 'IS-091': (D, 'An event, by two clocks'),
    'IS-121': (D, 'Who has had it'), 'IS-122': (D, 'Unidentified, the GM and Priya; Identifying it'),
    'IS-123': (D, 'Made from a rules entry'), 'IS-128': (D, 'Seeing it as a player; While seeing it as Priya'),
    'IS-130': (D, 'References'), 'IS-131': (D, 'the tide tables: its domain, a new tab'),
    'IS-132': (D, 'Decided in; the one only some can read is the GM’s alone here'),
    'IS-133': (D, 'Session 2, at 0:42:10'), 'IS-134': (D, 'Concealed, as a reference'),
    'IS-147': (D, 'Decided in, back to the thread'), 'IS-156': (D, 'Talk 1'),
    'IS-201': (D, 'Read · Talk · History, with Edit and More'),
    'IS-228': (D, 'dates as the campaign’s calendar writes them'),
    'IS-235': (D, 'pronouns in the head and the preview'),
    'CA-037': (E, 'CAMP-8, lane 2'), 'CA-045': (E, 'CAMP-8, lane 2'),
    'CA-049': (D, 'Played by; Also edits it'),
    'IS-043': (E, 'WIKI-7, lane 6c'), 'IS-087': (D, 'Holdings on the map, on the group'),
    'IS-119': (E, 'WIKI-12, lane 6d'), 'PR-029': (E, 'PREP-1, lane 5'), 'TB-078': (E, 'TABLE-1, lane 4'),
    'WK-007': (D, 'a link opens its article'), 'WK-033': (C, 'results carry type and summary (WIKI-1)'),
    'WK-035': (C, 'search is in the app bar on every page (SH-1)'), 'WK-132': (C, 'each group has a colour'),
  },
  'WIKI-5': {
    'WK-044': (C, 'the History tab'), 'WK-086': (D, 'the History tab’s list'),
    'WK-087': (D, 'It did not load'), 'WK-088': (D, 'Loading'), 'WK-089': (D, 'said once; Only one version'),
    'WK-090': (D, 'each version: when, who, what and a preview, filtered per reader'),
    'WK-091': (C, 'put back with an undo (D12), by the server’s own restore'),
    'API-007': (D, 'Put back, with an undo'), 'IS-050': (D, 'Two ticked; Compared'),
    'API-005': (D, 'Deleted articles (WIKI-18)'), 'API-006': (D, 'Put it back, in Deleted articles'),
    'IS-201': (D, 'the History tab'),
  },
  'WIKI-6': {
    'TB-081': (D, 'Choosing a session; While a session is played'), 'TB-082': (D, 'Add to the shelf; Adding'),
    'TB-083': (D, 'Added; Not added'), 'TB-084': (D, 'No session coming up'),
    'WK-013': (E, 'CAMP-6, lane 2c'), 'WK-014': (E, 'CAMP-6, lane 2c'), 'WK-015': (E, 'CAMP-6, lane 2c'),
    'WK-018': (E, 'CAMP-6, lane 2c'),
    'WK-042': (C, 'Edit beside the tabs; a player has it on their own character'),
    'WK-043': (D, 'Add to a session’s shelf…'), 'WK-045': (D, 'Rephrase it'), 'WK-046': (D, 'Write a backstory'),
    'WK-047': (D, 'Write a stat block'), 'WK-048': (D, 'With a draft waiting'),
    'WK-049': (C, 'Deleted, with an undo (D12); Not deleted, on the page'),
    'WK-050': (D, 'Rephrase; A backstory; A stat block'), 'WK-051': (D, 'Directions'),
    'WK-052': (D, 'Starting; It did not start'),
    'IS-279': (D, 'Send to Foundry as a journal page'), 'IS-280': (D, 'No Foundry'),
    'IS-281': (D, 'Send to Foundry, on a person'), 'IS-283': (D, 'During a session: the live scene'),
    'IS-284': (D, 'On a person: the actor directory'),
    'IS-285': (C, 'Sending; Sent; Nobody has Foundry open; Foundry refused it: on the page, not toasts (IS-369)'),
    'IS-286': (D, 'Push the update to Foundry'), 'IS-287': (D, 'Pushing an update'),
    'IS-288': (D, 'Changed since it was sent'),
    'CA-099': (D, 'Convert the stats, from More (D5)'),
    'CA-100': (C, 'D5: one page at a time from More; the list is a Prep tool'),
    'IS-060': (D, 'Merging two pages'), 'IS-201': (D, 'More, beside the tabs'),
  },
  'WIKI-17': {'IS-051': (D, 'Recent changes, the GM’s and Priya’s; Nothing yet')},
  'WIKI-18': {'API-005': (D, 'Two pages waiting; Nothing deleted'), 'API-006': (D, 'Putting one back; Put back; Not put back')},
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
