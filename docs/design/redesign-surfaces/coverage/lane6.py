"""Lane 6a: every placement on the talking surfaces (CAMP-18 to CAMP-20, WIKI-4, SESS-6), classified.

Lane 6 is split four ways: 6a draws talking and the one audience picker the wiki reuses; 6b to 6d
draw the wiki. This script covers 6a's five surfaces only.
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
rumour = (C, "superseded by #654's Rumour thread type (IS-136), drawn in CAMP-19 and CAMP-20")
A = {
  'CAMP-18': {
    'IS-204': (D, 'the Contents entry, for a player and for the GM (D2)'),
    'IS-207': (D, 'Lines and Veils, read by everyone; Edit, Remove and Add for the GM; Nothing agreed yet'),
    'IS-208': (D, 'Suggest something, anonymously; Suggesting; Sent'),
    'IS-209': (D, 'Waiting for you: Add as a veil / Add as a line / Dismiss; Dismissing one; Adding one'),
    'IS-212': (D, 'the count of 2 on the Contents and on Waiting for you'),
    'IS-017': (D, 'Sent: a spoken word counts as much; the foot: anyone can stop a scene by saying so'),
    'IS-210': (D, 'Flagging a concern, from the session page, into the same queue'),
  },
  'CAMP-19': {
    'IS-135': (D, 'Question, open and Answered, on the board; the form, A question'),
    'IS-137': (D, 'Discussion on the board; the form, A discussion'),
    'IS-139': (D, 'the split-key question, about nothing in particular'),
    'IS-140': (D, 'The GM, asking two players; the question Dana asked Tomás and Ines'),
    'IS-141': (D, 'the form: a player starts at Just you and the GM (D174); the picker (#593)'),
    'IS-106': rumour,
    'IS-136': (D, 'A rumour: the form, tied to a quest, and its row on the board'),
    'IS-157': (D, 'Discussions on the Contents, with its count'),
  },
  'CAMP-20': {
    'IS-142': (D, 'Widening a thread; Narrowing one'),
    'IS-143': (D, 'the replies, oldest first, and the reply box (D59)'),
    'IS-144': (D, 'Notes for fewer people: as Priya sees one; Writing one'),
    'IS-145': (D, 'Refused'),
    'IS-146': (D, 'Making an answer canon: a new article, or a section of one'),
    'IS-148': (D, 'A private answer, made canon'),
    'IS-149': (D, 'Follow / Following on every thread'),
    'IS-154': (D, 'Moderation: the menus; A hidden post; Locked; Deleting a post'),
    'IS-106': rumour,
    'IS-126': (D, 'the picker: players first on a note, characters first for the wiki'),
    'IS-140': (D, 'the question Dana asked only Tomás and Ines'),
    'IS-141': (D, 'Who can see this, a control on the thread for Dana'),
    'IS-155': (D, 'A rumour, the GM view; Confirmed; Denied'),
    'IS-481': (D, 'Opened with two unread: a dot and New on each, a line above the first (#1020)'),
  },
  'WIKI-4': {
    'IS-138': (D, "the Tidewatch Ledger's Talk tab"),
    'IS-135': (D, 'the open and the answered question about the ledger'),
    'IS-137': (D, "a discussion, on the session's Talk tab: the same list"),
    'IS-143': (D, 'a row opens the same thread as the board (CAMP-20)'),
    'IS-481': (D, 'CAMP-20: the unread posts marked when a thread opens (#1020)'),
    'IS-156': (D, 'Talk 1: the one open question'),
    'IS-201': (D, 'Read · Talk · History, and More'),
  },
  'SESS-6': {
    'IS-202': (D, "Session 13's Talk tab, beside Read and Review (D32)"),
    'IS-135': (D, 'the same list, filtered to the session'),
    'IS-137': (D, 'the manifest discussion'),
    'IS-138': (D, "Session 13's Talk tab"),
    'IS-143': (D, 'a row opens the same thread as the board (CAMP-20)'),
    'IS-481': (D, 'CAMP-20: the unread posts marked when a thread opens (#1020)'),
    'IS-156': (D, 'Talk 1'),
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
