"""Lane 1b: every placement on the person's own pages (HOME-1 to HOME-7), classified.

Home and Needs you (HOME-1), a new campaign (HOME-2), joining one (HOME-3), the campaigns put
away (HOME-4), Profile (HOME-5), notification settings (HOME-6) and Plan & billing (HOME-7).
Page: tools/feedback-site/static/prototype/lane1b.html.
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
  'HOME-1': {
    'IS-213': (D, 'One star, one wish, on Home the day after; Sent'),
    'SH-040': (D, 'Dana, with nothing waiting: Needs you is not there at all, rather than a box saying so'),
    'SH-041': (D, '‘Being played now’ · Session 14, at the top (Dana, Monday at 8:15 PM)'),
    'SH-042': (D, '‘Vote on a time’ · Session 9 · 4 options · closes Fri'),
    'SH-043': (D, '‘Are you in?’ · Mon 22 Sep, 8:00 PM CDT, on Priya’s Home'),
    'SH-044': (D, '‘A transcript to review’ · Session 13 · played Mon 8 Sep'),
    'SH-045': (D, '‘3 wiki suggestions’ · from Session 13'),
    'SH-046': (D, 'each row: ‘Session 14 · The Amberwake Accord · Mon 22 Sep, 8:00 PM CDT’'),
    'SH-047': (D, 'each row ends in its own action: Review, Vote, Answer, Join the table, Decide'),
    'SH-048': (B, 'a row of a kind the build does not know is dropped: its absence is what renders'),
    'SH-049': (C, '‘Needs you would not load’ — it says so, and the campaigns carry on regardless'),
    'SH-052': (C, 'D46: ‘Your campaigns’ with New campaign and Join a campaign; Import is a choice on the new page'),
    'SH-061': (D, 'Loading: ‘Loading your campaigns…’'),
    'SH-062': (C, '‘It would not load’: in words, with a way to try again — today it is raw red text'),
    'SH-063': (D, 'New here: ‘You are not in a campaign yet. Start one, or join one with the link or code…’'),
    'SH-064': (D, 'the card: name, ‘Rules linked’ chip, members, ‘you run it’ / ‘you play’, Open'),
    'SH-065': (D, '‘in 4 days, 22 hours’; ‘being played now’; a fresh campaign shows ‘Nothing scheduled yet’'),
    'SH-066': (D, '‘No campaigns on the go. The ones you have put away are below.’'),
    'SH-072': (C, 'lane 1’s shared footer under every Home still — Help, beside Privacy; both guides are PUB-5’s index'),
    'IS-004': (D, 'the Needs you list, and the Home that has none'),
    'IS-152': (D, '‘2 rumours to decide on’ and ‘A question for you’; Priya: ‘A question for the party’'),
    'IS-216': (B, 'asked once and never again: a rule about frequency, with no still that can show it'),
    'IS-195': (D, 'An ownership offer, hosted: ‘Take over Hollow & Ash?’ · uses your free slot'),
    'IS-308': (D, 'Dana, Monday at 8:15 PM: ‘being played now · Join the table’, seen from Home'),
    'IS-367': (D, '‘1 archived · 1 in the bin’ at the foot of Home; the Homes with none carry no fold'),
  },
  'HOME-2': {
    'SH-050': (D, 'Pathfinder 2e with ‘Rules linked’; Loading the games; None set up here; Something not on the list'),
    'SH-051': (D, 'the picker drawn disabled: <select class="field" disabled><option>Loading game systems…'),
    'SH-053': (D, 'Starting from nothing: Name, Game, What it is about; then Creating, and It failed'),
    'SH-054': (D, 'Created: ‘Tidewater Nights [New] · Mothership · 1 member · you run it’, first in the list'),
    'SH-059': (D, 'Import a file: what an import is, the .zip field, Import disabled until a file is chosen'),
    'SH-060': (D, 'Imported: ‘4 members are waiting to be claimed.’'),
    'IS-222': (D, 'From a template: weekly, every other week voted, or the setup of one of yours'),
    'IS-223': (D, 'A one-shot: ‘One session, pencilled in, with lighter reminders and no arcs.’'),
    'IS-356': (D, '‘How do you want to start?’ — blank, a template, a one-shot, import; then Creating and Created'),
    'IS-469': (X, '#991, built without a drawing: under “Imported …”, the sheets that did not come over and the rules each needs; still to be drawn'),
    'IS-487': (X, '#991 part 2, built without a drawing: under “The file was not imported”, the server’s own sentence for a file over the limit or one it would not read; still to be drawn'),
    'IS-488': (X, '#991 part 2, built without a drawing: under “Imported …”, the files that did not come over, each with its page or map and why; still to be drawn'),
    'IS-491': (X, '#1070, built without a drawing: under “Imported …”, how many rules are linked to their content pack again and how many are not, and why; still to be drawn'),
    'IS-492': (X, '#1054, built without a drawing: between the upload and its answer, one status line, “The file is in, and waiting to be read” then “Reading the file”, and the import found again on the way back; still to be drawn'),
    'IS-376': (D, 'Hosted, no free slot: ‘You have no free campaign slot’, Create waiting, Add a slot'),
  },
  'HOME-3': {
    'SH-055': (D, '‘Invite link or code’ · ‘Paste the link, or type the code’; Joining…; ‘That code has expired’'),
    'SH-056': (D, 'Joined: ‘You are in Hollow & Ash · It is in your campaigns now.’ with the card beside it'),
    'SH-057': (D, '‘Asked to join Tidewater Nights · Its GM approves new players.’, and no card'),
    'SH-058': (D, '‘You are already in Hollow & Ash · Nothing has changed.’'),
    'IS-357': (D, 'a link goes the same way as clicking it, so every outcome reads the same however you arrived'),
  },
  'HOME-4': {
    'SH-068': (D, 'Nothing in the bin: the fold with only Archived'),
    'SH-067': (D, 'Archived: ‘Summer one-shot [Archived]’, dimmed, with no countdown'),
    'SH-069': (D, '‘gone for good in 5 days, 3 hours’; Past its time: ‘waiting for the next clear-out’'),
    'SH-070': (D, 'Restore; and Restoring… disabled'),
    'SH-071': (D, 'It would not load: ‘The bin could not be loaded · Nothing in it has been lost.’'),
    'IS-367': (D, 'Folded: ‘1 archived · 1 in the bin’; and Open'),
    'SH-066': (D, 'Everything put away: the fold open, since it holds all there is'),
  },
  'HOME-5': {
    'SH-139': (D, 'Saving your times; Times saved; Two that did not save'), 'SH-142': (D, 'Adding…; Until is before From'),
    'EX-046': (D, 'Make a calendar link; the link with Copy; Make a new link; Turn it off'),
    'EX-049': (D, 'Straight after linking Discord — the page Discord sends you back to says it worked'),
    'SH-128': (C, 'IS-366/D21: the app bar carries ‘You › Profile’; its own Back to Dashboard header goes'),
    'SH-129': (D, '‘Signed in as Dana Whitlock, the name your sign-in gives.’'),
    'SH-130': (D, 'Display name ‘Dana’, placeholder ‘Dana Whitlock’, ‘Blank uses your sign-in name.’'),
    'SH-131': (D, 'Time zone: ‘My browser’s — America/Chicago’'),
    'SH-132': (C, 'D48: it is the grid’s ‘Session recaps · after each session is summarised’ row (IS-166)'),
    'SH-133': (D, '‘Email me calendar invites’ with its switch; and No mail on this instance, where it is gone'),
    'SH-134': (D, 'Save; Saving…; Saved; ‘Not saved: the server did not answer. Your changes are still here.’'),
    'SH-135': (D, '‘In your time zone (America/Chicago). Used when a GM picks times for a vote.’'),
    'SH-136': (D, 'Loading: ‘Loading your times…’; Nothing set yet: ‘No weekly times set.’'),
    'SH-137': (D, 'Monday 18:00 to 23:00, with Remove'),
    'SH-138': (D, '‘Add a time’'),
    'SH-140': (D, 'the section loading as one (‘Loading your times…’); ‘No time away recorded.’'),
    'SH-141': (D, '‘Sat 11 – Sun 19 Oct · Lisbon’, with Delete'),
    'SH-143': (D, '‘Deleting your account removes you from every campaign…’ and the dialog’s ‘cannot be undone’'),
    'SH-144': (D, '‘Download your data first’ — The Amberwake Accord, You run it, Export'),
    'SH-145': (D, '‘Your sign-in account itself is not deleted: signing in again starts a new, empty…’'),
    'SH-146': (D, '‘Delete my account…’, and the dialog it opens'),
    'SH-147': (D, 'Type Dana to confirm, typed ‘Dan’, with Delete permanently disabled'),
    'SH-148': (D, 'An owner cannot leave yet: the campaign, Settings › Ownership, and the bin note'),
    'SH-149': (D, '‘Your account was not deleted · Something went wrong on our side. Nothing has changed.’'),
    'SH-150': (D, 'Cancel, in every delete-account still'),
    'SH-151': (D, 'Delete permanently, disabled until the name matches; enabled once it does'),
    'SH-152': (E, 'PUB-1, lane 1c: ‘After deleting your account’'),
    'SH-153': (D, '‘Linking Discord lets the bot know it is you.’'),
    'SH-154': (D, '‘Discord linked · The bot knows it is you now.’'),
    'SH-155': (D, 'Connected accounts, loading: ‘Loading…’'),
    'SH-156': (D, 'Discord [verified] with <code>184 552 903 117 440 512</code> and Unlink'),
    'SH-157': (D, 'Verified; Linked, not verified yet; Not linked, with /link and why an ID cannot be typed'),
    'SH-158': (D, '‘No other accounts linked.’; and Matrix <code>@dana:amberwake.chat</code> [verified], Unlink'),
    'SH-159': (D, 'a service picker, a user-ID field and Link — the platform is chosen, not hard-coded'),
    'SH-160': (D, '‘The bot will ask you to confirm it there.’; ‘That is not a Matrix ID.’'),
    'SH-161': (D, '‘Every confirmed session, in every campaign, in your calendar app.’'),
    'SH-162': (D, 'Calendar, loading: ‘Loading…’'),
    'SH-163': (D, 'Nothing set yet: ‘Make a calendar link’'),
    'SH-164': (D, 'the read-only .ics URL with Copy, and Copied'),
    'SH-165': (D, '‘Make a new calendar link? The old link stops working at once…’'),
    'SH-166': (D, '‘Turn off your calendar link? Calendars using it stop updating at once…’'),
    'SH-167': (D, '‘A new link could not be made. The old one still works.’'),
    'IS-229': (D, 'Pronouns ‘she/her’, with she/her, he/him and they/them as chips'),
    'IS-366': (D, 'one page in sections, listed in the Contents under You › Profile while you are on it'),
    'EX-039': (E, 'EXT-5, lane 8: the recap email itself; its opt-in is SH-132, now a grid row'),
  },
  'HOME-6': {
    'SH-133': (D, 'Calendar invites, a row of the grid, email only; Profile’s Calendar points at it'),
    'IS-163': (D, 'the grid: In Quest Board, Email and Discord DM, per kind'),
    'IS-164': (D, 'Sessions, Session recaps, Discussions, Wiki, GM tasks'),
    'IS-165': (D, 'Per campaign: Mute; and ‘Muted since Friday: only the bell’ with Unmute'),
    'IS-166': (D, '‘Session recaps · after each session is summarised’, carried over unchanged'),
    'IS-169': (D, 'Discussions’ email choice reads ‘Weekly digest’, one of email’s settings'),
    'IS-361': (D, 'Everything available; Discord not linked; No mail on this instance; and on a phone'),
    'SH-132': (C, 'D48: the old toggle is the grid’s Session recaps row'),
    'IS-453': (E, 'lane8.html ?only=dmgrid, lane 10: the DM column switched on, and the star and wish under Sessions (D151, D161)'),
    'IS-454': (E, 'lane8.html ?only=dmgrid, lane 10: Discord can’t reach you'),
  },
  'HOME-7': {
    'IS-362': (D, 'No slots yet'), 'IS-376': (D, 'The first slot: Continue to payment ↗; Adding a later slot only asks'),
    'IS-191': (D, 'Campaign slots: ‘2 slots · $8 a month · next payment Wed 1 Oct’, one in use, one free'),
    'IS-192': (D, 'AI credits: ‘212 credits · about 3.5 hours of recording’, with its meter'),
    'IS-194': (D, 'Later: removing a slot that is in use — which stays active, and what read-only means'),
    'IS-363': (D, '‘Used this month’, per campaign; ‘A campaign using its own AI keys uses no credits.’'),
    'IS-364': (D, 'Buying credits: blocks of 300, 600 and 1,200, then out to the provider'),
    'IS-365': (D, 'Running low; Out of credits; and where the GM sees it, in the recording panel'),
    'IS-372': (D, '‘You pay on Stripe’s page, then come back here. Quest Board never sees your card.’'),
    'IS-373': (D, 'Confirming your payment with Stripe…; ‘600 credits added’; ‘No payment was made’'),
    'IS-374': (D, '‘Payment details and invoices ↗’, beside the slots'),
    'IS-375': (D, '‘Your last payment did not go through’ — Stripe retries, read-only after Thu 2 Oct'),
    'IS-190': (D, 'The account menu, hosted; and The same menu, self-hosted, with no billing entry'),
    'IS-398': (E, 'ADMIN-12, lane 7 (D71): the prices form; here they are only read back'),
  },
}

# Not in A: a person would see or do these, and no still shows them.
MISSING = {}  # the second pass of 2026-09-21 found 7; all drawn since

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
