# Running your first campaign

This is the GM's tour, in the order you will need things: set the campaign up,
get everyone in, get a session on the calendar, then the parts that matter once
you have played a session or two.

If you are a player rather than a GM, read
[Joining a campaign](/help/player) instead.

If your group plays in Foundry VTT, [Connecting Foundry](/help/foundry) covers
pairing your world with Quest Board.

---

## 1. Make the campaign

From **Your Campaigns** on Home, choose **New Campaign**. Only a name
is required. The game system is optional: if Quest Board recognises what you
type, it offers to link its built-in system, which lets it read stat blocks
later. You can link or unlink it at any time.

You are the GM of anything you create, and its **owner**.

### Owner and GM are different jobs

The **GM** runs the game: sessions, recording, the wiki, invites, characters.
A campaign can have more than one.

The **owner** is the one person responsible for the campaign. There is exactly
one, marked **Owner** in the member list, and only they can:

- make someone a GM, or take the GM role away (**Make GM** / **Remove GM** in
  the member list)
- archive the campaign, and restore it from the archive
- delete it, and bring it back from the Deleted list
- hand ownership to someone else

The owner does not have to be a GM. A player can own the campaign — say, the
one who organises the group — and still sees exactly what every other player
sees: owning it does not show them your prep notes, GM notes or the GM's view
of transcripts. What the owner does get, along with the GMs, is managing who
joins: invite links, the approval setting, and approving join requests.

**Handing it over.** **Transfer ownership…** in the member list offers the
campaign to another member. Nothing changes until they accept: they see the
offer at the top of the campaign page with **Accept** and **Decline**, and you
see it waiting, with **Cancel offer**. An unanswered offer expires after seven
days. Only one offer can be open at a time. If the owner has disappeared, an
instance administrator can reassign ownership to another member.

The owner cannot leave the campaign or be removed from it while they own it —
transfer first. A GM can remove players, but not the owner and not another GM
(taking someone's GM role away is the owner's call).

**A campaign with no GM.** A GM can step down, including the last one — by
leaving, or by the owner removing their GM role. Then nothing that needs a GM
works (scheduling, for one) until the owner appoints someone. The owner sees
**This campaign has no GM** at the top of the page; they can make any member
GM, themselves included.

A brand-new campaign shows a short **Getting this campaign going** card with
four things to do. Each one takes you to the control that does it. Dismiss it
whenever you like — it never comes back on that campaign.

## 2. Set the campaign's timezone

**Edit** on the campaign page, then **Campaign timezone**.

Do this before you schedule anything. Without it, each person sees session times
in their own timezone, which is fine until someone travels. With it set,
everybody sees the same clock, labelled as the campaign's.

## 3. Invite your players

**Invite players**, in the member list on the campaign page, then **New invite
link**.

Choose how long the link lasts. By default, links expire after 7 days, but can
also be set to 1 day or 30 days. You can also set how many times the link can be
used: once, 5, 10, or unlimited. You can add labels to tell links apart; the
labels are not visible to anyone using the link.

You get a link that looks like `https://your-quest-board/join/xxxxxxxxx`. You
can send this to your players; whomever opens it can see the campaign's name,
who invited them, and a button to join. They do not need a Quest Board account
before they click it, but they may need an account with your OAuth provider in
order to sign in. Links can also be pasted into the **Join a campaign** dialogue
on Home.

Each link in the list shows when it will expire and how many uses are left. An
expired or used-up link stops working and says so in the list; anyone trying to
use it is told to ask you for a new one. **Revoke** stops a link immediately. If
a link is posted somewhere you did not intend, revoke it and make a new one.
There are no permanent links: a link pasted into a chat once should not stay a
way into your campaign's transcripts forever.

**New members need my approval**, beside the links, changes what a link does.
With it on, someone who uses a link does not join straight away. They appear in
the member list under **Waiting for approval**, and see nothing of the campaign
until you press **Approve**. **Decline** turns them away. Use it when a link is
going somewhere bigger than your table, like a community server.

**+ Add** next to the member list is a different thing: it searches people who
*already* have an account on this Quest Board and adds them directly, no invite
needed.

Some installations gate *registration* behind an instance-wide invite code. A working campaign link is enough to get a new player through that gate, so you
do not need to pass the instance code too, but the link must still work when
they finish signing in.

