# Running your first campaign

This guide covers what a GM needs, in order: set up the campaign, invite your players, schedule a session, then the parts that matter once you’ve played 1 or 2 sessions.

If you’re a player rather than a GM, read
[Joining a campaign](/help/player) instead.

If your group plays in Foundry VTT, [Connecting Foundry](/help/foundry) covers
pairing your world with Wayside Table.

---

## 1. Make the campaign

From **Your campaigns** on Home, choose **New campaign**. Only a name
is required. The game system is optional: if Wayside Table recognizes what you type, it offers to link its built-in system, which lets it read stat blocks
later. You can link or unlink it at any time.

You’re the GM of anything you create, and its **owner**.

### Owner and GM are different jobs

The **GM** runs the game: sessions, recording, the wiki, invites, characters.
A campaign can have more than one.

The **owner** is the one person responsible for the campaign. There’s exactly 1, marked **Owner** in the member list, and only they can:

- make someone a GM, or take the GM role away (**Make GM** / **Remove GM** in
  the member list)
- archive the campaign, and restore it from the archive
- delete it, and bring it back from the trash
- hand ownership to someone else

The owner doesn’t have to be a GM. A player can own the campaign, such as the player who organizes the group, and still sees exactly what every other player sees. Owning it doesn’t show them your prep notes, GM notes or the GM’s view of transcripts. What the owner does get, along with the GMs, is managing who
joins: invite links, the approval setting, and approving join requests.

**Handing it over.** **Transfer ownership…** in the member list offers the
campaign to another member. Nothing changes until they accept: they see the
offer at the top of the campaign page with **Accept** and **Decline**, and you
see it waiting, with **Cancel offer**. An unanswered offer expires after 7 days. Only 1 offer can be open at a time. If the owner has disappeared, an
instance administrator can reassign ownership to another member.

The owner can’t leave the campaign, and no one can remove them, while they own it. Transfer ownership first. A GM can remove players, but not the owner and not another GM. Only the owner can take someone’s GM role away.

**A campaign with no GM.** Any GM can stop being a GM, including the last one, by leaving or when the owner removes their GM role. Then nothing that needs a GM works, such as scheduling, until the owner makes someone a GM. The owner sees
**This campaign has no GM** at the top of the page; they can make any member
GM, themselves included.

A brand-new campaign shows a short **Getting this campaign going** card with
4 things to do. Each one takes you to the control that does it. Dismiss it whenever you like. It doesn’t come back on that campaign.

## 2. Set the campaign’s timezone

**Edit** on the campaign page, then **Campaign timezone**.

Do this before you schedule anything. Without it, each person sees session times
in their own timezone, which is fine until someone travels. With it set,
everybody sees the same clock, labeled as the campaign’s.

## 3. Invite your players

**Invite players**, in the member list on the campaign page, then **New invite
link**.

Choose how long the link lasts. Links expire after 7 days unless you choose 1 day or 30 days. You can also set how many times the link can be used: 1, 5, 10 or unlimited. You can add labels to tell links apart. People who use the link can’t see the labels.

You get a link that looks like `https://your-wayside-table/join/xxxxxxxxx`. Send it to your players. Whoever opens it sees the campaign’s name, who invited them, and a button to join. They don’t need a Wayside Table account before they click it, and signing in makes one. If your server uses an identity provider, they may need an account there first. They can also paste the link into the **Join a campaign** dialog on Home.

Each link in the list shows when it will expire and how many uses are left. An
expired or used-up link stops working and says so in the list; Wayside Table tells anyone who tries to use it to ask you for a new one. **Revoke** stops a link immediately. If a link is posted somewhere you didn’t intend, revoke it and make a new one. There are no permanent links: a link pasted into a chat once shouldn’t stay a way into your campaign’s transcripts forever.

**New members need my approval**, beside the links, changes what a link does.
With it on, someone who uses a link doesn’t join straight away. They appear in
the member list under **Waiting for approval**, and see nothing of the campaign
until you press **Approve**. **Decline** turns them away. Use it when a link is
going somewhere bigger than your table, like a community server.

