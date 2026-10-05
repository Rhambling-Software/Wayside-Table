"""Lane 7: every placement on the instance's Admin surfaces (ADMIN-1 to ADMIN-15), classified.

ADMIN-12 (Plans & entitlements) has no rows yet; it is drawn as a placeholder and checked for staying empty.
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
typed = (C, 'Tests what is typed, saved or not; today the test appears only after a save')
bin_ = (C, 'D8: The bin keeps audio for, beside the audio it holds')
health = (E, 'ADMIN-14, this lane: Instance health')
A = {
  'ADMIN-1': {
    'AD-001': (C, 'IS-377: a non-administrator is told so, not sent away without a word'),
    'AD-002': (C, 'D21: Admin in Home’s Contents; the bar reads Admin › the section'),
    'AD-003': (C, 'D21: the ten tabs become the Contents sub-list and an index'),
    'AD-004': (D, 'Name, Email, Last here, Joined, the role'), 'AD-005': (D, 'Ade, with account adeola under it'),
    'AD-006': (D, 'Administrator'), 'AD-007': (D, 'a row opened, one at a time (▸/▾)'),
    'AD-008': (D, 'Priya’s campaigns: Campaign, Role, Joined, Came to; loading; none; would not load'),
    'AD-009': (D, 'Make administrator; Remove administrator; nothing on your own row'),
    'AD-010': (D, 'It did not change, above the list'), 'AD-011': (D, 'Delete, not on your own row'),
    'AD-012': (D, 'cannot be undone; credited to “Deleted user”'), 'AD-013': (D, 'Type Wes to confirm; Not typed yet'),
    'AD-014': (D, 'Owns a campaign: each, with Hand it on…'), 'AD-015': (D, 'It did not go'),
    'AD-016': (D, 'Cancel'), 'AD-017': (D, 'Deleting…'),
    'IS-397': (D, 'Owner on Dana’s row; The owner’s row, as Tomás sees it; Handing the server on (proposed)'),
    'IS-382': (D, 'Who a GM can find by name (D56)'),
    'IS-258': (D, 'A quiet box at the top of the index, listing each skipped setup step with a link to its section (D70, D108, D142)'),
  },
  'ADMIN-2': {
    'API-014': (D, 'owner, GMs, members · sessions, Discord, keeps its own, started, archived or binned'),
    'API-015': (D, 'Hand it on…, without an offer'), 'IS-247': (D, 'Campaigns'),
    'IS-248': (D, 'metadata only: nothing links inside a campaign'), 'IS-249': (D, '2 GMs'),
    'IS-250': (D, 'Posts failing since Friday'), 'AD-014': (D, 'Hand it on, from the delete dialog'),
    'IS-395': (D, 'None — Nothing is posted for it (D67)'),
    'IS-471': (D, '#camps, “No campaigns yet”: “No campaigns on this server yet.”'),
  },
  'ADMIN-3': {
    'AD-018': (D, 'Loading'), 'AD-019': (D, 'Sent; Not sent'),
    'AD-020': (C, 'D67: gone — an instance-wide setting never posts to any channel'),
    'AD-021': (D, 'Set up; Not set up'), 'AD-022': (D, 'Server'), 'AD-023': (D, 'Port 587'), 'AD-024': (D, 'User name'),
    'AD-025': (D, 'Password, never shown back'), 'AD-026': (D, 'Sent from'), 'AD-027': (D, 'Use STARTTLS'),
    'AD-028': typed, 'AD-029': (D, 'Save; Saving'),
  },
  'ADMIN-4': {
    'AD-030': (D, 'What your AI can and cannot do, first'), 'AD-031': (D, 'the two models: server, model, how much it reads'),
    'AD-032': (D, 'High impact, Worth knowing, Minor; loading; nothing missing'),
    'AD-033': (D, 'How fast this server is: a 3½-hour session, five players'), 'AD-034': (D, 'Measure it; Measure again; Measuring'),
    'AD-035': (D, 'GPU, as measured on 18 September'), 'AD-036': (D, 'Writing, Transcribing, the session, Both answering; Never measured'),
    'AD-037': (D, 'Measured twice'), 'AD-038': (D, 'A run that never answered'),
    'AD-039': (D, '18 transcribing, 23 summarising'), 'AD-040': (D, 'The wrong time limits'),
    'AD-041': (D, 'what the measurement found: a five-hour session takes about an hour'), 'AD-042': (D, 'It did not finish'),
    'AD-043': (D, 'What it has used: 30 days, estimates as of 1 September; would not load; nothing has run'),
    'AD-044': (D, 'By month'), 'AD-045': (D, 'By campaign'), 'AD-046': (D, 'The latest runs, a failure in red'),
    'AD-047': (D, 'time taken rather than $0.00, with why on hover'),
    'AD-048': (D, 'Its key for Quest Board: Set'), 'AD-049': (D, 'A new key, shown once'), 'AD-050': (D, 'Make a key; Make a new key…'),
    'AD-051': (D, 'Where it runs, and how posts are routed'), 'AD-052': (D, 'Check it; Not answering'),
    'AD-053': (D, 'Checked each time this page opens'), 'AD-054': (C, 'D67: replaced by Check the token, which posts nothing'),
    'AD-055': (C, 'D67: replaced by Signed in as @QuestBoard; Discord refused the token'), 'AD-056': (D, 'Its Discord token'),
    'IS-394': (D, 'Check the token: Signed in as @QuestBoard, in 2 servers; Discord refused the token'),
    'AD-057': (D, 'Set up'), 'AD-058': (D, 'Where it runs'), 'AD-059': (D, 'Key: leave blank to keep it'),
    'AD-060': (D, 'Kind of server: worked out from the address (Whisper)'), 'AD-061': (D, 'Model; whisper-1 until set'),
    'AD-062': typed, 'AD-063': (D, 'Answered in 1.4 s, a line of transcript, the kind worked out'),
    'AD-064': (D, 'Trim silence before transcribing, off'), 'AD-065': (D, 'Silence longer than'), 'AD-066': (D, 'Anything quieter than'),
    'AD-067': (D, 'Set up'), 'AD-068': (D, 'Where it runs'), 'AD-069': (D, 'Key'), 'AD-070': (D, 'Kind of server'),
    'AD-071': (D, 'Model'), 'AD-072': (D, 'How much it can read at once; 0 works it out'),
    'AD-073': typed, 'AD-074': (D, 'Answered in 240 ms … 1 thing worth knowing; It could not be reached'),
    'AD-075': (D, 'Let campaigns bring their own, naming who does; turned off (D25)'), 'AD-076': (D, 'Save; Not saved'),
    'API-012': (D, 'Summaries: from checked events, or straight to prose'), 'API-013': (D, 'Summaries: the choice itself'),
    'API-010': health, 'API-011': health, 'SE-065': (E, 'SESS-3, lane 3: summarised under a limited configuration'),
  },
  'ADMIN-5': {
    'AD-077': (D, 'The settings, loading'),
    'AD-078': (C, 'D24: the default a campaign starts from: bin once approved, keep for, keep'),
    'AD-079': (D, 'Kept for a number of days'), 'AD-080': (D, 'the note on binning once approved'),
    'AD-081': (C, 'D24: the transcripts’ default and cap'), 'AD-082': (D, 'months, under the cap'),
    'AD-083': (D, 'Save; Saved; Not saved'), 'IS-311': (D, 'a default and a cap for each; Capping what a campaign keeps now'),
    'AD-084': bin_,
  },
  'ADMIN-6': {
    'AD-084': bin_, 'AD-085': (D, 'On disk now: status, who binned it and when it goes; nothing on disk; loading'),
    'AD-086': (D, 'Hollow & Ash Session 8’s error, under it'), 'AD-087': (D, 'Put it back; Putting back…'),
    'AD-088': (D, 'Try again; Starting…'),
    'IS-470': (X, '#872, built: the drawn “Kept 90 days, as the campaign asks: until 23 November”; its other wordings (the instance’s, the cap’s, kept for good, approved) are not drawn yet'),
  },
  'ADMIN-7': {
    'AD-089': (D, 'Loading'), 'AD-090': (D, 'Back up every night'), 'AD-091': (D, 'On this machine, in'),
    'AD-092': (D, 'Keep the last 14'), 'AD-093': (D, 'And somewhere else, and why'), 'AD-094': (D, 'No rclone'),
    'AD-095': (D, 'Include the recordings, off, and why'), 'AD-096': (C, 'D12: Back up now, without asking; Backing up'),
    'AD-097': (D, 'Save; Saved'), 'AD-098': (D, 'The last runs; Never run'),
    'IS-081': (D, 'Uploaded images are not in the backup — checked (D-review 2026-09-20)'),
    'IS-396': (D, 'Copy it yourself for now; putting it in the backup is proposed'),
  },
  'ADMIN-8': {
    'AD-099': (C, 'moved into AI models, whose page loads it'),
    'AD-100': (D, 'Several passes, or one pass, each explained'), 'AD-101': (D, 'the two, the current one chosen'),
  },
  'ADMIN-9': {
    'AD-129': (D, 'you become its GM; its players come in unmatched'), 'AD-130': (D, 'In: 3 players to match, and where'),
    'AD-131': (D, 'The export, a .zip'), 'AD-132': (D, 'Not a Quest Board export'), 'AD-133': (D, 'Nothing chosen'),
    'IS-469': (X, '#991, built without a drawing: under “In: …”, the sheets that did not come over and the rules each needs; still to be drawn'),
    'IS-486': (X, '#991 part 2, built without a drawing: “How large a file”, the Largest import field in megabytes, Save, and what it says after; still to be drawn'),
    'IS-487': (X, '#991 part 2, built without a drawing: under “The file was not imported”, the server’s own sentence for a file over the limit or one it would not read (AD-132 draws one of them); still to be drawn'),
    'IS-488': (X, '#991 part 2, built without a drawing: under “In: …”, the files that did not come over, each with its page or map and why; still to be drawn'),
    'IS-491': (X, '#1070, built without a drawing: under “In: …”, how many rules are linked to their content pack again and how many are not, and why; still to be drawn'),
    'IS-492': (X, '#1054, built without a drawing: between “Import it” and “In: …”, one status line, “The file is in, and waiting to be read” then “Reading the file”, and the import found again on the way back; still to be drawn'),
  },
  'ADMIN-10': {
    'AD-134': (C, 'filtered by name and date, not ids'), 'AD-135': (D, 'Show these'), 'AD-136': (D, 'Loading'),
    'AD-137': (D, 'Nothing matches'), 'AD-138': (D, 'Would not load'),
    'AD-139': (D, 'When, Who (or The system), What happened, To, Campaign'),
    'AD-140': (C, 'labelled lines, the stored record one click further; no arrow without detail'),
    'AD-141': (D, '1–50 of 1,204; Earlier, Later'),
  },
  'ADMIN-11': {
    'IS-430': (E, 'WIKI-19, lane 9'),
    'AD-102': (D, 'On this server, and what it is for'), 'AD-103': (D, 'The list, loading; would not load; No packs yet'),
    'AD-104': (D, 'name, version, system, counts'), 'AD-105': (D, 'In use, Loading, Turned off, Would not load'),
    'AD-106': (D, 'the detail line'), 'AD-107': (D, 'Importing for 2 min, in the background'),
    'AD-108': (D, 'licence, terms, Notice'), 'AD-109': (D, 'Loaded by …'), 'AD-110': (D, 'Turn on'),
    'AD-111': (D, 'Turning one off'), 'AD-112': (D, 'Export'), 'AD-113': (D, 'Removing one'), 'AD-114': (D, 'It did not change'),
    'AD-115': (D, 'A file; A web address'), 'AD-116': (D, 'The file'), 'AD-117': (D, 'From a web address'),
    'AD-118': (D, 'Game system: the pack says'), 'AD-119': (D, 'Format: work it out'),
    'AD-120': (C, 'Every member or Only GMs: two choices, as lane 2b settled'),
    'AD-121': (D, 'I have the right to load this'), 'AD-122': (D, 'The wording changed'),
    'AD-123': (D, 'Queued; Imported, with what it skipped'), 'AD-124': (D, 'It would not import'),
    'AD-125': (D, 'Load the pack'), 'AD-126': (D, 'Starter packs'), 'AD-127': (D, 'each, with Add or Added'),
    'AD-128': (D, 'their own affirmation; Starter packs would not load'),
    'AD-149': (D, 'licence and terms on every pack'), 'AD-150': (D, 'Notice'),
    'CA-121': (E, 'CAMP-15, lane 2b: no starter packs at a campaign’s scope'),
    'IS-180': (D, 'Import one'), 'IS-183': (D, 'Starter packs, fetched when added'), 'IS-185': (D, 'Content packs'),
    'IS-187': (E, 'ADMIN-13, this lane: Content notices'),
    'AD-151': (C, 'Content notices (ADMIN-13) now; the reason still says which notice'),
    'API-022': (E, 'ADMIN-13, this lane: acting on a notice'), 'CA-110': (D, 'Turn off; Turn on: administrators only'),
    'IS-181': (D, 'the affirmation'), 'IS-182': (D, 'the formats, under the file'), 'IS-315': (E, 'CAMP-15, lane 2b'),
  },
  'ADMIN-12': {'IS-398': (D, 'Prices, on the hosted service: a slot, credits, what each AI feature costs (D71)')},
  'ADMIN-15': {
    'IS-385': (D, 'Show this server’s numbers on the front door'),
    'IS-387': (D, 'The privacy policy: in your words, above the standard text'),
    'IS-388': (D, 'Run by; How to reach them; No contact yet'),
    'IS-389': (D, 'About this server: Its name, Run by, How to reach them, the numbers, the policy; A fresh server; Saved; Not saved'),
    # Drawn 2026-09-22, on the owner's answer. The row was found by lane 2's
    # build (#728) — the drawing's front door read "Amberwake is run by Dana,
    # for a few groups of friends" with nothing storing that last clause — so
    # it did not exist when this lane was first drawn, and the form had no
    # field for it. The owner asked for the drawing to gain one rather than
    # leave lane 9 (#735) to discover a deferred row.
    'IS-438': (D, 'What it is for: the line that finishes the front door’s sentence; set, and empty on a fresh server'),
    'IS-390': (D, 'Running this server: the project’s wiki'),
    'IS-397': (D, 'Dana owns this server, and hands it on from Users (proposed)'),
  },
  'ADMIN-13': {
    'API-017': (D, 'Where they write to; Show it on Licences & notices'), 'API-018': (D, 'Recording one'),
    'API-019': (D, 'Notices, filtered by where they stand; None yet'), 'API-020': (D, 'A notice'),
    'API-021': (D, 'Where it stands, a note, a counter-notice'), 'API-022': (D, 'Acting on it: all or nothing, audited'),
    'API-016': (E, 'PUB-6: Licences & notices'),
  },
  'ADMIN-14': {
    'API-010': (D, 'Right now: busy, not stuck; Stuck'), 'API-011': (D, 'Secrets this server can read; A secret it cannot read'),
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
