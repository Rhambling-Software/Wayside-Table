"""Lane 5: every placement on the prep surfaces (PREP-1 to PREP-4), classified.

PREP-1 the prep sheet for a session, PREP-2 the margin's tool drawers, PREP-3 generation history,
PREP-4 planning for the whole campaign. The page is prototype/lane5.html.

Placements a person would see and no still shows are in MISSING, not in A, so this script fails
until they are drawn.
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
sheet = (E, 'PREP-1, this lane')
planning = (E, 'PREP-4, this lane')
quests = (E, 'WIKI-13, lane 6d: “They are placed on WIKI-13 now, for lane 6.”')
foundry = (X, 'P2: no Foundry connection yet; it waits for v5.x (#5, #6, #9, #154, #156)')
A = {
  'PREP-1': {
    'IS-442': (D, 'Beats: Suggest the next beat — one beat, Add / Another (D186)'),
    'PR-003': (D, 'Names being warmed'), 'PR-042': (D, 'Titled: Titled this session; It did not save'), 'PR-067': (D, 'Leaving with text unsaved'), 'IS-331': (D, 'A sheet before it is written: What I want, empty'), 'IS-334': (D, 'A sheet before it is written: nothing carried forward'), 'IS-339': (D, 'Renaming a scene, and a card with no scene yet'), 'IS-342': (D, 'A one-off session, no Suggest a title; Titled'),
    'CA-183': (D, 'the Contents, under Running it: “Prep · Session 14”, current on every sheet still'),
    'PR-001': (D, 'the app bar: The Amberwake Accord › Session 14 › Prep'),
    'PR-002': (D, 'Prep — Session 14'),
    'PR-004': (D, 'the sheet’s header: “Open the table”, and the Shelf section’s “Open the board”'),
    'PR-005': (D, 'Loading: “Loading the sheet…”'),
    'PR-006': (D, 'It would not load: “This sheet could not be loaded” · “Nothing on it has been lost.”'),
    'PR-007': (D, 'Someone who is not the GM: “You have strayed from the path”'),
    'PR-008': (B, 'a prefetch fired once, silently, per the row itself: nothing is painted'),
    'PR-009': (C, 'moved into the tool it affects: “It belongs in Names, the one tool it affects” (Names not ready)'),
    'PR-014': (B, 'a URL parameter; the sheet is one session’s and opens on it'),
    'PR-017': (C, 'D40: the sheet saves itself, so there are no unsaved notes to discard on a switch'),
    'PR-021': (C, 'D38, IS-259, IS-342: all three leave the palette — the seven drawers have no Session Prep'),
    'PR-022': (C, 'D38: “The plan”, the sheet’s own section under Beats'),
    'PR-023': (C, 'D38: one sheet per session, so no picker — “Drafting from the sheet above”'),
    'PR-024': (C, 'Beat Planner folds into Beats (#534): the sheet’s Beats section is the editor'),
    'PR-025': (C, 'D39: “What I want from this session” is a kept section of the sheet'),
    'PR-026': (D, 'Nothing scheduled: “No session to prep”'),
    'PR-027': (D, 'Drafting: “Drafting from the sheet above · 0:24 · usually under a minute”'),
    'PR-028': (D, 'the drafted plan: Strong start, Scenes, Secrets & clues, NPCs, Loose ends'),
    'PR-029': (D, 'Odile Marsh as a link; “The assay clerk … not in the wiki”'),
    'PR-030': (C, 'D38: the plan is written into the sheet — “Drafted Wed 08:31” — so there is nothing to save to it'),
    'PR-031': (C, 'D40: the header carries the write state instead — “Not saved yet”'),
    'PR-032': (D, 'IS-330, per part: “Add to shelf” / “On the shelf”'),
    'PR-033': (C, 'D39: the sheet keeps the plan for good, so there is no run to restore'),
    'PR-034': (C, 'D38: one sheet per session — “Prep — Session 14”'),
    'PR-035': (C, 'Beat Planner folds into Beats (#534)'),
    'PR-036': (C, 'the same fold; the page-level “No session to prep” is drawn'),
    'PR-037': (C, 'Beat Planner folds into Beats (#534)'),
    'PR-038': (C, 'one editor, so there is no second copy to reload (#534)'),
    'PR-039': (C, 'IS-342: “Suggest a title” on the sheet, drawn both ways round'),
    'PR-040': (C, 'IS-342: it sits on that session’s own sheet — “Sessions · Session 15 · every other Monday”'),
    'PR-041': (C, 'IS-342: the button is on a recurring session’s sheet, so there is no list to be empty'),
    'PR-043': (D, '“Nothing to suggest from yet: this is the first session of the series.”'),
    'PR-044': (D, 'the form under it: Title, “A line to go with it”, Save the title'),
    'PR-045': (C, 'IS-342: no occurrence picker — the button belongs to the session whose sheet it is on'),
    'PR-046': (C, 'IS-342: the tool goes; Re-open lives in History (PR-151)'),
    'PR-060': (D, 'Loading: “Nothing is editable until the sheet has arrived … (PR-060)”'),
    'PR-061': (D, 'It would not load: “Nothing on it has been lost.” with Try again'),
    'PR-062': (D, 'Changed in another window: “Your edits since then are still here, and not saved.”'),
    'PR-063': (C, 'D40: “There is no Save button anywhere on it (D40)”'),
    'PR-064': (C, 'D40: the header says it — “Saved 08:32”'),
    'PR-065': (D, 'Could not save: “Not saved yet” · “Quest Board cannot be reached”'),
    'PR-066': (B, 'the conditional write itself; what a person sees is the conflict state, drawn'),
    'PR-068': (B, 'a background reload, held off while dirty; what shows is the conflict state, drawn'),
    'PR-137': (C, 'IS-341: “The separate session picker goes.”'),
    'PR-145': (D, 'Busy: “Writing… 0:03 · usually a few seconds”; the plan’s “0:24 · usually under a minute”'),
    'PR-146': (C, 'the result lands in the sheet instead: “It will appear here when it is done.” (PR-146)'),
    'PR-147': (D, 'It failed: “The model did not answer. The sheet above is untouched.”'),
    'SE-003': (E, 'SESS-2, lane 3'),
    'TB-086': (D, 'the sheet’s header: “Open the table”'),
    'IS-319': (D, 'Making a scene with nothing in it; Kettlebridge: “Empty” · “Nothing in it yet.”'),
    'IS-328': (D, 'not drafted yet / Drafting / the drafted plan / Redraft'),
    'IS-329': (D, '“The beats changed at 09:12, after this was drafted.” with Redraft'),
    'IS-330': (D, 'each scene, secret and NPC: “Add to shelf” / “On the shelf”'),
    'IS-332': (D, '“4 kept · newest at the bottom”, Remove, and the sheet’s History section it returns to'),
    'IS-333': (D, '“Pinned · carries to Session 15 and on”; Unpinning Pike'),
    'IS-335': (D, 'Session 10’s sheet: “Carried from Session 8 · pinned until Session 11”'),
    'IS-337': (D, 'Saved / Saving / Could not save / Changed in another window'),
    'IS-338': (D, 'On a phone: the sheet in one column, and Tools open on Names'),
    'IS-354': (D, 'Nothing scheduled: “Plan without a date”'),
    'CA-145': (E, 'CAMP-2, lane 2'),
    'IS-318': (E, 'TABLE-1, lane 4'),
    'IS-475': (D, '#scenes, “Deleting a scene” (Delete beside Rename, with Undo), its one-card and empty forms, “It was not deleted”, “An Undo that did not work”, and “File it in”'),
    'IS-347': planning,
    'IS-348': planning,
    'IS-352': planning,
  },
  'PREP-2': {
    'IS-442': (D, 'the Story arcs drawer: Suggest the next beat (D186)'),
    'PR-119': (D, 'Nothing to describe'), 'PR-124': (D, 'No subject for the table'), 'PR-131': (D, 'No source for the loot'), 'PR-138': (D, 'Picking an article: Results, by kind; Searching; Nothing matches'), 'IS-278': (D, 'No Foundry that can take an actor'),
    'PR-010': (D, 'the margin: seven drawers, the open one expanded'),
    'PR-011': (C, 'D42: a Tools button opens them as a sheet — “Tools, open on Names”'),
    'PR-012': (D, 'the drawer’s sub-tabs as chips: Instant NPC / Voice cues, Read-aloud / Random table / Loot / Rumours'),
    'PR-013': (B, 'a URL parameter; what it does — a drawer open — is drawn'),
    'PR-015': (D, 'History: Re-open on every finished row'),
    'PR-016': (B, 'clearing a pending seed: nothing is painted'),
    'PR-018': (C, 'D40 saves the sheet itself; D38 takes the tool’s session field away'),
    'PR-059': (D, 'Arc suggestions: “Add all to shelf”'),
    'PR-069': (C, 'D44: the rumour mill moves into Improv; the Quests drawer shows what is open'),
    'PR-081': (D, 'Improv, on Rumours: four rumours'),
    'PR-082': (D, 'the count field, value “4”'),
    'PR-083': (D, 'the grounding chip: Tidewatch Company'),
    'PR-084': (D, 'True / Distorted / False on each rumour, in words'),
    'PR-085': (D, '“As a plot thread” on each rumour'),
    'PR-086': (D, 'Copy on each rumour; the Copy still: “Copied”'),
    'PR-087': (D, 'Improv: “Add all to shelf”'),
    'PR-088': (B, 'a restore that deliberately does not happen: nothing to draw'),
    'PR-089': (D, 'NPCs: Instant NPC / Voice cues, and “Instant NPC, voice cues” under the drawer’s name'),
    'PR-090': (D, 'the drawn NPC: Aldous Pellow, clerk at the Kettlebridge assay office'),
    'PR-091': (D, 'no inputs, and “Conjure another” beside the drawn NPC'),
    'PR-092': (D, 'No NPC ready: “Another is being made now.”'),
    'PR-093': (D, '“No NPC is ready yet.”'),
    'PR-094': (D, 'name, pronouns, post, Wants, Hides, Voice'),
    'PR-095': (D, 'Save to the wiki: a title and a kind; then “In the wiki as Aldous Pellow”'),
    'PR-096': (D, 'the NPCs drawer’s result row: Add to shelf'),
    'PR-097': (B, 'the pool warmed in the background, per the row: not user-visible'),
    'PR-098': (D, 'Voice cues, for Odile Marsh'),
    'PR-099': (D, '“For” with the Odile Marsh chip, and “Find her voice”'),
    'PR-100': (D, 'the three cues, as a list'),
    'PR-101': (D, 'Append to Odile Marsh / Save to the wiki / Copy'),
    'PR-102': (B, 'a restore that deliberately does not happen: nothing to draw'),
    'PR-103': (D, 'Names: a kind, a feel, and four names with descriptions'),
    'PR-104': (C, 'IS-341: “The separate session picker goes.”'),
    'PR-105': (D, 'the “Kind of name” select; the drawer reads “13 kinds”'),
    'PR-106': (D, '“A feel, if you want one”, and Names, with a feel'),
    'PR-107': (D, '“Make four” with a feel; “Another four” from the ready-made set'),
    'PR-108': (D, 'the Ready-made chip'),
    'PR-109': (D, 'the editable description, Save to the wiki, Another description'),
    'PR-110': (D, '“Save to the wiki” on a name, and “In the wiki as …”'),
    'PR-111': (D, '“Another description”'),
    'PR-112': (D, 'Names not ready: “Ready-made names are not available right now.”'),
    'PR-113': (C, 'IS-343 (#693): the Names run is in History, with Insert into Session 14 and Re-open'),
    'PR-114': (C, 'D44: the drawer is “Improv”'),
    'PR-115': (D, 'Read-aloud: the assay yard at dusk'),
    'PR-116': (D, '“What to describe”: the assay yard at dusk'),
    'PR-117': (D, 'the chip: “or pick an article”'),
    'PR-118': (D, 'the Tone select: Ominous'),
    'PR-120': (D, 'the one-liner in italic, then the paragraph'),
    'PR-121': (D, 'Read-aloud: Save to the wiki and Copy; Append only where an article was the subject'),
    'PR-122': (D, 'Read-aloud: Add to shelf'),
    'PR-123': (D, 'Random table: what the surveyors want'),
    'PR-125': (D, 'the Die select: d6'),
    'PR-126': (D, 'the grounding chip: Tidewatch Company'),
    'PR-127': (D, 'the table itself: d6 and “The surveyors want”'),
    'PR-128': (D, 'Random table: Save to the wiki and Copy, with no Append'),
    'PR-129': (D, 'Random table: Add to shelf'),
    'PR-130': (D, 'Loot parcel: found in the camp in the Halls'),
    'PR-132': (D, '“level 6, five of them”'),
    'PR-133': (D, 'the flavour line, then Tidewatch scrip 40 gp, Assay loupe 15 gp, Half a brass key'),
    'PR-134': (D, '“Save as an item”, per item'),
    'PR-135': (D, '“Add to the ledger”, per item'),
    'PR-136': (D, 'Loot: Add to shelf on the whole parcel'),
    'PR-139': (D, 'the numeric fields: “How many” at 4, the arc count at 3'),
    'PR-140': (D, 'Save to the wiki: title, kind, Save / Cancel; then a link to the article'),
    'PR-141': (D, 'Append to an article: “A draft of Odile Marsh is waiting for you.” with Review it'),
    'PR-142': (D, 'Copy: “Copied”'),
    'PR-143': (C, 'IS-341: “The separate session picker goes.”'),
    'PR-144': (C, 'IS-341: the target is this sheet’s session, so the picker and its empty state go'),
    'TB-085': (D, '“Add to the shelf, in”: this session, and which scene'),
    'IS-172': (D, 'the Rules & bestiary drawer’s search, and the Wiki drawer’s'),
    'IS-472': (D, '#tools, “Rules & bestiary, reading a result” and “Wiki, reading a result”: Insert and “Back to results”; loading, would not load, inserted; and #phone, “Tools, reading a rule”'),
    'IS-259': (C, 'settled in lane 5: “Beat Planner folds into Beats (#534)”'),
    'IS-277': foundry,  # drawn: Before the session: “Send to Foundry”
    'IS-282': foundry,  # drawn: During it: the split button, in the NPCs drawer
    'IS-340': (D, 'Improv (D44): read-aloud, tables, loot and rumours, keeping “As a plot thread”'),
    'IS-341': (D, 'the scene menu: No scene, The coast road, Sallow Reach ferry, Kettlebridge'),
    'IS-343': (D, 'Names in History with Re-open, and “Insert into sheet” / Add to shelf in the drawer'),
    'IS-345': (D, 'the Story arcs and Quests drawers: what is open, Suggest, Add, “The quest log”'),
    'API-008': (D, 'the Rules & bestiary drawer: a search across the campaign’s packs'),
    'API-009': (D, 'the sheet’s Rules & bestiary section: the adder’s stat line, Concealed’s text, each with its pack'),
    'IS-171': (D, 'the drawer’s search, in Bestiary and Rules groups'),
    'IS-189': (X, '“Asking the rules (IS-189) is still speculative, so the Rules & bestiary drawer draws search only.”'),
    'IS-283': foundry,  # drawn: During it: “Send to the live scene”
    'IS-284': foundry,  # drawn: “Send to the actors instead”
    'IS-285': foundry,  # drawn: Sending, sent, not sent: “Not sent: no Foundry is open to receive it”
    'IS-286': foundry,  # drawn: Already in Foundry: “Push the update”
    'IS-288': foundry,  # drawn: “Changed here since it was sent”
    'IS-338': sheet,
    'IS-353': planning,
    'IS-432': (E, 'WIKI-19, lane 9'),
    'PR-014': sheet,
    'PR-021': (C, 'D38: the palette’s seven drawers have no Session Prep'),
    'PR-047': (D, 'the Story arcs drawer: what is open, Suggest the next beat, Suggest new arcs'),
    'PR-055': (D, 'Arc suggestions, in the drawer'),
    'PR-056': (D, 'the count field, value “3”'),
    'PR-057': (D, 'each suggestion: title, premise, “Hooks: …”'),
    'PR-058': (D, 'Accept, on each suggestion'),
    'PR-070': quests,
    'PR-074': quests,
    'PR-075': quests,
    'PR-079': quests,
    'PR-137': sheet,
    'PR-145': (D, 'Busy: “Writing… 0:03 · usually a few seconds”'),
    'PR-146': sheet,
    'PR-147': (D, 'Failed: “That did not work … Nothing you typed is lost.”'),
    'TB-081': (C, 'IS-341: the picker goes; the scene menu targets this sheet’s session'),
    'TB-082': (D, '“Add to shelf” in every tool’s result row'),
    'TB-083': (D, 'Not added to the shelf (TB-083); “On the shelf” is the other outcome'),
    'TB-084': (C, 'IS-341: this sheet’s session is always the target, so there is no empty state'),
  },
  'PREP-3': {
    'PR-148': (D, 'All history: every run of every tool, from every sheet'),
    'PR-149': (D, 'the filter: Everything, The plan, NPCs, Names, Improv, Story arcs — absent on the empty still'),
    'PR-150': (D, 'tool, what it was, the time, and where it lives; “Writing…” and “Failed · the model took too long”'),
    'PR-151': (D, 'Re-open on every finished row'),
    'PR-152': (C, 'D39 retires it: a row says “In Session 14’s sheet” or “Clears in 29 days”'),
    'PR-153': (D, 'Delete on every row it can be asked of; After a delete'),
    'PR-154': (D, 'Before anything has run: “Nothing has been made yet.”'),
    'PR-155': (D, 'It would not load: “History could not be loaded” with Try again'),
    'PR-156': (D, 'a run in flight in the list: “Writing…” with its spinner'),
    'IS-336': (D, '“In Session 14’s sheet” / “Clears in 29 days”'),
    'IS-344': (D, 'After a delete: “Deleted “Four rumours about the Tidewatch”” with Undo'),
    'IS-263': (X, 'the row itself: “(speculative)”'),
    'IS-332': (D, 'a run kept by the sheet it reached: “In Session 14’s sheet”'),
    'IS-343': (D, 'the Names run, with Insert into Session 14 and Re-open'),
    'PR-015': (D, 'Re-open on every finished row'),
    'PR-113': (C, 'IS-343 (#693): Names is in History now'),
  },
  'PREP-4': {
    'PR-054': (D, 'It did not save, against the arcs'), 'IS-347': (D, 'Nothing to plan yet: Nothing scheduled'), 'IS-348': (D, 'Nothing to plan yet: Nothing pinned yet'), 'IS-352': (D, 'Nothing to plan yet: Nothing kept for later'),
    'PR-019': (C, 'D12’s third tier, per IS-351: “Deleted “The Drowned Halls”” with Undo, and no question'),
    'PR-047': (D, 'the Story arcs section: Suggest arcs, Add an arc'),
    'PR-048': (D, 'three arcs in order, with their status chips and notes'),
    'PR-049': (D, 'No arcs yet'),
    'PR-050': (D, 'Add an arc'),
    'PR-051': (D, 'Editing an arc: title, where it stands, notes, Save / Cancel'),
    'PR-052': (D, 'Delete, in the row being edited'),
    'PR-053': (C, 'IS-351: a drag handle that moves an arc either way rather than only up (PR-053)'),
    'PR-055': (D, 'Suggestions waiting, on the planning page'),
    'PR-056': (D, 'the count field, value “3”'),
    'PR-057': (D, 'each suggestion: title, premise, “Hooks: …”'),
    'PR-058': (D, 'Accept adds one as Planned'),
    'IS-346': (D, 'the Contents, under Running it: Planning; and the page itself'),
    'IS-349': (D, 'Scenes: the sessions used in, the cards, Rename, New scene (the Foundry pairing and “Foundry connected” wait for v5.x, P2)'),
    'IS-350': foundry,  # drawn: “Its map was deleted in Foundry” with Pair another
    'IS-351': (D, 'none yet / a list / editing / deleted with Undo / suggestions waiting'),
    'IS-353': (D, 'the margin on the planning page, and For later holding what it makes'),
    'IS-354': (D, '“Plan without a date” goes to For later on the planning page (IS-354)'),
  },
}
# A placement a person would see and no still shows. Not in A: the assert at the end keeps this
# script failing until each one is drawn.
MISSING = {}  # the second pass of 2026-09-21 found 16; all drawn since
n = collections.Counter(); unc = []; extra = []
for sid, cls in A.items():
    rows, also = surface(sid)
    ids = rows + also
    miss = MISSING.get(sid, {})
    for rid in ids:
        if rid in miss: continue
        if cls.get(rid) is None: unc.append((sid, rid))
        else: n[cls[rid][0]] += 1
    extra += [(sid, k) for k in cls if k not in ids]
    extra += [(sid, k) for k in miss if k not in ids]
print(dict(n), 'classified', sum(n.values()),
      '- missing', sum(len(m) for m in MISSING.values()),
      '- of', sum(len(surface(s)[0]) + len(surface(s)[1]) for s in A))
assert not unc, unc
assert not extra, extra
assert not MISSING, MISSING
print('unclassified: none')
