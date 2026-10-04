"""Lane 4 backfill: every TABLE placement in the catalogue, classified against the page."""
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
leave = (C, '“Leave” is the way back to the session page, named for what it does')
spec = (X, 'speculative')
prep = (E, 'PREP, lane 5: where a card is added from')
A = {
  'TABLE-1': {
    'IS-414': (E, 'WIKI-19, lane 9'), 'IS-420': (E, 'WIKI-19, lane 9'), 'IS-422': (E, 'WIKI-19, lane 9'),
    'PR-157': (B, 'the preview formatter'), 'PR-158': (D, 'An NPC, at a glance'), 'SE-004': (D, 'lane 3: Open the table, Sweep the shelf'),
    'TB-001': leave, 'TB-002': (C, 'the bar names the session; no separate “Session Shelf” title'), 'TB-003': (C, 'D55: the switcher goes'),
    'TB-004': (D, 'the shelf’s menu: Copy from another session'), 'TB-005': (D, 'Nothing on it yet: Copy from'), 'TB-006': (D, 'Find'),
    'TB-007': (D, 'Players’ view'), 'TB-008': (C, 'D35: recording is in the bar'), 'TB-010': (D, 'Read all of it'), 'TB-011': (D, 'Open quests (2)'),
    'TB-012': (D, '1 card carried forward'), 'TB-013': (D, '× on the cold open'), 'TB-014': (D, 'The cold open would not load'),
    'TB-015': (D, 'Unfiled'), 'TB-016': (D, 'scene chips'), 'TB-017': (D, 'the card’s menu: scene, New scene'), 'TB-018': (C, 'D33: scenes are things'),
    'TB-019': (D, 'Just added'), 'TB-020': (D, 'Being moved'), 'TB-021': (D, 'resized'), 'TB-022': (B, 'saves on release'), 'TB-023': (D, 'A position that did not save'),
    'TB-024': (D, 'From the wiki / Generated / Note / From the rules'), 'TB-025': (D, 'Carried'), 'TB-026': (D, 'the glance face'),
    'TB-027': (D, 'the other cards’ gist'), 'TB-028': (D, 'Show more / Show less'), 'TB-029': (D, 'The same NPC, opened'), 'TB-030': (D, 'Pin / Pinned'),
    'TB-031': (D, 'the reveal control, green once shown'), 'TB-032': (D, 'the spotlight control'), 'TB-033': (D, 'Take it off the shelf, with undo (D12)'),
    'TB-034': (D, 'the ringed card'), 'TB-035': (D, 'Tonight’s notes on the opened card'), 'TB-036': (B, 'follows the stored value'),
    'TB-037': (D, 'the stage'), 'TB-038': (D, '1 of 3 in The coast road'), 'TB-039': (D, '‹ ›'), 'TB-040': (D, '×; Nothing on stage'),
    'TB-041': (D, 'stage body'), 'TB-042': (D, 'Tonight’s notes on Odile'), 'TB-043': (D, 'the keys'), 'TB-044': (D, 'the keys'),
    'TB-045': (D, 'the keys'), 'TB-046': (D, 'Ctrl K'), 'TB-047': (D, 'What they see'), 'TB-048': (C, 'D36'), 'TB-049': (D, 'Showing…'),
    'TB-050': (D, 'Nothing to show'), 'TB-051': (B, 'backdrop click'), 'TB-052': (B, 'saved back onto the card'),
    'TB-053': (D, 'hidden with nothing shown; the orphan reveal'), 'TB-054': (D, 'title and targets'), 'TB-055': (D, 'Taking down…'),
    'TB-056': (D, 'It would not load'), 'TB-064': (D, 'Loading'), 'TB-065': (D, 'It would not load'), 'TB-066': (D, 'Nothing on it yet'),
    'TB-067': (D, 'An empty scene, chosen'), 'TB-068': (B, 'refresh on focus'), 'TB-069': (B, 'reconciliation'), 'TB-070': (C, 'D34'),
    'TB-071': (D, 'Find'), 'TB-072': (D, 'Nothing typed yet'), 'TB-073': (D, 'In the wiki'), 'TB-074': (D, 'three sections'), 'TB-075': (D, 'badges'),
    'TB-076': (D, 'No matches'), 'TB-077': (D, 'the highlighted row'),
    'TB-078': (C, 'D53: a shelf hit goes on stage; a wiki or rules hit opens beside the table instead of a new tab'),
    'TB-079': (D, 'Esc to close'), 'TB-080': (D, 'the footer hint'), 'TB-087': (D, 'Untitled'), 'TB-088': (D, 'From the wiki'), 'TB-089': (D, 'Read-aloud'),
    'TB-090': (D, 'Rumours'), 'TB-091': (D, 'A random table'), 'TB-092': (D, 'Loot'), 'TB-093': (D, 'Voice cues'), 'TB-094': (D, 'A prep sheet'),
    'TB-095': (D, 'The same NPC, opened: the secret'), 'TB-096': (D, 'Flavour only'), 'TB-097': (B, 'fallback formatting'),
    'IS-007': (D, 'reveal'), 'IS-008': (D, 'spotlight'), 'IS-009': (D, 'the keys; ‹ › and the list on a phone'), 'IS-023': (D, 'Find: In the wiki'),
    'IS-031': (D, 'reveal widens the audience'), 'IS-173': (D, 'Find: In the rules'), 'IS-174': (D, 'the same Find in Table mode'),
    'IS-177': (D, 'A rules entry, put on the shelf'), 'IS-205': (X, 'D115: no safety registry; waits for lane 7, #733'),
    'IS-261': spec, 'IS-262': spec, 'IS-263': spec, 'IS-265': spec, 'IS-266': spec, 'IS-267': spec,
    'IS-318': (D, 'After deleting a scene'), 'IS-320': (D, 'Filtered to one scene'), 'IS-322': (D, 'The GM on a phone'), 'IS-323': (D, 'the bar'),
    'IS-324': (D, 'three targets'), 'IS-325': (D, 'Dragged past the edge'), 'IS-326': (D, 'both edges'), 'IS-327': (D, 'See the whole board'),
    'IS-380': (D, 'Find, and the preview beside the table (D53)'), 'IS-381': (D, 'the quick note (D54, amended by D112)'),
    'EX-032': (E, 'EXT, lane 8: the channel post'), 'IS-096': (D, 'reveal a handout'), 'IS-171': (D, 'Find: In the rules'),
    'IS-235': (D, 'pronouns on cards and the stage'), 'IS-309': (D, 'no live bar in Table mode'), 'IS-319': (D, 'Kettlebridge, empty'),
    'IS-321': (X, 'D113: no Foundry connection yet; the map mark waits for v5.0.0, #5, #6'), 'IS-330': prep, 'IS-333': (D, 'Pinned / Carried'), 'IS-339': prep, 'IS-341': prep, 'IS-349': (E, 'PREP-4, lane 5'),
    'PR-004': prep, 'PR-032': prep, 'PR-059': prep, 'PR-087': prep, 'PR-096': prep, 'PR-122': prep, 'PR-129': prep, 'PR-136': prep, 'PR-143': prep,
    'SE-008': (D, '1 card carried forward'), 'SH-041': (E, 'HOME-1, lane 1b'), 'IS-439': (D, 'Add a card: Find something…, Write a note (D119)'),
    'IS-484': (D, 'the phone’s stage, “Take it back” beside Show the table, and “It did not work”'),
    'IS-485': (D, 'the phone face on a phone held sideways, and the board on a short desktop window and a tablet'),
    'TB-081': prep, 'TB-082': prep, 'TB-083': prep, 'TB-084': prep, 'TB-085': prep, 'TB-086': prep,
  },
  'TABLE-2': {
    'SE-005': (D, 'lane 3: Being played now, At the table'), 'TB-098': (D, 'folds and comes back'), 'TB-099': (D, 'Previously on — show'),
    'TB-100': (D, 'Hide'), 'TB-101': (D, 'The recap would not load'), 'TB-102': (D, 'On the table'), 'TB-103': leave,
    'TB-104': (D, 'The connection dropped'), 'TB-105': (B, 'polling'), 'TB-106': (D, 'Loading'), 'TB-107': (D, 'It never loaded'),
    'TB-108': (D, 'Nothing yet'), 'TB-109': (D, 'time, title, text'), 'TB-110': (D, 'read only'), 'TB-111': (D, 'one flat list'),
    'TB-112': (B, 'silent fetch'), 'IS-013': (D, 'single column'),
    'IS-007': (D, 'the player-safe side'), 'IS-174': (E, 'TABLE-1'), 'IS-297': spec, 'TB-007': (D, 'the GM’s Players’ view'),
  },
  'TABLE-3': {'IS-016': (X, 'D115: no pairing exists; waits for #542'), 'IS-297': spec, 'IS-324': (X, 'D115: the shared screen as a reveal target waits for #542')},
  'TABLE-4': {
    'EX-016': (B, 'status feed'), 'SE-029': (D, 'Recording / Not recording / Status unknown'), 'SE-030': (D, 'the dot, with a word'),
    'SE-031': (D, 'status line'), 'SE-032': (D, 'The connection dropped'), 'SE-033': (D, 'The bot is busy elsewhere'), 'SE-034': (D, 'clock'),
    'SE-035': (D, 'falling behind'), 'SE-036': (D, 'speakers'), 'SE-037': (D, 'present, nothing heard'), 'SE-038': (D, 'Nobody has spoken yet'),
    'SE-039': (D, 'It did not start'), 'SE-040': (D, 'End the session when I stop'), 'SE-041': (D, 'Start, off for both reasons'),
    'SE-042': (D, 'Stop'), 'SE-043': (D, 'the reason, written'), 'SE-044': (D, 'Join a voice channel in Discord first'),
    'SE-045': (C, 'D10: recording only while confirmed or in progress'), 'SE-046': (B, 'SSE'), 'SE-047': (B, 'deep link'),
    'SE-157': (C, 'D10'), 'IS-001': (D, 'The connection dropped'), 'IS-015': (X, 'D115: a recording source other than Discord waits for #542'), 'IS-260': (B, 'stream'),
    'IS-306': (D, 'Recording in the bar'), 'IS-323': (E, 'TABLE-1'), 'IS-365': (X, 'D115: no credits enforcement; hosted-only, waits for #642'), 'SH-007': (B, 'redirect'),
    'TB-008': (C, 'D35'),
    'IS-449': (E, 'lane8.html ?only=testelse, lane 10: Test the bot while the window is shut, and a test holding the bot (D149)'),
    'IS-450': (E, 'lane8.html ?only=unannounced, lane 10: the announcement nobody could post (D171)'),
  },
  'TABLE-5': {
    'TB-009': (D, 'Sweep the shelf…'), 'TB-057': (D, 'the sweep'), 'TB-058': (D, 'draft made; A row that could not be kept; the wiki could not be reached'),
    'TB-059': (D, 'Carried'), 'TB-060': (D, 'Let go'), 'TB-061': (D, 'Writing the draft…'), 'TB-062': (D, 'Nothing on the shelf'), 'TB-063': (D, 'Done'),
    'IS-264': spec, 'IS-322': (D, 'on a phone'),
    'IS-476': (C, '#1020: the bar’s and the phone foot’s “Sweep the shelf…” was drawn “End of session…” and is now drawn “Sweep the shelf…”, the session page’s name for it (D276: the drawing follows the build)'),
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
