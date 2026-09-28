# Coverage checks

Whether each redesign lane's prototype page draws every feature the [catalogue](../CATALOGUE.md)
places on its surfaces (#696).

## `2026-09-18/` — the audit of lanes 1 to 4

The check that found lanes 1 to 4 had dropped 208 features and half-drawn 146. Five groups ran in
parallel from the brief in [`SPEC.md`](2026-09-18/SPEC.md); each has a `.result.json` (one verdict,
with a quote from the page, for every placement) and a `.summary.md` (counts, and the gaps grouped
by theme). They are a snapshot of the pages as they stood that day. Line numbers and quotes will
drift as the backfills land.

Five findings turned out to be wrong and are corrected on #696: SH-3 `IS-310` and SH-6 `IS-309`
were drawn in lanes 2b and 4; TABLE `SE-004`/`SE-005` belong to the session pages; the SESS-7 "GM
Notes" flag misread D30; and the SESS phone app bar is the shell decision of 15 September.

## Per-lane assertions

From lane 5 on, every lane (and every backfill) classifies each of its placements before its PR and
asserts that none is left over. The script reads the current catalogue, so rerunning it after a
catalogue change shows at once whether a new row landed on the lane's surfaces unclassified.

| Script | Surfaces | Result when committed |
|---|---|---|
| [`lane1.py`](lane1.py) | SH-1 to SH-6, SH-8, SH-9 (the shell; SH-7 is lane 2c's) | 59 placements: 40 drawn, 8 replaced, 9 behaviour, 1 elsewhere, 1 deferred |
| [`lane2.py`](lane2.py) | CAMP-1, CAMP-2, CAMP-3, CAMP-8 | 118 placements: 99 drawn, 7 replaced, 11 elsewhere, 1 deferred |
| [`lane2b.py`](lane2b.py) | CAMP-9 to CAMP-17 (Settings) | 149 placements: 126 drawn, 2 replaced, 18 elsewhere, 2 deferred, 1 behaviour |
| [`lane3.py`](lane3.py) | SESS-1 to SESS-5, SESS-7 | 238 placements: 185 drawn, 29 replaced, 5 behaviour, 15 elsewhere, 4 deferred |
| [`lane4.py`](lane4.py) | TABLE-1 to TABLE-5 | 207 placements: 139 drawn, 12 replaced, 15 behaviour, 26 elsewhere, 15 deferred |
| [`lane6.py`](lane6.py) | CAMP-18 to CAMP-20, WIKI-4, SESS-6 (lane 6a, talking) | 40 placements: 38 drawn, 2 replaced |
| [`lane6b.py`](lane6b.py) | WIKI-1 to WIKI-3, WIKI-5, WIKI-6, WIKI-17, WIKI-18 (lane 6b, reading the wiki) | 187 placements: 138 drawn, 32 replaced, 15 elsewhere, 2 behaviour |
| [`lane6c.py`](lane6c.py) | WIKI-7 to WIKI-10, WIKI-16 (lane 6c, writing the wiki) | 188 placements: 145 drawn, 18 replaced, 24 elsewhere, 1 behaviour |
| [`lane6d.py`](lane6d.py) | WIKI-11 to WIKI-15 (lane 6d, the party and its world) | 114 placements: 86 drawn, 15 replaced, 11 elsewhere, 1 behaviour, 1 deferred |
| [`lane7.py`](lane7.py) | ADMIN-1 to ADMIN-15 (lane 7, Admin) | 191 placements: 163 drawn, 19 replaced, 9 elsewhere |
| [`lane8.py`](lane8.py) | EXT-1 to EXT-8 (lane 8, outside the app) | 71 placements: 55 drawn, 3 replaced, 7 elsewhere, 1 behaviour, 5 deferred. After lane 10's drawings (#736, 26 September): 80 on EXT, 61 drawn, 6 replaced (D96, D151), 7 elsewhere, 1 behaviour, 5 deferred; plus 11 drawn here and placed on CAMP-12, CAMP-13, SESS-2, TABLE-4 and HOME-6, which checks they stay placed there |
| [`lane1c.py`](lane1c.py) | PUB-1 to PUB-12 (lane 1c, the public pages) | 109 placements: 89 drawn, 4 replaced, 6 elsewhere, 10 behaviour |
| [`lane9.py`](lane9.py) | WIKI-19 (lane 9, stat blocks and character sheets) | 38 placements: 37 drawn, 1 deferred |
| [`lane1b.py`](lane1b.py) | HOME-1 to HOME-7 (lane 1b, Home and you; written 2026-09-21, after the draw) | 114 placements: 102 drawn, 7 replaced, 2 behaviour, 3 elsewhere |
| [`lane2c.py`](lane2c.py) | CAMP-4 to CAMP-7, SH-7 (lane 2c, the rest of a campaign; written 2026-09-21, after the draw) | 107 placements: 65 drawn, 10 replaced, 5 behaviour, 27 elsewhere |
| [`lane5.py`](lane5.py) | PREP-1 to PREP-4 (lane 5, Prep; written 2026-09-21, after the draw) | 223 placements: 156 drawn, 40 replaced, 9 behaviour, 16 elsewhere, 2 deferred |

Run with `python coverage/lane3.py` (and so on) from this folder's parent.