## 4. Connect Discord

Optional. Skip it if your group does not use Discord: everything below still
works in the web app. With it connected, Quest Board can post polls, reminders,
recaps and highlights to your channel, and can record and transcribe your voice
sessions.

Two halves have to meet:

1. **The bot has to be in your server.** Whoever runs this Quest Board invites
   it. When it arrives it posts a short welcome naming your server's ID.
2. **The campaign has to know which server and channel.** **Edit** on the
   campaign page, then fill in **Discord Server ID / Guild ID** and **Bot
   notification channel ID**. Both are numeric IDs — in Discord, turn on
   Settings → Advanced → Developer Mode, then right-click the server or channel
   and choose Copy ID.

Use **Test channel** next to the field before you save. A wrong channel ID is
otherwise invisible: notifications go nowhere and nothing says so. If delivery
fails later, a red banner at the top of the campaign page says so and links back
to the field.

Then ask everyone to run `/link` in Discord once. That connects their Discord
account to their Quest Board account, which is what makes their reactions,
RSVPs and `/note` count as theirs. `/help` in Discord lists every command.

**A webhook URL** is an alternative to the bot for notifications only. It can
post messages; it cannot read votes, run commands or record. Use the bot if you
have it.

## 5. Schedule the first session

**+ New Session** on the campaign page. Three ways to do it:

- **Vote** — propose two or more times and let the table pick. Everyone gets a
  voting grid in Quest Board, and if Discord is connected, a poll they can react
  to. You confirm one of the times when you have seen enough.
- **Direct** — you already know when it is. One time, no vote.
- **Tentative** — a time that is not settled yet. People can RSVP to it, and you
  can firm it up later.

If you play on a regular cadence, **Recurring** generates a series — weekly,
fortnightly, or the same weekday each month — rather than making you create
each one.

Once a session is confirmed or tentative, everyone sees **Are you in?** on its
page with Yes / Maybe / No, and the whole roster of who has answered. That is
separate from attendance, which you record afterwards.

**Reminders** are per campaign, under **Edit**. Up to four offsets — a day
before, an hour before, whatever suits. If you set a **minimum players** number,
Quest Board warns you when a confirmed session looks like it will fall short.

## 6. Prep

**Prep** in the nav bar, once you are inside a campaign. This is the GM
workspace, and it is entirely private to GMs.

It holds a set of AI tools grounded in *your* campaign — read-aloud
descriptions, rumour mills, random tables, loot parcels, instant NPCs, NPC voice
cues, session prep sheets, story-arc suggestions — plus an arc board, a beat
planner, and **Quests** for the plot threads you have left open. Nothing any of
it produces reaches your canon on its own; you review everything, and you decide
what gets kept.

These tools need an LLM configured for the server or campaign. If an LLM is not
configured, the page will show an error.

The **Session Reference Shelf** (**Shelf**, from a session) is the live-play
side of Prep: a board of generated content and pinned wiki entries that stays
where you put it, with a spotlight for whatever is happening now and a search
for finding a card fast. Cards have a GM side and a player-safe side, and
**Reveal to table** shows only the player-safe side — in Quest Board, and as a
Discord embed if the campaign is connected.

### Maps, and the best size for one

Maps live in the wiki: **Wiki**, then **The map**. **Add a map** takes a name
and a picture. There is no drawing tool, so make the map in whatever you like
and upload it as a JPEG, PNG or WebP. A place on one map can open a map of its
own, so a world map can lead to a region, and a region to a town.

**What works best:**

- **Landscape, about 3:2 or 16:9.** The map's frame takes the map's shape, but
  it is never taller than about 560 pixels on a computer, or 60% of the screen
  on a phone. A square or tall map on a wide screen sits in the middle of the
  frame with empty space on both sides.
- **3,000 to 4,000 pixels on the long side** — for example 3840 × 2160, or
  4096 × 2730. That is enough to zoom in on a town's name and still opens
  quickly on a phone.
- **Up to about 6000 × 4000** when you really need to zoom in on fine detail.
  Go past that only if you have to.
- **A JPEG, with a solid background.** Quest Board stores maps as JPEGs, so
  transparent areas in a PNG become solid colour, often black.