**+ Add** next to the member list is a different thing: it searches people who
*already* have an account on this Wayside Table and adds them directly, no invite
needed.

Some Quest Boards need an instance-wide invite code to *register*. A working campaign link is enough for a new player to register, so you don’t need to share that code too, but the link must still work when they finish signing in.

## 4. Connect Discord

Optional. Skip it if your group doesn’t use Discord: everything below still
works in the web app. With it connected, Wayside Table can post polls, reminders,
recaps and highlights to your channel, and can record and transcribe your voice
sessions.

Connecting Discord takes 2 steps:

1. **The bot has to be in your server.** Whoever runs this Wayside Table invites
   it. When it arrives it posts a short welcome naming your server’s ID.
2. **The campaign has to know which server and channel.** **Edit** on the
   campaign page, then fill in **Discord Server ID / Guild ID** and **Bot
   notification channel ID**. Both are numeric IDs. To copy one, turn on Settings → Advanced → Developer Mode in Discord, then right-click the server or channel and choose Copy ID.

Use **Test channel** next to the field before you save. A wrong channel ID is
otherwise invisible: notifications go nowhere and nothing says so. If delivery
fails later, a red banner at the top of the campaign page says so and links back
to the field.

Then ask everyone to run `/link` in Discord once. That connects their Discord
account to their Wayside Table account, which is what makes their reactions,
RSVPs and `/note` count as theirs. `/help` in Discord lists every command.

**A webhook URL** is an alternative to the bot for notifications only. It can post messages, but it can’t read votes, run commands or record. Use the bot if you
have it.

## 5. Schedule the first session

**+ New Session** on the campaign page. There are 3 ways to do it:

- **Vote:** propose 2 or more times and let the table choose. Everyone gets a voting grid in Wayside Table, and if Discord is connected, a poll they can react to. You confirm one of the times when you’ve seen enough. **Confirm** picks the time that’s ahead. **Confirm another time** lists every proposed time with its points, so you can pick a different one, such as when 2 times tie.
- **Direct:** you already know when it is. 1 time, no vote.
- **Tentative:** a time that isn’t settled yet. People can RSVP to it, and you can confirm it later.

If you play on a regular schedule, **Recurring** makes a series (weekly, every 2 weeks, or the same weekday each month), so you don’t create each one.

Once a session is confirmed or tentative, everyone sees **Are you in?** on its
page with Yes / Maybe / No, and the whole roster of who has answered. That’s separate from attendance, which you record afterward.

**Reminders** are per campaign, under **Edit**. Set up to 4 reminder times, such as 1 day before and 1 hour before. If you set a **minimum players** number,
Wayside Table warns you when a confirmed session looks like it will fall short.

## 6. Prep

**Prep** in the nav bar, once you’re inside a campaign. This is the GM
workspace, and it is entirely private to GMs.

It makes names, NPCs and voices, and has random tables to roll on and room for your own. Those work without AI. With AI on, it also writes read-aloud descriptions, rumors, loot, session prep sheets and story-arc suggestions from *your* campaign. It also has an arc board, a beat planner, and **Quests** for the plot threads you’ve left open. Nothing these tools make becomes part of your campaign on its own. You review everything and decide what to keep.

These tools need an LLM set up for the server or the campaign. Without one, the page shows an error.

The **Session Reference Shelf** (**Shelf**, from a session) is the live-play
side of Prep: a board of generated content and pinned wiki pages that stays
where you put it, with a spotlight for whatever is happening now and a search
for finding a card fast. Cards have a GM side and a player-safe side, and
**Reveal to table** shows only the player-safe side, in Wayside Table and, if the campaign is connected, in Discord.

### Maps, and the best size for one

Maps live in the wiki: **Wiki**, then **The map**. **Add a map** takes a name
and a picture. Wayside Table has no drawing tool, so make the map in whatever you like
and upload it as a JPEG, PNG or WebP. A place on one map can open a map of its
own, so a world map can lead to a region, and a region to a town.

**What works best:**

