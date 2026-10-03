"""Shell backfill: every SH placement in the catalogue except SH-7 (lane 2c's), classified.

SH-1 to SH-5 and SH-9 are drawn on lane 1's page; SH-6 and SH-8 on lane 2's, which drew the
campaign chrome.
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
A = {
  'SH-1': {
    'CA-001': (C, 'the wordmark goes Home, and every Contents ends with All campaigns'),
    'CA-002': (D, 'the crumb names the campaign'), 'SH-008': (B, 'one shell'), 'SH-017': (D, 'the wordmark'),
    'SH-023': (C, 'the identity disc'), 'SH-028': (B, 'fetched once'), 'SH-029': (C, 'the phone bar'),
    'IS-158': (D, 'the bell and its badge'), 'IS-198': (D, 'the bell before the disc; the phone bar'),
    'IS-298': (D, 'the search box'), 'IS-303': (C, 'a real search box in the phone bar'),
    'IS-304': (D, 'lane 2: the live bar'), 'IS-307': (D, 'lane 2: the live bar on a phone'),
  },
  'SH-2': {
    'SH-018': (C, 'the Contents lists every campaign; never a dropdown'), 'SH-019': (D, 'One campaign; None yet'),
  },
  'SH-3': {
    'SH-020': (D, 'the Contents'), 'SH-021': (D, 'Running it: Prep, GM only'), 'SH-022': (B, 'stays on session pages'),
    'IS-157': (D, 'Discussions'), 'IS-310': (D, 'lane 2b: the Contents opens into the nine'),
  },
  'SH-4': {
    'SH-015': (B, 'applies at the root'), 'SH-024': (D, 'Profile'), 'SH-025': (D, 'Admin'), 'SH-026': (C, 'Auto / Light / Dark'),
    'SH-027': (D, 'Sign out'), 'SH-037': (D, 'Auto follows the device'), 'SH-038': (B, 'remembered'),
    'SH-039': (B, 'a private window forgets'), 'IS-190': (D, 'lane 1b: the menu, hosted and self-hosted'),
    'IS-197': (D, 'the account menu'), 'IS-293': (E, 'PUB-10, lane 8'), 'IS-362': (D, 'lane 1b: Plan & billing'),
  },
  'SH-5': {
    'IS-150': (B, 'who is notified'), 'IS-151': (B, 'followers'), 'IS-159': (D, 'the panel'),
    'IS-160': (D, 'Mark all read; each unread row'), 'IS-161': (B, 'built when opened'),
    'IS-162': (D, 'A thread that was deleted'), 'IS-158': (D, 'the badge'), 'IS-198': (D, 'the bell in the bar'),
    'IS-468': (B, 'WIKI-19, #1007: the row "Level 4 is waiting for Tam Ridley" (D255); one more kind in the panel, not drawn'),
    'IS-466': (D, 'Show older, #1000'),
  },
  'SH-6': {
    'IS-304': (D, 'the live bar'), 'IS-305': (D, 'the session and the running time'),
    'IS-306': (D, 'three states'), 'IS-307': (D, 'on a phone'), 'IS-308': (C, 'IS-308: the bar stays in its campaign'),
    'IS-309': (D, 'lane 4: no live bar in Table mode'),
  },
  'SH-8': {
    'CA-005': (D, 'Nobody is GM'), 'CA-006': (D, 'You have been offered the campaign; being accepted'),
    'CA-007': (D, 'Your own offer, still out'), 'CA-008': (D, 'Discord has stopped delivering'),
    'CA-009': (D, 'Archived; restoring'), 'IS-193': (D, 'Read-only: the owner, a GM, a player'),
  },
  'SH-9': {
    'IS-298': (D, 'the search box'), 'IS-299': (D, 'one campaign only'), 'IS-300': (D, 'grouped by kind'),
    'IS-301': (D, 'a player searches'), 'IS-302': (D, 'GM only'), 'IS-303': (C, 'a real box in the phone bar'),
    'IS-482': (D, 'the page behind “All N”, and on a phone (#1033)'),
    'IS-483': (X, '#1033, built without a drawing: Find’s preview (IS-380, drawn on TABLE-1) in a dialog named for the rule; said in the caption'),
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
