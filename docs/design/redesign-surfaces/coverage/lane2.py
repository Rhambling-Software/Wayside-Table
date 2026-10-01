"""Lane 2 backfill: every CAMP-1/2/3/8 placement in the catalogue, classified against the page.

Settings (CAMP-9..17) is lane 2b's, and has its own script.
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
d16 = (C, 'D16: the panel goes; the filter stays and search is the app bar’s')
A = {
  'CAMP-1': {
    'CA-010': (D, 'Getting this campaign going · 3 left; hidden; the timezone not set yet; an archived campaign'),
    'CA-011': (D, 'The timezone not set yet: Set timezone'), 'CA-012': (D, 'Get the invite link'), 'CA-013': (D, 'Connect Discord'),
    'CA-014': (D, 'New session'), 'CA-015': (D, 'Hide this; Hidden'), 'CA-243': (D, 'A player, on a phone'),
    'IS-003': (C, 'D17: one time, the reader’s own'), 'IS-355': (D, 'About the campaign (D45)'),
    'IS-006': (D, 'Previously on'), 'IS-011': (D, 'Are you in?'), 'IS-205': (D, 'Flag a concern'),
    'IS-213': (X, 'post-session prompt, not specified yet'), 'IS-231': (D, 'pronouns in the roster'),
    'SE-006': (D, 'Previously on; when it would not load; absent with nothing to recap'),
    'SE-017': (D, 'A session at risk'), 'SE-025': (D, 'Saving; A maybe; Out; It did not save'),
    'SE-026': (D, '6 of 6 have answered'), 'SE-027': (D, 'the roster'), 'SE-147': (D, 'Google Calendar'),
    'SE-148': (D, 'Download .ics'), 'SE-149': (C, 'D20: no .ics note'), 'SE-150': (D, 'Add to your calendar, gone mid-session'),
  },
  'CAMP-2': {
    'CA-092': d16, 'CA-093': d16, 'CA-094': (C, 'D16: the transcript switch in the app-bar search'),
    'CA-095': (D, 'One letter; Searching'), 'CA-096': (D, 'marked matches; a played session’s line starts with its day'),
    'CA-097': (D, 'Nothing found; A filter that matches nothing'), 'CA-098': (D, 'Search is not answering'),
    'CA-122': (D, 'Upcoming / Completed / Cancelled'),
    'CA-123': (C, 'New session opens the form as a page; Cancel there is the way back'),
    'CA-143': (D, 'Empty, and the ways of saying so'),
    'CA-144': (D, 'Being played now; Voting; Pencilled in; confirmed; played; cancelled'),
    'CA-145': (D, 'Prep'), 'CA-146': (D, 'Mark as played on the row being played'),
    'CA-147': (D, 'Completed · the GM: Mark as not played, and its confirmation'),
    'CA-148': (D, 'Reuse'), 'CA-149': (D, 'Merge notes'), 'CA-150': (D, 'Reinstate'), 'CA-151': (D, 'Load more; Loading more'),
    'CA-194': (D, 'Merge notes; Fetching the note'), 'CA-195': (D, 'Move it into'),
    'CA-197': (D, 'Nowhere chosen; Moving; It did not move'),
    'CA-014': (E, 'CAMP-1'), 'CA-243': (D, 'On a phone'), 'IS-368': (D, 'lane 2c: every other Monday · Manage the series'),
  },
  'CAMP-3': {
    'CA-062': (E, 'CAMP-9: Close a time vote after; the vote’s hint follows it'),
    'CA-063': (E, 'CAMP-9: Fewest players; CAMP-1 draws the at-risk warning'),
    'CA-124': (E, 'CAMP-4, lane 2c: the series-created banner'),
    'CA-125': (D, 'Title; Title template'), 'CA-126': (D, 'Hovering an idea'), 'CA-127': (D, 'The LLM is not answering'),
    'CA-128': (D, 'Asking for new ones; Being generated; Asking failed'), 'CA-129': (D, 'What it is about, gone for a series'),
    'CA-130': (D, 'Let them vote / I know the time / Pencil it in'), 'CA-131': (D, 'I know the time; A recurring series'),
    'CA-132': (D, 'The campaign has no timezone yet'), 'CA-133': (D, '2 unavailable'), 'CA-134': (D, '+ Add another time'),
    'CA-141': (D, 'It was not created; Fewer than two times'), 'CA-142': (D, 'Creating'),
    'CA-214': (D, 'the day, hour, minute and AM/PM picker'), 'CA-215': (D, 'A time set before the picker; the series hint'),
    'SE-011': (D, 'Editing Session 14; lane 3: Editing it'), 'SE-012': (D, 'Editing Session 14, with ideas'),
    'CA-014': (E, 'CAMP-1'), 'CA-123': (C, 'New session opens the form as a page'), 'CA-148': (D, 'Reused from a cancelled session'),
    'CA-207': (E, 'SESS-1, lane 3: the vote grid'), 'PR-042': (E, 'PREP-1, lane 5: Series titles'), 'PR-044': (E, 'PREP-1, lane 5'),
    'SE-018': (E, 'SESS-2, lane 3: Moving it'), 'SE-019': (D, 'Fewer than two times; lane 3: Going back to voting'),
    'SE-100': (E, 'SESS-3, lane 3: the checklist'),
  },
  'CAMP-8': {
    'IS-416': (E, 'WIKI-19, lane 9'),
    'IS-464': (E, 'WIKI-19, lane 9: "Carry on with …", built in lane 11 PR 15'),
    'CA-004': (D, 'Queued'), 'CA-025': (D, 'At this table · 6'), 'CA-026': (D, 'Invite players, opened: Hide invite'),
    'CA-027': (D, 'Add someone'), 'CA-028': (D, 'Leaving'), 'CA-029': (D, 'Hand over ownership…; Handing it over; Just Dana; An offer already out'),
    'CA-031': (D, 'Invite players, opened'), 'CA-032': (D, 'Waiting for you to approve; Approving'),
    'CA-033': (D, 'Add someone: hosted, self-hosted, Looking, Nobody found'), 'CA-034': (D, 'GM / Player'),
    'CA-035': (D, 'Owner'), 'CA-036': (D, '(you)'), 'CA-037': (D, 'the name links to the wiki; Sheet ↗'),
    'CA-038': (D, 'Playing now; Past character; Play this one; Edit'), 'CA-039': (D, 'Edit; + Add a character'),
    'CA-040': (D, 'Make GM / Remove GM; Removing Marcus as GM; Step down as GM (D57)'), 'CA-041': (D, 'Erase recordings'),
    'CA-042': (D, 'Remove, and who cannot be removed'), 'CA-043': (D, 'A character, edited'), 'CA-044': (D, 'Priya edits Ossian Vale'),
    'CA-045': (D, 'Dana edits Marcus’s character: Wiki page'), 'CA-046': (D, 'Save / Cancel / Delete character; Saving; Deleting'),
    'CA-047': (D, 'Imported, with nobody attached'), 'CA-048': (D, 'Halvard Crane, linked'), 'CA-049': (D, 'Player owner of …'),
    'CA-050': (D, 'Finding the account; Nobody by that name'), 'CA-203': (D, 'Erase a member’s recordings'),
    'CA-204': (D, 'Type Ade to confirm'), 'CA-205': (D, 'Rewrite the summaries afterwards'), 'CA-206': (D, 'Erasing; It did not start'),
    'CA-225': (D, 'Nobody found: the link'), 'IS-200': (D, 'the page itself'), 'IS-230': (D, 'pronouns by the name'),
    'IS-272': (D, 'Members, with Foundry: looked up by name'), 'IS-273': (D, 'AC · HP · Perception; Open in Foundry ↗'),
    'IS-274': (D, 'Synced 2 hours ago'), 'IS-275': (D, 'Refresh; Synced 9 days ago; Fetching from Foundry…'),
    'IS-276': (D, 'Character sheet, a link'), 'IS-382': (D, 'Add someone · a hosted / self-hosted server (D56)'),
    'IS-383': (D, 'Two GMs; Stepping down (D57)'),
    'CA-003': (D, 'When an action fails'), 'CA-012': (D, 'Invite players, opened'),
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