- **Sides that are multiples of 256** (3840, 4096, 2560…) fit Quest Board's
  tiles exactly. This is a small thing: otherwise the last row and column are
  padded with the colour of the map's edge.

**Why bigger is not better.** After you upload, Quest Board cuts the map into
small square tiles, so that panning around a zoomed-in map stays smooth. While
it does, the map shows **Cutting … into tiles**. Zoomed in, only the tiles you
can see are loaded. But a map opens showing the whole of it, so every tile is
loaded at once: a 4096 × 4096 map is 256 tiles, and an 8192 × 6144 map is 768.
A very large map is slow to open, most of all on a phone and the first time
anyone opens it.

**The limits.** A map's picture can be up to 75 MB as a file, with no side
longer than 16,384 pixels, and up to about 50 megapixels as a JPEG or PNG
(8192 × 6144, or the same number of pixels in another shape). A WebP takes
much more memory to read, so one can only be about a quarter of that, around
12 megapixels; save a large map as a JPEG or PNG instead. The server's
administrator can change the file size limit. A picture over a limit is not
used, and the map says which limit it went over.

## 7. Record a session

Recording is per-session and always deliberate.

Start it from **Recording** on the session page, or run `/record start` in
Discord and pick the session from the list it offers. Either way the bot joins
your voice channel and announces itself in the channel. Stop it the same way,
or with `/record stop`.

Quest Board records each speaker on a separate track, so the transcript can say
who said what. When you stop, it transcribes each track, merges them in time
order, and summarises the result.

The session page then shows a **Post-session processing** checklist covering the
six things that follow: the transcript and summary, suggested wiki updates, the
campaign storyline, the recap, the next session's title ideas, and the
recap email. Each says what happened to it — including "failed", which reads
differently from "hasn't run yet" and from "deliberately skipped".

**Nothing is published from a recording until you approve it.** The transcript
sits in "Ready for review" until you read it and press Approve, and the audio is
kept until then, so a bad transcription can be retried rather than lost.

Everyone in your group has already agreed to be recorded as a condition of
playing — the announcement in the channel when recording starts is the reminder,
not a request for permission. There is no per-session opt-in, so make sure your
table knows that before you press start.

## 8. What comes out the other side

- **Wiki** — the campaign's own encyclopedia: NPCs, places, factions, items,
  player characters. Entries link to each other, carry structured fields and a
  timeline, and keep their version history.
- **Suggested wiki updates** — after a session is summarised, Quest Board
  proposes new entries and relationships from what was said. They wait in a
  review queue; nothing is written to the wiki until you approve it. The queue
  is linked from the campaign page and from **Needs you** on Home.
- **Highlights** — the lines worth remembering, pulled out of the transcript for
  you to approve. Approved ones can be echoed to Discord.
- **Storyline** — session history and recaps assembled into something
  readable end to end.
- **Analytics** — attendance, vote participation and how often you actually play.
  There is a share link if you want to show it to the table.

## 9. Housekeeping

- **Export** downloads the whole campaign as a zip. **Import**, on the
  Home, brings one back — you become its owner and its GM, and members who
  are not on this instance come in as stubs you can assign to real accounts.
- **Archive** (owner only) hides a finished campaign from the active list and
  stops it accepting new members. Everything stays readable, and the owner can
  restore it.
- **Delete** (owner only) is soft: the campaign goes to a Deleted list on the
  owner's Home and is restorable until it is purged. It asks you to type
  the campaign's name first, because it takes every session, transcript and
  wiki entry with it.
- **Deleting your account** is refused while you own a campaign. Transfer
  ownership of each one first; being the only GM does not block it.
- **Retention** settings per campaign control how long audio and transcripts are
  kept.

## When something is not working

- **Nothing is arriving in Discord.** Check the campaign page for the red
  delivery banner, and use **Test channel** in the edit form. Usually
  it is the channel ID.
- **A command does not exist in Discord.** Slash commands are registered
  globally and Discord can take up to an hour to roll them out to a server.
- **Someone's votes or notes are not counting.** They have not run `/link`, or
  they linked a different Quest Board account.
- **A transcript came out badly.** Retry it from **Transcript & Summary** on
  the session page. The audio is kept until you approve.
