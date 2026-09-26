"""Lane 6c: every placement on the wiki's writing surfaces (WIKI-7 to WIKI-10, WIKI-16), classified.

Lane 6 is split four ways: 6a talking (lane6.py), 6b reading the wiki (lane6b.py), 6c writing it (this script),
and 6d the party, quests, the map, handouts and the rules.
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
kinds = {k: (D, 'Kind: the thirteen types, grouped by the six groups') for k in ['WK-%d' % n for n in range(119, 132)]}
prep = (E, 'PREP-2, lane 5')
A = {
  'WIKI-7': dict(kinds, **{
    'IS-415': (E, 'WIKI-19, lane 9'),
    'IS-441': (B, 'D199: a new page opened from a session note — its text, the session named; the note’s audience becomes the block’s'),
    'IS-399': (D, 'A name already taken: Kettlebridge (town), the boat renamed; The bare name, afterwards (D72)'),
    'WK-092': (D, 'Can’t edit this one'), 'WK-093': (D, 'the page’s fields, above the text'),
    'WK-094': (D, 'Kind, grouped'), 'WK-095': (D, 'Name'), 'WK-096': (D, 'Pronouns'),
    'WK-097': (C, 'D58: the side-by-side editor'),
    'WK-098': (C, 'bold and italic, with strikethrough; underline is not Markdown, and goes'),
    'WK-099': (D, 'Heading'), 'WK-100': (D, 'Bulleted and numbered lists'), 'WK-101': (D, 'Web link'),
    'WK-102': (D, 'Picture, or paste one'), 'WK-103': (D, 'Table'),
    'WK-104': (C, 'IS-028: a GM block in the text'), 'WK-105': (C, 'IS-127: a block for the character’s player'),
    'WK-106': (D, 'Links you could add'), 'WK-107': (D, 'Link it; Not this one'),
    'WK-108': (D, 'Look again; None to add; The rest set aside'),
    'WK-109': (D, 'Cancel and Save; Saving; Saved; Not saved'),
    'WK-110': (D, 'Stat block, in the editor'), 'WK-111': (D, 'The stat block: grouped, with its version'),
    'WK-112': (D, 'numbers, a choice, a checkbox, text and rows'), 'WK-113': (D, 'Who sees it'),
    'WK-114': (C, 'A field out of range, fixed before the page’s one Save'),
    'WK-115': (D, 'Deleting the stat block'), 'WK-116': (D, 'Stats for another system'),
    'WK-117': (D, 'An older version of the stat block'), 'WK-118': (D, 'A kind with no stat block'),
    'IS-028': (D, 'Moved from the notes box'),
    'IS-032': (D, '[[Bastian Crowe|Bastian]] and [[Kettlebridge#The Assay Office]] in the text'),
    'IS-036': (D, 'Renaming'), 'IS-037': (D, 'Renaming: also change the 6 pages'),
    'IS-038': (D, 'side by side; Write and Preview on a phone'), 'IS-039': (D, 'the toolbar'),
    'IS-040': (D, 'the highlighted text; shortcuts in the toolbar’s labels'), 'IS-041': (D, '[[Kettle'),
    'IS-043': (D, 'Embedding in a page'), 'IS-044': (D, 'Pasting a picture; Too big to upload'),
    'IS-045': (D, 'Pasting from a document'), 'IS-046': (D, 'The templates; a new page starts from one'),
    'IS-047': (D, 'Kept on this device as you type; Leaving with changes'),
    'IS-048': (D, 'On a phone: one section'), 'IS-049': (D, 'Someone else saved'),
    'IS-062': (D, 'Importing from Foundry; The wrong file'), 'IS-125': (D, 'Choosing who: lane 6a’s picker'),
    'IS-126': (D, 'Choosing who: characters first'), 'IS-127': (D, 'A block for Ossian’s player'),
    'IS-129': (D, 'the text and the preview both say who a block is for'),
    'IS-026': (D, 'GM blocks, hatched in the text and labelled in the preview'),
    'IS-042': (D, 'the preview: headings, lists, strikethrough, a quote'),
    'IS-148': (E, 'CAMP-20, lane 6a'), 'WK-019': (E, 'CAMP-6, lane 2c'), 'WK-020': (E, 'CAMP-6, lane 2c'),
    'WK-040': (D, 'the app bar: Wiki › People › Odile Marsh › Edit'), 'WK-042': (E, 'WIKI-6, lane 6b'),
  }),
  'WIKI-8': dict(kinds, **{
    'WK-004': (C, 'New, on a group’s page; the wiki’s own sidebar goes (lane 6b)'),
    'WK-011': (C, 'the same New, on a phone too'),
    'WK-041': (C, 'a new page starts from a group or a dashed link, not an article’s header'),
    'WK-133': (D, 'Opening; Would not open'), 'WK-134': (D, 'A player, where only Dana writes'),
    'WK-135': (D, 'the app bar: Wiki › People › New page'), 'WK-136': (D, 'the page’s heading'),
    'WK-137': (C, 'Changing the kind keeps what was written'), 'WK-138': (D, 'Name; A name already taken'),
    'WK-139': (D, 'Pronouns'), 'WK-140': (C, 'the editor, started from the kind’s template'),
    'WK-141': (D, 'Links you could add, as in WIKI-7'), 'WK-142': (D, 'Look again; None to add, as in WIKI-7'),
    'WK-143': (C, 'IS-028: a GM block, in the template'), 'WK-144': (C, 'IS-127: a block for the character’s player'),
    'WK-145': (C, 'The facts, on every kind of page'), 'WK-146': (D, 'Fact and Value'),
    'WK-147': (D, 'Who sees it, From, Until, Remove'), 'WK-148': (C, 'Timeline, on every kind of page'),
    'WK-149': (D, 'In the world, What happened'), 'WK-150': (D, 'Learned in, Who sees it, Remove'),
    'WK-151': (D, 'Not created'), 'WK-152': (D, 'Create the page; Creating; Cancel'),
    'WK-153': (B, 'a field no control sets: a bug to fix, with nothing to draw'),
    'IS-034': (D, 'From a dashed link'),
    'PR-095': prep, 'PR-101': prep, 'PR-110': prep, 'PR-121': prep, 'PR-128': prep, 'PR-134': prep, 'PR-140': prep,
  }),
  'WIKI-9': {
    'WK-154': (D, 'Opening, and would not open'), 'WK-155': (D, 'A player'), 'WK-156': (D, 'No draft'),
    'WK-157': (D, '‹ back to the page'), 'WK-158': (D, 'each kind’s label, heading and line; Every kind'),
    'WK-159': (D, 'Being written, with its round'), 'WK-160': (D, 'Stopped waiting'),
    'WK-161': (D, 'A check that did not get through'), 'WK-162': (D, 'Check again'),
    'WK-163': (D, 'Too soon to start over'),
    'WK-164': (C, 'It did not finish: said in plain words, not the raw error (IS-370)'),
    'WK-165': (D, 'Nothing to convert'), 'WK-166': (D, 'Ready · round 2'),
    'WK-167': (D, 'Approving did not go through'), 'WK-168': (D, 'The page’s text, unchanged'),
    'WK-169': (D, 'The page now, and the draft'), 'WK-170': (D, 'Name and The text'),
    'WK-171': (D, 'Kept on this device as you type'), 'WK-172': (D, 'Converting stats, with how sure it is'),
    'WK-173': (D, 'Nothing mapped'), 'WK-174': (D, 'The field names did not load'),
    'WK-175': (D, 'A stat block, as rows; No rows written'), 'WK-176': (D, 'Send it back'),
    'WK-177': (D, 'Throwing it away'), 'WK-178': (D, 'Back to the page'),
    'WK-179': (D, 'each kind’s Approve says what it does'),
    'WK-192': (D, 'An update from a session: where Review the merge… lands'),
    'CA-101': (E, 'CAMP-9, lane 2b; D5 moved it to More (lane 6b)'), 'IS-002': (D, 'the four stages'),
    'PR-101': prep, 'PR-121': prep, 'PR-141': prep, 'TB-058': (D, 'Promoted from the shelf'),
    'WK-048': (E, 'WIKI-6, lane 6b'), 'WK-053': (E, 'WIKI-3, lane 6b'),
  },
  'WIKI-10': {
    'SE-054': (E, 'SESS-4, lane 3'),
    'WK-005': (C, 'the Contents: Running it › Suggested wiki updates, with its count'),
    'WK-012': (C, 'the same, in a phone’s Contents'),
    'WK-017': (D, 'The count could not be read'), 'WK-180': (D, 'Loading, and would not load'),
    'WK-181': (D, 'A player'), 'WK-182': (D, 'the app bar: Wiki › Suggested wiki updates'),
    'WK-183': (D, 'Suggested wiki updates · 7'), 'WK-184': (D, 'the line under it, and what Update means'),
    'WK-185': (D, 'Nobody’s Bridge toll-house is in the wiki'), 'WK-186': (D, 'Nothing waiting'),
    'WK-187': (D, 'Pages · 5'), 'WK-188': (D, 'kind, Update, type and title'),
    'WK-189': (D, 'Merged into The Drowned Halls for you to read first'), 'WK-190': (D, 'the text'),
    'WK-191': (D, 'Add it'), 'WK-193': (D, 'Editing first; Edits not saved'), 'WK-194': (D, 'Discarding one'),
    'WK-195': (D, 'It was not added'), 'WK-196': (D, 'Adding one'), 'WK-197': (D, 'Relationships · 2'),
    'WK-198': (D, 'from, how, to, and the other way'), 'WK-199': (D, 'Add it; Discard'),
    'IS-002': (D, 'where each session’s suggestions stand'),
    'IS-054': (D, 'Priya suggests; A player, where players suggest'), 'IS-203': (D, 'the whole queue'),
    'CA-181': (C, 'the Contents: Suggested wiki updates, with its count'), 'CA-185': (E, 'CAMP-6, lane 2c'),
    'SE-053': (E, 'SESS-4, lane 3'), 'SE-063': (E, 'SESS-4, lane 3'), 'SE-097': (E, 'SESS-3, lane 3'),
    'SH-045': (E, 'HOME-1, lane 1b'), 'WK-192': (D, 'Review the merge…'),
  },
  'WIKI-16': {
    'IS-055': (D, 'Wanted pages'), 'IS-056': (D, 'Unlinked mentions'), 'IS-057': (D, 'Possible duplicates'),
    'IS-058': (D, 'Orphans'), 'IS-059': (D, 'Stale'),
    'IS-060': (D, 'Merge or Keep both, on a possible duplicate; the merge itself is WIKI-6’s'),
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
