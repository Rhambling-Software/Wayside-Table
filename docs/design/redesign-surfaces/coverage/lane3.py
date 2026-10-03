"""Lane 3 backfill: every SESS placement in the catalogue, classified against the page."""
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
d17 = (C, 'D17: one time, the reader’s own, with its abbreviation; reconciled only when the day differs (“Someone travelling”)')
shell = (C, 'shell decision of 15 Sep: the phone bar carries the campaign search; the breadcrumb and title are on every desktop still')
A = {
  'SESS-1': {
    'CA-207': (D, 'The grid, on a desktop'), 'CA-208': (D, 'Saving an answer'), 'CA-209': (D, 'score, star'), 'CA-210': (D, 'names written out'),
    'CA-211': d17, 'CA-212': (D, 'An answer that would not save — names the slot'), 'CA-213': (D, 'the key'),
    'SE-013': (D, 'chips incl. Being played now'), 'SE-014': (C, 'the state chip names the mode: Finding a time / Pencilled in / Confirmed'),
    'SE-021': (D, 'Pencilled in, the GM: Confirm it'), 'SE-023': (D, 'Manage → Cancel the session'), 'SE-114': (D, 'Times to vote on vs When'),
    'SE-115': (D, 'No times yet'), 'SE-116': (D, 'How the time was picked (SESS-2, SESS-3)'), 'SE-117': (D, 'Confirm Monday'),
    'SE-118': (D, 'Remove, and its question'), 'SE-119': (D, 'Adding a time; Five already'), 'SE-120': (D, 'It did not work'),
    'SE-121': (D, 'the key: your row'), 'SE-122': (D, 'your row'), 'SE-123': (D, 'others, word and dot'), 'SE-124': (D, 'Nothing ahead yet'),
    'SE-125': (D, 'pts'), 'SE-126': (D, 'names written out'), 'SE-127': d17, 'SE-128': (D, 'names the slot, sends that answer again'),
    'SE-129': (D, 'the key'), 'SE-130': (D, 'No times yet: no grid'), 'SE-151': (D, 'Loading'), 'SE-152': (D, 'Not there'), 'SE-153': (D, 'A GM action that failed'),
    'API-026': (B, 'a read'), 'IS-010': (D, 'the grid'), 'IS-378': (D, 'Pencilled in (D50)'),
    'CA-144': (E, 'CAMP-2, lane 2'), 'IS-003': d17, 'IS-017': (D, 'Shown at the table, SESS-3'), 'SE-001': shell, 'SE-002': shell,
    'SE-010': (D, 'the description under the title'), 'SE-019': (D, 'Then, the times to offer'), 'SE-025': (E, 'SESS-2'), 'SE-045': (E, 'TABLE-4, lane 4'),
    'SH-042': (E, 'HOME-1, lane 1b'),
  },
  'SESS-2': {
    'SE-001': (D, 'breadcrumb'), 'SE-002': (D, 'title'), 'SE-006': (D, 'truncated link; would not load; hidden; absent when nothing to recap'),
    'SE-007': (D, 'Still open, each with status'), 'SE-008': (D, 'cards carried'), 'SE-009': (D, 'Hide / Show'), 'SE-010': (D, 'description'),
    'SE-015': d17, 'SE-016': (D, 'The table calls this Monday’s session'), 'SE-017': (D, 'At risk'), 'SE-018': (D, 'Moving it'),
    'SE-019': (D, 'Going back to voting, then the times'), 'SE-020': (D, 'Manage → Edit'), 'SE-022': (D, 'Marking it as played'),
    'SE-025': (D, 'Answering: saving, maybe, out, failed'), 'SE-026': (D, '4 of 5'), 'SE-027': (D, 'roster'), 'SE-094': (D, 'Recording, for the GM'),
    'SE-147': (D, 'Add to your calendar: Google'), 'SE-148': (D, 'Add to your calendar: .ics'), 'SE-149': (C, 'D20'), 'SE-150': (D, 'only on a session still to come'),
    'SH-007': (B, 'redirect'), 'IS-006': (D, 'Previously on'), 'IS-011': (D, 'Are you in?'), 'IS-092': (X, 'D102: in-story dates wait for the game calendar, #126'),
    'IS-210': (X, 'speculative'), 'IS-231': (D, 'pronouns in the roster'),
    'CA-146': (E, 'CAMP-2, lane 2'), 'IS-003': d17, 'IS-156': (X, 'D32, lane 6'), 'IS-267': (X, 'speculative'), 'IS-368': (D, 'Made by the series · Manage the series'),
    'SE-003': (D, 'Prep this session'), 'SE-005': (D, 'Being played now: At the table'), 'SE-011': (D, 'Editing it'), 'SE-023': (D, 'Cancelling'),
    'SE-024': (D, 'Taking it out of the series'), 'SE-114': (D, 'When'), 'SE-116': (D, 'How the time was picked'), 'SE-132': (D, 'Notes'),
    'SH-043': (E, 'HOME-1, lane 1b'), 'SH-065': (E, 'CAMP-1, lane 2'), 'IS-378': (D, 'Just confirmed'),
    'IS-449': (E, 'lane8.html ?only=testelse, lane 10: Test the bot on the recording panel while the window is shut (D149)'),
  },
  'SESS-3': {
    'SE-028': (D, 'Recording deleted, with its date'), 'SE-048': (D, 'nine states incl. approved, in the bin'), 'SE-049': (D, 'timestamps'),
    'SE-051': (D, 'Still working'), 'SE-052': (D, 'Waiting its turn'), 'SE-057': (D, 'in the bin; failed, in the bin'), 'SE-060': (D, 'Ready'),
    'SE-064': (D, 'Recorded before a timeline fix'), 'SE-065': (D, 'Summarised with a limited setup'), 'SE-066': (D, 'No summary yet'),
    'SE-069': (D, 'Everything that happened'), 'SE-071': (D, 'Unclear'), 'SE-072': (D, 'The log, for the GM'),
    'SE-095': (C, 'D28'), 'SE-096': (C, 'D28'), 'SE-097': (C, 'D28'), 'SE-098': (C, 'D28'), 'SE-099': (C, 'D28, and D47 removes the journal'), 'SE-100': (C, 'D28'),
    'SE-101': (D, 'Sent, SESS-4'), 'SE-102': (D, 'every word, SESS-4'), 'SE-104': (D, 'Loading'), 'SE-105': (D, 'a moment'), 'SE-111': (D, 'would not load'),
    'SE-113': (D, 'Nothing approved yet'), 'IS-017': (D, 'Shown at the table'),
    'CA-096': (E, 'CAMP-2 search'), 'CA-147': (E, 'CAMP-2'), 'CA-230': (E, 'CAMP-5, lane 2c'), 'IS-003': d17, 'IS-092': (X, 'D102: in-story dates wait for the game calendar, #126'),
    'SE-001': (D, 'breadcrumb'), 'SE-002': (D, 'title'), 'SE-015': d17, 'SE-094': (D, 'the recording state'), 'SE-116': (D, 'How the time was picked'),
    'SE-133': (D, 'Loot & XP, itemised'), 'SE-145': (D, 'Who was there'),
    'SE-147': (C, 'decided while drawing: the calendar is for sessions still to come, as D9 did for cancelled'), 'SE-148': (C, 'as SE-147'),
    'IS-476': (D, '#read, “The GM, on Read”: “Sweep the shelf” with the count, and “Open the table”, under the tabs; and with one card, and none'),
  },
  'SESS-4': {
    'SE-050': (D, 'An approval that did not go through'), 'SE-053': (D, 'the wiki-updates row'), 'SE-055': (D, 'The model did not answer'),
    'SE-056': (D, 'It failed'), 'SE-058': (D, 'From the table on Discord'), 'SE-059': (D, 'Approving the transcript; the summary'),
    'SE-061': (D, 'Withdrawing approval'), 'SE-062': (D, 'Try again'), 'SE-063': (D, 'Suggest / Look again / Looks stuck'),
    'SE-067': (D, 'Editing it yourself'), 'SE-068': (D, 'Putting one back (D51)'), 'SE-070': (D, 'table notes'),
    'SE-073': (D, 'Strike'), 'SE-074': (D, 'Undo'), 'SE-075': (D, 'Rewording one'), 'SE-076': (D, 'Undo'), 'SE-077': (D, 'Now a table note'),
    'SE-078': (D, 'Making a table note a story event'), 'SE-079': (D, 'Undo'), 'SE-080': (D, 'Emphasis'), 'SE-081': (D, 'Undo'), 'SE-082': (D, 'every tag'),
    'SE-083': (D, 'the star'), 'SE-084': (D, 'was: a story event'), 'SE-085': (D, 'struck'), 'SE-086': (D, 'Corrected by you'),
    'SE-087': (D, 'Rewriting from the events'), 'SE-088': (D, 'Rewriting'), 'SE-089': (D, 'Looks stuck'), 'SE-090': (D, 'It failed'),
    'SE-091': (D, 'The full transcript'), 'SE-092': (D, 'Editing the transcript'), 'SE-093': (D, 'the transcript'), 'SE-103': (D, 'reasons'),
    'SE-106': (D, 'Draft — publishes when…'), 'SE-107': (D, 'One of these is still a draft'), 'SE-108': (D, 'Adding one'), 'SE-109': (D, 'Editing one'),
    'SE-110': (D, 'Deleting one'), 'SE-112': (D, 'None yet'), 'SE-142': (D, 'Worked out from the recording'), 'SE-143': (D, 'Use these'),
    'SE-144': (D, 'Leave it'), 'SE-145': (D, 'There / Not there; No attendance yet'), 'SE-146': (D, 'It could not read the channel'),
    'SE-154': (D, 'Leaving with an unsaved edit'), 'SE-155': (B, 'Escape — said in the caption'), 'SE-156': (B, 'Escape'),
    'API-023': (D, 'Who played whom'), 'API-024': (D, 'Versions (D51)'), 'API-025': (D, 'Who the recording heard'), 'API-027': (B, 'shim'),
    'IS-005': (D, 'Still to do'), 'IS-170': (X, 'D103: naming a voice waits for #542'), 'IS-214': (X, 'speculative'), 'IS-232': (D, 'pronouns'), 'IS-233': (D, 'pronouns on speaker labels'),
    'IS-236': (D, 'playing …'), 'IS-237': (D, 'the pin'), 'IS-238': (D, 'only Marcus chooses'), 'IS-239': (D, 'events'), 'IS-240': (D, 'did not check out'),
    'IS-241': (D, 'lines …'), 'IS-242': (D, 'Strike'), 'IS-243': (D, 'Reword'), 'IS-244': (D, 'Rewrite, with its question'), 'IS-245': (D, 'D51 puts back any version'),
    'IS-246': (D, 'Rewriting / Done / failed'), 'IS-317': (D, 'Nothing waiting / another device / Applied'), 'IS-379': (D, 'Versions'),
    'IS-476': (D, 'the line under Still to do: “Sweep the shelf” and “Open the table”'),
    'IS-465': (D, '#review, “The transcript in the bin”: “The transcript is in the bin”, the day, Restore; “Restoring did not work”; “Restored”; “Restored, and going back”'),
    'IS-133': (E, 'wiki references'), 'SE-001': (D, 'breadcrumb'), 'SE-002': (D, 'title'), 'SE-004': (D, 'Sweep the shelf'), 'SE-015': d17,
    'SE-028': (D, 'the same state line, drawn in SESS-3'), 'SE-048': (D, 'The recording'), 'SE-051': (D, 'the same state line'), 'SE-052': (D, 'the same state line'),
    'SE-054': (D, 'Review them'), 'SE-057': (D, 'the same state line'), 'SE-069': (C, 'on the Review tab the events are the work, so open, with the count above'),
    'SE-071': (D, 'the same row'), 'SE-072': (D, 'struck'), 'SE-094': (D, 'The recording'), 'SH-044': (E, 'HOME-1, lane 1b'),
  },
  'SESS-5': {
    'CA-149': (D, 'Move these notes'), 'CA-150': (D, 'Putting it back'), 'CA-194': (D, 'Moving notes, SESS-7'), 'SE-001': (D, 'breadcrumb'),
    'SE-002': (D, 'D86: the breadcrumb says Session 9; the heading is the title, A Civil Matter'), 'SE-150': (C, 'D9'), 'SE-157': (C, 'D10'),
  },
  'SESS-7': {
    'CA-196': (D, 'Moving notes: replaces, editable'), 'SE-131': (C, 'D30'), 'SE-132': (C, 'D30'), 'SE-136': (C, 'D30'), 'SE-137': (C, 'D30'), 'SE-138': (C, 'D30'),
    'SE-139': (D, 'The table: empty; last changed by'), 'SE-140': (D, 'The table'), 'SE-141': (D, 'Someone else saved first'), 'IS-316': (D, 'one panel'),
    'CA-149': (E, 'CAMP-2'), 'CA-184': (C, 'D47: the journal goes'), 'CA-194': (D, 'Moving notes'), 'CA-195': (D, 'Into: each with its status'),
    'IS-360': (D, 'notes on the session'), 'PR-030': (E, 'PREP, lane 5'), 'IS-381': (E, 'TABLE-1, lane 4: the quick note, kept in the just-me notes (D54)'),
    'IS-441': (E, 'WIKI-7, lane 6c: the note menu’s “Make this a wiki page” opens a new page (D199)'),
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
