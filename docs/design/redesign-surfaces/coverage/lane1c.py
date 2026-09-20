"""Lane 1c: every placement on the public pages (PUB-1 to PUB-10), classified.

#659 scoped these to lane 1 ("shell, Home, public pages"); lane 1 drew only the shell, and #696's sweep of
unowned surfaces did not list them. Found while drawing lane 7, and drawn as their own lane.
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
route = (B, 'a route, with nothing of its own to see')
joinIn = (D, 'Sign in to join, and coming straight back')
guide = (D, 'the guide, its sections listed and its opening drawn')
A = {
  'PUB-1': {
    'SH-001': route, 'SH-014': (B, 'loaded eagerly, so a signed-out visit needs no second download'),
    'SH-031': (B, 'a page of your own sends you here'),
    'SH-032': (C, 'proposed: a session that ran out says so, where today it is silent'),
    'SH-073': (B, 'already signed in: it goes to Home before it paints'),
    'SH-074': (D, 'Checking'), 'SH-075': (D, 'Quest Board, and what it is for'), 'SH-076': (D, 'Sign in'),
    'SH-077': (D, 'New here? the two guides'), 'SH-087': joinIn, 'SH-152': (D, 'After deleting your account'),
  },
  'PUB-2': {
    'SH-002': route, 'SH-078': (D, 'With a reason; Without one'),
    'SH-079': (D, 'the warning, and “Sign-in failed”'), 'SH-080': (D, 'Back to sign in'),
  },
  'PUB-3': {
    'SH-004': (B, 'outside the app’s chrome, as it is drawn'),
    'SH-081': (D, 'Looking it up'), 'SH-082': (D, 'It does not work, and why it says no more'),
    'SH-083': (D, 'The invitation'), 'SH-084': (D, 'Already in it'), 'SH-085': (D, 'Joining'),
    'SH-086': (D, 'It did not go through'), 'SH-087': joinIn, 'SH-088': (D, 'The GM approves who joins'),
    'SH-089': (D, 'a join that raced another tab lands on Already in it'),
    'SH-090': (B, 'joining goes straight into the campaign'), 'SH-091': (D, 'New to Quest Board?'),
    'IS-196': (D, 'proposed: the invitation says the table records its sessions'),
    'IS-357': (D, 'a pasted link reads the same both ways (D46)'),
  },
  'PUB-4': {
    'CA-242': (D, 'Shared'), 'SH-003': route, 'SH-120': (D, 'Loading'),
    'SH-121': (D, 'It would not load, with somewhere to go'),
    'SH-122': (C, 'proposed: the header’s link goes somewhere that exists'),
    'SH-123': (D, 'Sessions, played, ahead, cancelled'),
    'SH-124': (D, 'How often they play; and too few sessions for an average'),
    'SH-125': (D, 'Who was there; and nobody yet'),
    'SH-126': (D, 'a rate carries its number and a word, not only a colour'),
    'SH-127': (D, 'counted from when each person joined'),
  },
  'PUB-5': dict({
    'SH-005': route, 'SH-092': (D, 'The index'), 'SH-093': (D, 'A guide that does not exist'),
    'SH-094': (D, 'A guide'), 'SH-095': (B, 'internal links stay in the app; the rest open a new tab'),
    'SH-096': (D, 'Quest Board › Help'), 'SH-097': (D, 'the cross-link at the foot'),
    'SH-098': guide, 'SH-109': guide, 'SH-072': (E, 'HOME-1, lane 1b: the footer link'),
    'SH-077': (D, 'the link from sign in'), 'SH-091': (D, 'the link from an invitation'),
  }, **{k: (D, 'listed in the guide it belongs to') for k in
        ['SH-%03d' % n for n in list(range(99, 109)) + list(range(110, 120))]}),
  'PUB-6': {
    'AD-151': (C, 'ADMIN-13 (lane 7) now holds the notices; this is where a reader lands'),
    'API-016': (D, 'where to write, published from Admin'), 'IS-186': (D, 'Licences & notices'),
    'AD-108': (D, 'each pack’s licence line'), 'AD-149': (D, 'its terms'), 'AD-150': (D, 'its required notice'),
    'AD-111': (E, 'ADMIN-11, lane 7: turning a pack off'), 'API-017': (E, 'ADMIN-13, lane 7: publishing the address'),
  },
  'PUB-7': {
    'SH-009': (C, 'proposed: a page that says the address does not exist, not a double redirect'),
    'SH-010': (D, 'A page that crashed'), 'SH-011': (D, 'Waiting for a page'),
    'SH-012': (D, 'Quest Board could not start'), 'SH-013': (D, 'A new version landed mid-visit'),
    'SH-030': (D, 'Checking your session'),
    'EX-053': (E, 'EXT-7, lane 8: offline'), 'EX-055': (E, 'EXT-7, lane 8: nothing of yours is kept on the device'),
  },
  'PUB-8': {
    'IS-251': (D, 'Who you are'), 'IS-252': (D, 'Backups, with a restore checked'), 'IS-253': (D, 'The key'),
    'IS-254': (D, 'What is kept'), 'IS-255': (D, 'The models, tested here'), 'IS-256': (D, 'Discord'),
    'IS-257': (D, 'Ready, with what was skipped'), 'IS-258': (D, 'and afterwards, in Admin'),
  },
  'PUB-9': {'EX-047': (D, 'The link ran out'), 'EX-048': (D, 'Already linked to another account')},
  'PUB-10': {'IS-293': (D, 'Accessibility')},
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
