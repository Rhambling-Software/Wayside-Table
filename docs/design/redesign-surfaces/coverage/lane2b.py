"""Lane 2b backfill: every Settings placement (CAMP-9 to CAMP-17) in the catalogue, classified.

Lane 2 draws the Settings frame and first drew General (CAMP-9) and Discord (CAMP-12); lane 2b
draws the other seven and finishes those two. Both pages count here.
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
was = (D, 'drawn in the first draw (audit 2026-09-18)')
A = {
  'CAMP-9': {
    'CA-016': (C, 'D45: a member reads the name on This week, in the About card drawn here too'),
    'CA-017': (D, 'the About card; with no system, the line goes'), 'CA-018': (D, 'the registry-match nudge'),
    'CA-019': (D, 'the About card; with no description, it goes'), 'CA-021': was, 'CA-051': (D, 'Name'),
    'CA-052': (D, 'linked; the systems, loading; a server with no systems yet'), 'CA-053': (D, 'What it is about'),
    'CA-059': (D, 'the timezone; not set'), 'CA-060': (D, 'Three reminders set: the last one'),
    'CA-075': (D, 'Saving, and not saved'), 'CA-099': was,
    'CA-100': (D, 'the list; loading; nothing to convert; would not load; starting one'), 'CA-101': was,
    'CA-216': (D, 'the systems, loading; a server with no systems yet'), 'CA-217': was,
    'IS-199': (D, 'the Settings index says whose each section is'), 'IS-215': (X, 'speculative'),
    'IS-310': (D, 'the Contents opens into the nine'),
    'CA-011': (E, 'CAMP-1, lane 2'), 'CA-062': (D, 'Close a time vote after'), 'CA-063': (D, 'Fewest players'),
    'IS-355': (E, 'CAMP-1, lane 2 (D45)'),
    'IS-461': (B, 'levels by XP or by milestone (D204): a Settings field, not drawn; built in lane 11 PR 16 (drawn on WIKI-19 in the sheet)'),
  },
  'CAMP-10': {
    'CA-218': was, 'CA-219': (D, 'Expired, Used up, No longer works'), 'CA-220': was, 'CA-221': was, 'CA-222': was,
    'CA-223': (D, 'Making a link'), 'CA-224': (D, 'Nothing yet'), 'CA-226': (D, 'Loading the links; They would not load'),
    'CA-012': (E, 'CAMP-1, lane 2'), 'CA-026': (E, 'CAMP-8, lane 2: Invite players, opened'),
    'CA-031': (E, 'CAMP-8, lane 2'), 'CA-032': (D, '2 people are waiting now'), 'CA-225': (E, 'CAMP-8, lane 2'),
  },
  'CAMP-11': {
    'CA-030': (D, 'Hand it on; Offering'), 'IS-195': (D, 'the hosted line; Priya, offered it with no free slot'),
    'API-015': (E, 'ADMIN-2, lane 7'), 'CA-005': (E, 'SH-8, lane 2'), 'CA-006': (E, 'SH-8, lane 2'),
    'CA-007': (D, 'An offer already out'), 'CA-029': (D, 'lane 2: Hand over ownership'),
    'CA-035': (E, 'CAMP-8, lane 2: the owner badge'), 'CA-040': (D, 'Run by; lane 2: Make GM / Remove GM'),
    'IS-383': (D, 'Two GMs, on a hosted server (D57)'),
  },
  'CAMP-12': {
    'CA-054': (D, 'Webhook'), 'CA-055': (D, 'Testing the webhook; The webhook worked; deleted in Discord'),
    'CA-056': (D, 'Leave it blank to post by webhook only; Webhook only'), 'CA-057': (D, 'ends in a letter'),
    'IS-395': (D, 'Webhook only: without a webhook either, nothing is posted anywhere — no server-wide fallback (D67)'),
    'IS-455': (E, 'lane8.html ?only=voice, lane 10: the Voice channel setting (D159)'),
    'IS-457': (E, 'lane8.html ?only=voice, lane 10: the server and channel pickers (D226)'),
    'IS-458': (E, 'lane8.html ?only=voice, lane 10: the pickers’ states and the typed fallback (D226)'),
    'CA-058': (D, 'Testing the channel; The bot cannot see the channel'), 'CA-061': (D, 'Post when someone votes'),
    'EX-038': (B, 'the delivery status behind the SH-8 banner'),
    'CA-008': (E, 'SH-8, lane 2'), 'CA-013': (E, 'CAMP-1, lane 2'), 'CA-060': (E, 'CAMP-9'), 'CA-068': (E, 'CAMP-13'),
  },
  'CAMP-13': {
    **{k: was for k in ['CA-064', 'CA-065', 'CA-066', 'CA-067', 'CA-068', 'CA-069', 'CA-070', 'CA-071', 'CA-074',
                        'CA-078', 'CA-079', 'CA-080', 'CA-081', 'CA-082', 'CA-085', 'CA-087', 'CA-088', 'CA-090']},
    'CA-073': (D, "The instance's; Bin it; Keep for; Keep it, where there is no cap"),
    'CA-076': (D, 'Loading; switched off (D25)'), 'CA-077': (D, "This campaign's own / The instance's"),
    'CA-083': (D, "answered; would not answer; cannot do everything; no Test while it is the instance's"),
    'CA-084': (D, "both pills"), 'CA-086': (D, 'Remove the key, on the transcriber'),
    'CA-089': (D, "the transcriber's Test it"), 'CA-091': (D, 'Saving; Saved; Not saved'),
    'IS-312': (D, "Using the instance's; own; At the cap"),
    'IS-313': (D, 'transcripts; audio; both; nothing old enough'),
    'IS-314': (D, 'never set up here; switched off; switched back on'),
    'AD-075': was, 'CA-072': (E, 'CAMP-6, lane 2c'), 'IS-311': was,
    'IS-440': (E, 'the recording start window (D123), added on review; built with lane 5, #731'),
    **{k: (E, 'lane8.html ?only=testbot, lane 10: Test the bot (D124, D149, D150)') for k in ['IS-443', 'IS-444', 'IS-445', 'IS-446', 'IS-447']},
  },
  'CAMP-14': {
    'IS-053': (D, 'Who may edit'), 'IS-227': (X, 'speculative'),
    'IS-046': (E, 'WIKI-7, lane 6'), 'IS-088': (D, 'Reputation: the levels'),
  },
  'CAMP-15': {
    **{k: was for k in ['AD-142', 'AD-143', 'AD-145', 'AD-148', 'CA-102', 'CA-104', 'CA-105', 'CA-106', 'CA-107',
                        'CA-108', 'CA-110', 'CA-112', 'CA-113', 'CA-115', 'CA-116', 'IS-179', 'IS-181', 'IS-182',
                        'IS-184', 'AD-149', 'AD-150', 'IS-185', 'IS-392']},
    'AD-144': (D, 'Nothing loaded yet; Loading the list; The list would not load'),
    'AD-146': (D, 'Export and Remove; Removing a pack'), 'AD-147': (D, 'the load form, in each of its states'),
    'CA-103': (D, 'the pack rows; Nothing loaded yet'), 'CA-109': (D, 'Removing a pack'),
    'CA-111': (D, 'An administrator turning one off'), 'CA-114': (D, 'From a web address'),
    'CA-117': (C, 'two choices: at campaign scope Default is GM only'),
    'CA-118': (D, 'Fetching the affirmation; The wording changed'),
    'CA-119': (D, 'Importing; Loaded; Loading in the background'),
    'CA-120': (D, 'It would not load; The wording changed'), 'IS-315': (D, "no licence; A licence the GM gave it"),
  },
  'CAMP-16': {
    'IS-268': was, 'IS-269': was, 'IS-270': was, 'IS-271': was,
    'IS-321': (D, 'Scenes and maps: paired, not paired, missing; not connected'),
  },
  'CAMP-17': {
    'CA-022': (D, 'Exporting'), 'CA-023': (D, 'Archiving; Archiving, once confirmed; Once it is archived'),
    'CA-024': (D, 'Delete the campaign'), 'CA-198': was, 'CA-199': was,
    'CA-200': (D, 'Making the copy, inside the dialog'), 'CA-201': was,
    'CA-202': (D, 'Deleting; It was not deleted'), 'IS-188': was, 'IS-224': was, 'IS-225': was, 'IS-226': was,
    'CA-009': (E, 'SH-8, lane 2'), 'IS-199': (D, 'Archive, export & delete says whose'), 'SH-144': (E, 'HOME-5, lane 1b'),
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
