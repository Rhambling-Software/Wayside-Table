"""Lane 8: every placement outside the web app (EXT-1 to EXT-8), classified.

EXT-8 (Foundry) has no rows: nothing is written there yet, and the surface is checked for staying empty.

Lane 10's build (#736) drew its new rows on this page too, 26 September: Test the bot (D124, D149, D150), the two
pages an email opens (D154, D155), the grid's Discord DMs (D151, D161), the voice channel (D159) and an announcement
nobody could post (D171). Those placed on other lanes' surfaces (CAMP-12, CAMP-13, SESS-2, TABLE-4, HOME-6) are
classified there as elsewhere, and listed in HERE below, which checks they are still placed where this page says.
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
toGM = (C, 'D151: it is the GM’s, so it goes to the GM’s bell and a DM by her settings; the channel only when no GM can get it by DM')
link = (D, '/link, its direct message, and the mention when direct messages are closed')
SPEC = 'PUB-9: the browser pages a stale or used link opens'
D96 = (C, 'D96: nothing reaches Discord before the GM approves the summary; the accuracy check moved into Quest Board')
unposted = (D, 'the private replies to /record start, and the post in the voice channel’s chat (D171, ?only=unannounced)')
where = (D, 'Where on a post, a DM and a calendar event, and without a voice channel (D159, ?only=voice)')
A = {
  'EXT-1': {
    'EX-001': (D, '/help'), 'EX-002': (D, '/next'), 'EX-003': (D, '/quests'), 'EX-004': (D, '/recap 13'),
    'EX-005': (D, '/history'), 'EX-006': (D, '/note, for you and the GM (D97); and not linked'),
    'EX-007': (D, '/ask, with the sessions it drew on (D163)'),
    'EX-008': link, 'EX-009': (D, '/unlink'),
    'EX-010': (D, '/record start, and the channel being told (D171 when it cannot be)'),
    'EX-011': (D, 'choosing the session: only what can record (D10, D123)'),
    'EX-012': (D, '/record stop'), 'EX-018': (D, 'the bot’s status: Recording · /help (D158)'),
    'IS-289': matrix, 'IS-290': matrix,
    'EX-016': (E, 'TABLE-4, lane 4: live recording status, in the app'),
    'IS-450': unposted,
  },
  'EXT-2': {
    'EX-013': (D, 'Stopped at the limit'),
    'EX-014': (D, 'Handed over; Nothing captured; Already transcribed; unreachable; a problem'),
    'EX-015': (D, 'the three outcomes after a restart'), 'EX-017': (D, 'Joining a server'),
    'EX-019': (D, 'Proposed, with a poll'), 'EX-020': (D, 'A time added'),
    'EX-021': (D, 'the poll, once it is decided'), 'EX-022': (D, 'Confirmed'),
    'EX-026': (D, 'A reminder'), 'EX-027': (D, 'Nudging who has not voted'),
    'EX-028': (D, 'Cancelled'), 'EX-029': (D, 'Played'), 'EX-030': toGM, 'EX-031': toGM,
    'EX-032': (D, 'A card revealed; a handout shown (D61)'), 'EX-033': D96,
    'EX-034': toGM, 'EX-035': (D, 'Approved, carrying the summary (D96)'),
    'EX-036': (D, 'Checking the connection, from the campaign’s settings (D67)'),
    'EX-037': (D, 'The count so far; and the webhook’s plain text'),
    'TB-048': (E, 'TABLE-1, lane 4: the reveal’s “Show on” choice'),
    'IS-448': (D, 'a test’s announcement, and Afterwards (?only=testelse)'),
    'IS-450': unposted, 'IS-456': where,
  },
  'EXT-3': {
    'EX-023': (D, 'In, and maybe'), 'EX-024': (D, 'A vote counted; Taking one off'),
    'EX-025': D96,
    'EX-019': (D, 'the poll it reacts to (EXT-2)'), 'EX-020': (D, 'the poll it reacts to (EXT-2)'),
    'EX-022': (D, 'the confirmation it reacts to (EXT-2)'), 'EX-033': D96,
    'IS-289': matrix,
  },
  'EXT-4': {
    'IS-167': (D, 'A notification, by direct message: the bell’s line, the time and Where (D152)'),
    'IS-211': (D, 'Raising a concern, anonymously (D160)'),
    'EX-008': link, 'EX-047': (E, SPEC), 'EX-048': (E, SPEC),
    'IS-213': (D, 'After a session, a star and a wish: the player’s choice (D161)'), 'IS-289': matrix, 'IS-290': matrix,
    'IS-453': (D, 'the grid’s DM column, the DMs it sends (?only=dmgrid)'), 'IS-456': where,
  },
  'EXT-5': {
    'EX-039': (D, 'The recap, once approved (D162)'), 'EX-040': (D, 'On: a campaign with no bot (D153)'),
    'EX-041': (D, 'A reminder'),
    'EX-042': (D, 'A calendar invite, asking for no replies (D155); and cancelled'), 'EX-043': (D, 'The test'),
    'IS-168': (D, 'email as one of the places a notification goes'),
    'IS-451': (D, 'Stop these emails, in each of its states (?only=emaillinks)'),
    'IS-452': (D, 'Are you in?, in each of its states (?only=emaillinks)'),
  },
  'EXT-6': {
    'EX-044': (D, 'One session, added; cancelled; and no time yet'),
    'EX-045': (D, 'The feed; and a revoked feed'),
    'EX-042': (D, 'the invite email (EXT-5)'),
    'EX-046': (E, 'HOME-5, lane 1b: making and revoking the feed'),
    'SH-133': (E, 'HOME-5, lane 1b: the calendar-invite toggle'),
    'SH-161': (E, 'HOME-5, lane 1b: subscribing to the feed'),
    'IS-456': where,
  },
  'EXT-7': {
    'EX-050': (D, 'On a home screen'), 'EX-051': (D, 'Opening, straight to Home'),
    'EX-052': (B, 'the theme is right before the first paint: nothing to see'),
    'EX-053': (D, 'Offline'), 'EX-054': (D, 'A new version is ready (D13)'),
    'EX-055': (D, 'Offline: none of your own data is kept on the device'),
  },
  'EXT-8': {},
}
# Drawn on this page, placed on another lane's surface and classified there as elsewhere. Not exhaustive of those
# surfaces: it checks only that each row is still placed where this page draws it.
HERE = {
  'CAMP-13': {k: 'Test the bot (?only=testbot)' for k in ['IS-443', 'IS-444', 'IS-445', 'IS-446', 'IS-447']},
  'CAMP-12': {'IS-455': 'the Voice channel setting (?only=voice)', 'IS-457': 'the pickers (D226, ?only=voice)',
              'IS-458': 'the pickers’ states (D226, ?only=voice)'},
  'SESS-2': {'IS-449': 'Test the bot while the window is shut (?only=testelse)'},
  'TABLE-4': {'IS-449': 'a test holding the bot (?only=testelse)', 'IS-450': 'the warning on the panel (?only=unannounced)'},
  'HOME-6': {'IS-453': 'the DM column, the star and wish (?only=dmgrid)', 'IS-454': 'Discord can’t reach you (?only=dmgrid)'},
}
n = collections.Counter(); unc = []; extra = []
for sid, cls in A.items():
    rows, also = surface(sid)
    ids = rows + also
    for rid in ids:
        if rid not in cls: unc.append((sid, rid))
        else: n[cls[rid][0]] += 1
    extra += [(sid, k) for k in cls if k not in ids]
for sid, cls in HERE.items():
    rows, also = surface(sid)
    extra += [(sid, k) for k in cls if k not in rows + also]
    n['drawn here, placed elsewhere'] += len(cls)
assert not unc, unc
assert not extra, extra
print(dict(n), 'total', sum(n.values()), '- unclassified: none')