- **Landscape, about 3:2 or 16:9.** The map’s frame takes the map’s shape, but it’s never taller than about 560 pixels on a computer, or 60% of the screen
  on a phone. A square or tall map on a wide screen sits in the middle of the
  frame with empty space on both sides.
- **3,000 to 4,000 pixels on the long side:** for example 3840 × 2160, or 4096 × 2730. That’s enough to zoom in on a town’s name and still opens
  quickly on a phone.
- **Up to about 6000 × 4000** when you need to zoom in on fine detail.
  Go past that only if you have to.
- **A JPEG, with a solid background.** Wayside Table stores maps as JPEGs, so
  transparent areas in a PNG become solid color, often black.
- **Sides that are multiples of 256** (3840, 4096, 2560…) fit Wayside Table’s
  tiles exactly. This is a small thing: otherwise Wayside Table pads the last row and column with the color of the map’s edge.

**Why bigger isn’t better.** After you upload, Wayside Table cuts the map into small square tiles, so that panning around a zoomed-in map stays smooth. While it does, the map shows **Cutting … into tiles**. Zoomed in, Wayside Table loads only the tiles you can see. But a map opens showing all of it, so Wayside Table loads every tile at once: a 4096 × 4096 map is 256 tiles, and an 8192 × 6144 map is 768.
A very large map is slow to open, most of all on a phone and the first time
anyone opens it.

**The limits.** A map’s picture can be up to 75 MB as a file, with no side
longer than 16,384 pixels, and up to about 50 megapixels as a JPEG or PNG
(8192 × 6144, or the same number of pixels in another shape). A WebP takes
much more memory to read, so one can only be about a quarter of that, around
12 megapixels; save a large map as a JPEG or PNG instead. The server’s
administrator can change the file size limit. Wayside Table doesn’t use a picture over a limit, and the map says which limit it went over.

## 7. Record a session

Recording is per-session and always deliberate.

Start it from **Recording** on the session page, or run `/record start` in
Discord and pick the session from the list it offers. Either way the bot joins
your voice channel and announces itself in the channel. Stop it the same way,
or with `/record stop`.

With Discord, Wayside Table records each speaker on a separate track, so the transcript can say
who said what. When you stop, it transcribes each track, merges them in time order, and summarizes the result.

### Recording a table in one room

On the **Recording** panel, choose where to record from:

- **Discord voice:** the bot joins your voice channel and keeps each speaker apart. The campaign needs a Discord server (section 4).
- **This device’s microphone:** one microphone for the whole room.
- **A recording you already have:** upload an audio file recorded somewhere else (.mp3, .m4a, .wav, .opus, .ogg, .webm or .flac).

With a microphone or a file, Wayside Table separates the voices, then asks you to name them. Under **Name the voices**, each voice has 2 short clips. Choose **Play**, then pick from **Who is this?**: a member of the campaign, **A guest**, **More than one person** or **Not a voice**. Wayside Table suggests no names. Naming 2 voices the same person joins their lines. For **More than one person**, name the lines in the transcript.

Choose **Write the summary** when the voices are named, or **Save for later** to come back. Wayside Table writes the summary only after you’ve named the voices. Only GMs name voices. Until you approve the session, **Name the voices again** reopens the step, and the earlier summary stays in Versions.

The session page then shows a **Post-session processing** checklist covering the 6 things that follow: the transcript and summary, suggested wiki updates, the
campaign storyline, the recap, the next session’s title ideas, and the
recap email. Each says what happened to it, including “failed”, which reads differently from “hasn’t run yet” and from “deliberately skipped”.

**Wayside Table posts nothing from a recording to Discord until you approve it.** Your players can already read the summary on the session page. They never see the transcript. The transcript stays “Ready for review” until you read it and press Approve. How long Wayside Table keeps the audio is in the campaign’s recording settings, and the time can run out before you approve. Until then, you can retry a bad transcription.

To change how summaries are written, open **Settings → Recording, retention & AI**. Under **How summaries are written**, choose a length and type instructions, such as “Present tense. Mention funny moments.” They apply to new summaries. To use them on a summary you already have, open the session’s **Review** page and choose **Rewrite from the events**. You can restore the earlier version.

