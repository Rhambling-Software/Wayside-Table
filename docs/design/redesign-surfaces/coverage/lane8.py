"""Lane 8: every placement outside the web app (EXT-1 to EXT-8), classified.

EXT-8 (Foundry) has no rows: nothing is written there yet, and the surface is checked for staying empty.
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
matrix = (X, 'Matrix and Element Call: speculative, said so and not drawn')
toGM = (C, 'proposed: it is the GM’s, so it goes to the GM by direct message where they have linked Discord')
link = (D, '/link, its direct message, and the mention when direct messages are closed')
SPEC = 'PUB-9: the browser pages a stale or used link opens'
A = {
  'EXT-1': {
    'EX-001': (D, '/help'), 'EX-002': (D, '/next'), 'EX-003': (D, '/quests'), 'EX-004': (D, '/recap 13'),
    'EX-005': (D, '/history'), 'EX-006': (D, '/note; and not linked'), 'EX-007': (D, '/ask, with where it came from'),
    'EX-008': link, 'EX-009': (D, '/unlink'),
    'EX-010': (D, '/record start, and the channel being told'), 'EX-011': (D, 'choosing the session'),
    'EX-012': (D, '/record stop'), 'EX-018': (D, 'the bot’s status'),
    'IS-289': matrix, 'IS-290': matrix,
    'EX-016': (E, 'TABLE-4, lane 4: live recording status, in the app'),
  },
  'EXT-2': {
    'EX-013': (D, 'Stopped at the limit'),
    'EX-014': (D, 'Handed over; Nothing captured; Already transcribed; unreachable; a problem'),
    'EX-015': (D, 'the three outcomes after a restart'), 'EX-017': (D, 'Joining a server'),
    'EX-019': (D, 'Proposed, with a poll'), 'EX-020': (D, 'A time added'),
    'EX-021': (D, 'the poll, once it is decided'), 'EX-022': (D, 'Confirmed'),
    'EX-026': (D, 'A reminder'), 'EX-027': (D, 'Nudging who has not voted'),
    'EX-028': (D, 'Cancelled'), 'EX-029': (D, 'Played'), 'EX-030': toGM, 'EX-031': toGM,
    'EX-032': (D, 'A card revealed; a handout shown (D61)'), 'EX-033': (D, 'The summary is ready'),
    'EX-034': toGM, 'EX-035': (D, 'Approved'), 'EX-036': (D, 'Checking the connection'),
    'EX-037': (D, 'The count so far; and the webhook’s plain text'),
    'TB-048': (E, 'TABLE-1, lane 4: the reveal’s “Show on” choice'),
  },
  'EXT-3': {
    'EX-023': (D, 'In, and maybe'), 'EX-024': (D, 'A vote counted; Taking one off'),
    'EX-025': (D, 'How good was the summary'),
    'EX-019': (D, 'the poll it reacts to (EXT-2)'), 'EX-020': (D, 'the poll it reacts to (EXT-2)'),
    'EX-022': (D, 'the confirmation it reacts to (EXT-2)'), 'EX-033': (D, 'the summary it reacts to (EXT-2)'),
    'IS-289': matrix,
  },
  'EXT-4': {
    'IS-167': (D, 'A notification, by direct message'), 'IS-211': (D, 'Raising a concern'),
    'EX-008': link, 'EX-047': (E, SPEC), 'EX-048': (E, SPEC),
    'IS-213': (D, 'After a session, a star and a wish'), 'IS-289': matrix, 'IS-290': matrix,
  },
  'EXT-5': {
    'EX-039': (D, 'The recap'), 'EX-040': (D, 'On: a campaign with no bot'), 'EX-041': (D, 'A reminder'),
    'EX-042': (D, 'A calendar invite; and cancelled'), 'EX-043': (D, 'The test'),
    'IS-168': (D, 'email as one of the places a notification goes'),
  },
  'EXT-6': {
    'EX-044': (D, 'One session, added; cancelled; and no time yet'),
    'EX-045': (D, 'The feed; and a revoked feed'),
    'EX-042': (D, 'the invite email (EXT-5)'),
    'EX-046': (E, 'HOME-5, lane 1b: making and revoking the feed'),
    'SH-133': (E, 'HOME-5, lane 1b: the calendar-invite toggle'),
    'SH-161': (E, 'HOME-5, lane 1b: subscribing to the feed'),
  },
  'EXT-7': {
    'EX-050': (D, 'On a home screen'), 'EX-051': (D, 'Opening, straight to Home'),
    'EX-052': (B, 'the theme is right before the first paint: nothing to see'),
    'EX-053': (D, 'Offline'), 'EX-054': (D, 'A new version is ready (D13)'),
    'EX-055': (D, 'Offline: none of your own data is kept on the device'),
  },
  'EXT-8': {},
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
