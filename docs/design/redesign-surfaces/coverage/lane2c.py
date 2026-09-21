"""Lane 2c: every placement on the rest of a campaign (CAMP-4 to CAMP-7) and the shared patterns sheet (SH-7).

Lane 2 drew the campaign itself (CAMP-1/2/3/8) and lane 2b Settings (CAMP-9 to CAMP-17); #696's sweep found
the recurring series, the highlights, the storyline and the analytics unowned, and SH-7 with them. The page is
tools/feedback-site/static/prototype/lane2c.html.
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
table1 = (E, 'TABLE-1, lane 4')
pub7 = (E, 'PUB-7, lane 1c')
A = {
  'CAMP-4': {
    'CA-135': (D, 'Making one: Every week · Every other week · Every month, same weekday'),
    'CA-136': (D, 'Which day: Monday'),
    'CA-137': (D, 'Time 8:00 PM — “In the campaign’s time, CDT, whatever the clocks do.”'),
    'CA-138': (D, 'How long: 3 hours'), 'CA-139': (D, 'Starting: Mon 22 Sep'),
    'CA-140': (D, 'Ends: Never / On a date / After a number of sessions, with its count beneath'),
    'CA-152': (D, 'A player: the sessions, no series; Loading the series…; No series — the hint goes (D20)'),
    'CA-153': (D, 'Every other Monday · 8:00 PM CDT · 3 hours · from Mon 22 Sep, no end · titled “Session {n}”; Stopped'),
    'CA-154': (D, 'Managing it: Time, How long, Ends, “Change which sessions?”; Saving a change'),
    'CA-155': (D, 'Stopping it: “Also cancel the upcoming sessions it made (Session 15)”; Stopping…'),
    'SE-024': (D, 'Take it out of the series → “Take Session 15 out of the series?”'),
    'IS-368': (D, 'Manage the series, on the Sessions list and under Session 15’s title'),
    'CA-124': (D, 'Just made: “Series made — Its sessions appear here by themselves, two ahead at a time.”'),
    'CA-131': (D, 'Make this a recurring series, on “A new session · I know the time”'),
    'CA-142': (D, 'Make the series / Cancel; the busy Creating… is CAMP-3’s, lane 2'),
    'CA-214': (E, 'CAMP-3, lane 2'),
  },
  'CAMP-5': {
    'CA-182': (D, 'the Contents: Highlights · 3'),
    'CA-227': (D, 'the app bar: Amberwake Accord › Highlights; the page’s own Highlights'),
    'CA-228': (D, 'Said by: Nix Tallow, with the list filtered to her lines'),
    'CA-229': (D, '“The water is not deep…” — Wren Halloway, under Session 12 · Low Tide at Sallow Reach · Mon 25 Aug'),
    'CA-230': (D, 'No highlights yet. Lines are added from a session’s transcript, after it is played.'),
    'CA-231': (C, 'IS-370: “With Try again rather than a way out (CA-231)”; Loading the highlights… is drawn'),
    'CA-067': (E, 'CAMP-13, lane 2b'), 'CA-068': (E, 'CAMP-13, lane 2b'),
    'SE-105': (E, 'SESS-3, lane 3'), 'SE-108': (E, 'SESS-4, lane 3'),
  },
  'CAMP-6': {
    'CA-192': (D, 'Editing one: session, date, mark, the line; Saving it'), 'WK-020': (D, 'Saving the story; Saving failed'),
    'CA-072': (D, 'Voice: Epic fantasy prose — “Or: a neutral chronicle, an in-world historian, a bard, a news report.”'),
    'CA-180': (C, 'D47: the journal goes — each session keeps its own notes (D30)'),
    'CA-181': (C, 'D47: the Contents carries Suggested wiki updates · 3 and the wiki’s own list'),
    'CA-184': (C, 'D47/D30: no journal on Storyline; the notes live on the session, lane 3'),
    'CA-185': (C, 'D47: it goes to the wiki — the Contents’ Suggested wiki updates · 3 (WIKI-10, lane 6c)'),
    'CA-186': (C, 'D47: the Contents’ “The wiki” group replaces the workspace card'),
    'CA-187': (D, '+ Add a milestone, in The timeline’s head'),
    'CA-188': (D, 'Adding a milestone: Milestone, Session, Date, Mark (eight), “A line about it · optional”'),
    'CA-189': (D, 'Empty, for the GM / for a player: “Nothing on the timeline yet…”, two wordings'),
    'CA-190': (C, 'D47/IS-359: one line each, a mark per row, instead of the node-and-connector rail'),
    'CA-191': (D, 'The split key turns up · Milestone · S13 · Mon 8 Sep; the wiki’s own rows carry no Edit/Remove'),
    'CA-193': (C, 'D12: Removed “The Accord is read” · Undo, the lightest tier; Edit and Remove on milestone rows'),
    'WK-019': (D, 'Editing the story: a mono textarea holding the four chapters'),
    'WK-021': (D, 'Chapter 1 — A ledger nobody asked for, rendered as a heading over its paragraph'),
    'WK-022': (D, 'No story yet. Eleven sessions have been summarised… + Write it from the recaps'),
    'WK-023': (D, 'No story yet. It is written from summarised sessions, and none has been played and summarised yet.'),
    'WK-024': (D, 'No story yet. It starts after the first session has been played and summarised.'),
    'WK-025': (D, 'Written from the recaps · last updated after Session 13'),
    'WK-028': (D, 'It would not load: “A missing story is not an error — it is ‘No story yet’. Anything else is.”'),
    'IS-094': (D, 'Everything / Sessions / Milestones / From the wiki, over one merged list'),
    'IS-358': (D, 'The story and The timeline, the three no-story wordings, and Milestones only'),
    'IS-359': (D, 'milestones are rows on the timeline; the wiki’s own are generated and have no Edit'),
    'IS-360': (D, 'the page is the story and the timeline; “The journal … has gone: each session keeps its own (D30)”'),
    'API-001': (C, 'D1: the tracker is retired — “Odile Marsh first appears · From her page, People” on the timeline'),
    'CA-243': (D, 'A player: Storyline on a phone, beside the desktop page'),
    'IS-228': (E, 'WIKI-3, lane 6b'), 'IS-345': (E, 'PREP-2, lane 5'), 'PR-048': (E, 'PREP-4, lane 5'),
    'SE-098': (E, 'SESS-3, lane 3 (D28)'),
    'WK-013': (D, 'Edit, beside Add a chapter and Rewrite it all…'),
    'WK-014': (D, 'Add a chapter; “Nothing new to add: every played session is in the story already”'),
    'WK-015': (D, 'Rewrite it all… → “It is written again from every recap, and your edits to it are replaced.”'),
    'WK-018': (C, 'IS-369: no banner — “Writing Chapter 5 from Session 13… it appears here when it is done”; and it could not be written'),
  },
  'CAMP-7': {
    'CA-239': (D, '14 days between sessions; 2 played in the last 30 days; 3 h 38 m a session'),
    'CA-020': (D, 'the Contents: Analytics'),
    'CA-232': (D, 'the app bar: Amberwake Accord › Analytics; the page’s own Analytics'),
    'CA-233': (D, 'No link yet. Anyone with a link can see this page without signing in…; and the live link'),
    'CA-234': (D, 'Make a link; Making it…'), 'CA-235': (D, 'Copy; Copied'),
    'CA-236': (D, 'Make a new link… → “The current link stops working at once.”'),
    'CA-237': (D, 'Turn it off… → “Anyone with the current link loses access at once.”'),
    'CA-238': (D, '14 sessions · 11 played · 1 coming up · 2 cancelled'),
    'CA-240': (D, 'Came / Voted on times: 100%, 91%, 73%, 57% and “—”; Dana carries the GM chip'),
    'CA-241': (D, 'Only sessions after each person joined count.'),
  },
  'SH-7': {
    'CA-003': (D, 'Today: “Request failed with status code 500: IntegrityError (psycopg.errors.UniqueViolation)…”'),
    'SH-016': (B, 'the router is made once at module scope; nothing on screen differs either way'),
    'SH-033': (D, 'Not for you: the heading, the plain line, Back to the campaign / Your campaigns'),
    'SH-034': (D, 'Beside the field (plain, inline) and Instead (boxed, with Try again) — both looks'),
    'SH-035': (B, 'the browser draws its own “Leave site?” and its words are not ours to set; the caption points at it'),
    'SH-036': (D, 'Leave without saving? — “Your changes to General are not saved.” Stay / Leave without saving'),
    'IS-012': (D, 'Irreversible: say what happens; and “Type The Amberwake Accord to confirm”, Delete it off until it matches'),
    'IS-014': (B, 'old URLs keep resolving: a redirect with no page of its own'),
    'IS-292': (D, 'Skip to the page, over the app bar'),
    'IS-294': (B, 'a live-region announcement: heard, not seen'),
    'IS-295': (D, 'Never colour alone: In / Maybe / Out / Not answered, each with a mark and a word'),
    'IS-296': (B, 'focus moves on open, close and navigation; no still can hold where focus went'),
    'IS-369': (D, 'Removed “The coast road” from the shelf · Undo, where the action happened'),
    'IS-370': (D, 'Your answer was not saved. Something went wrong on our side… Try again'),
    'IS-371': (D, 'Leave without saving?, with the caption: “In the app, and on a tab or hash change too”'),
    'IS-377': (D, 'You have strayed from the path, with the plain line beneath'),
    'IS-393': (D, 'There is no such place on the map, then the plain fact; the plain banner beside it (lane 1c draws every stop)'),
    'IS-022': (E, 'WIKI-3, lane 6b'), 'IS-047': (E, 'WIKI-7, lane 6c'), 'IS-125': (E, 'WIKI-7, lane 6c'),
    'PR-067': (E, 'PREP-1, lane 5'), 'SE-032': (E, 'TABLE-4, lane 4'), 'SE-154': (E, 'SESS-4, lane 3'),
    'SH-011': pub7, 'SH-013': pub7, 'SH-030': pub7, 'SH-032': (E, 'PUB-1, lane 1c'),
    'TB-014': table1, 'TB-023': table1, 'TB-050': table1, 'TB-051': table1, 'TB-056': table1, 'TB-065': table1,
    'TB-101': (E, 'TABLE-2, lane 4'), 'TB-104': (E, 'TABLE-2, lane 4'),
  },
}

# Placements a person would see or do, with no still showing them. The page fails this script until they are drawn.
MISSING = {}  # the second pass of 2026-09-21 found 3; all drawn since
n = collections.Counter(); unc = []; extra = []
for sid, cls in A.items():
    rows, also = surface(sid)
    ids = rows + also
    miss = MISSING.get(sid, {})
    for rid in ids:
        if rid in cls: n[cls[rid][0]] += 1
        elif rid in miss: n['MISSING'] += 1
        else: unc.append((sid, rid))
    extra += [(sid, k) for k in cls if k not in ids]
    extra += [(sid, k) for k in miss if k not in ids]
assert not unc, unc
assert not extra, extra
print(dict(n), 'total', sum(n.values()), '- unclassified: none')
assert not MISSING, MISSING