When players join the campaign, they agree that its GMs can record its sessions. The invitation says so. If you add someone without an invitation, Wayside Table sends them a notification that says so. The announcement in the channel when recording starts is a reminder, not a request for permission. There’s no per-session opt-in, so make sure your table knows that before you press start.

## 8. Play at the table

**Table mode** is the GM’s view during play. Its bar holds the controls below.

### Show on a screen

Open `/screen` on a TV or tablet. It needs no sign-in and shows a code. In Table mode, choose **Show on a screen**, type the code under **Code on the screen**, and choose **Pair**. When you show a card, **The shared screen** is one of the places under **Show it on**. **Unpair** in the same dialog removes a screen. Wayside Table unpairs every screen 12 hours after the session is played or canceled.

### Lines and veils

Once a screen is paired, **Show lines and veils** puts the table’s lines and veils on it. The button then reads **Take them down**.

### Turns

**Turns** on the table bar opens the order of play.

- **Start a fight** adds the party. Then use **Add from the shelf** for creatures on the shelf, or **Add a name** for anyone else. A creature from the shelf joins **Hidden**.
- Each creature shows **Hidden** or **Shown**. Choose it to switch. A hidden creature stays off the shared screen and out of the players’ view.
- **Next turn** moves to the next row and counts the rounds.
- **End the fight** clears the order and the round. Players and the screen stop seeing turns.

If Foundry is connected, Foundry’s combat runs the order. See [Connecting Foundry](/help/foundry).

### Print handouts

- A handout you showed: open it under **Shown at the table** on the session page, then choose **Print**.
- A card on the shelf: open its menu and choose **Print**.
- After play: **Print tonight’s handouts**, under **Shown at the table**, prints everything you showed. It appears when you showed 2 or more.

## 9. What a session produces

- **Wiki:** the campaign’s own encyclopedia of NPCs, places, factions, items and player characters. Pages link to each other, carry structured fields and a timeline, and keep their version history.
- **Suggested wiki updates:** after Wayside Table summarizes a session, it suggests new pages and relationships from what was said. They wait in a review queue, and Wayside Table writes nothing to the wiki until you approve it. The campaign page and **Needs you** on Home link to the queue.
- **Highlights:** the lines worth remembering, taken from the transcript for you to approve. You can post approved ones to Discord.
- **Storyline:** session history and recaps put together so you can read them end to end.
- **Analytics:** attendance, vote participation and how often you play. There’s a share link if you want to show it to the table.

## 10. Housekeeping

- **Export** downloads the whole campaign as a zip. **Import**, on Home, brings one back. You become its owner and its GM, and members who aren’t on this Wayside Table come in as placeholders you can assign to real accounts.
- **Archive** (owner only) hides a finished campaign from the active list and
  stops it accepting new members. Everything stays readable, and the owner can
  restore it.
- **Delete** (owner only) moves the campaign to the trash on the owner’s Home. The owner can restore it until Wayside Table deletes it for good. It asks you to type the campaign’s name first, because it deletes every session, transcript and wiki page with it.
- **Deleting your account:** Wayside Table won’t delete it while you own a campaign. Transfer ownership of each one first. Being the only GM doesn’t block it.
- **Retention** settings control how long Wayside Table keeps each campaign’s audio and transcripts.

## When something isn’t working

- **Nothing is arriving in Discord.** Check the campaign page for the red
  delivery banner, and use **Test channel** in the edit form. Usually it’s the channel ID.
- **A command doesn’t appear in Discord.** The bot registers slash commands globally, and Discord can take up to 1 hour to add them to a server.
- **Someone’s votes or notes aren’t counting.** They haven’t run `/link`, or they linked a different Wayside Table account.
- **A transcript came out badly.** On the session’s **Review** page, choose **Transcribe the recording again**. It replaces the transcript, with any edits you made.
- **You corrected the transcript, and the summary still has the old mistakes.** On the same page, choose **Summarize the transcript again**. It keeps your edits.

Both work until you approve the session, and only while Wayside Table still has the audio. The campaign’s recording settings say how long that is.
