# Joining a campaign

Wayside Table is where your group agrees when you’re playing, and where it keeps a record of what happened last time. This is the players’ side of it.

If you’re the one running the game, read
[Running your first campaign](/help/gm) instead.

---

## Getting in

Your GM will send you a link that looks like
`https://your-wayside-table/join/xxxxxxxxx`.

Open it. It shows which campaign you’re invited to and who invited you, with a button to join. If you aren’t signed in, it asks you to sign in first, then brings you back to the invite.

You sign in with a code Wayside Table emails you, or with your group’s identity provider: the page offers what your server uses. There’s no Wayside Table password.

If your GM approves new members, joining sends them a request instead. The page
says **Request sent**, and the campaign appears on Home once they let
you in. Until then you can’t see anything in it.

Invite links expire. The GM sets how long each works and how many people can use
it, and can withdraw one at any time. If yours says **This invite link doesn’t work**, it has expired, it has reached its maximum number of uses, or your GM withdrew it. Ask your GM for a new one.

If a link won’t open on your device, choose **Join** on Home and paste the whole link, or only the code at the end of it.

## Connect your Discord account

Do this once, if your group uses Discord. In your server, run:

```text
/link
```

The bot sends you a link. Follow it, and sign in if needed.

Until you do, Wayside Table can’t count your votes in Discord polls. Your reactions won’t count as votes or RSVPs, and `/note` has nowhere to put your note.

If it goes wrong, the page you land on says why. “Expired” means run `/link` again. “Already linked” means that Discord account is linked to a *different* Wayside Table account. Sign in as that one, run `/unlink`, then link again.

`/unlink` disconnects it whenever you want.

## Say when you can play

Wayside Table will ask you twice about your availability. The first helps set a
time for the session, and the second confirms you plan to attend.

**“Which of these times works?”** When your GM proposes a session with several possible times, the session page shows a voting grid. Answer each row: yes, maybe, no, or clear it again. Everyone can see the grid on purpose. Wayside Table marks the time with the most support, and your GM confirms one of them.

If Discord is connected you can react to the poll there instead, with the emoji
next to each time. It’s the same vote either way, as long as you’ve run `/link`.

**“Are you coming to this one?”** Once a session has a time, its page shows
**Are you in?** with Yes, Maybe and No, and the roster of who has answered.
Maybe is a real answer; use it. Change it whenever your plans change.

Neither of these is attendance. Your GM records attendance after the session.

## Home

**Needs you**, at the top of Home, answers “Is anything waiting on me?” It lists a vote you haven’t cast, a session that needs your RSVP, or a session running now. Every line takes you straight there. When nothing is waiting, Home doesn’t show it.

Below that are your campaigns, each showing a countdown to its next session.

## Your availability and calendar

On your **Profile** you can set:

- **Standing weekly availability:** the evenings you’re usually free or usually not. It shows up as a hint on the voting grid, so your GM can see
  that a Tuesday slot clashes with half the table before proposing it.
- **Absences:** the dates you’ll be away, such as vacations.
- **A calendar feed:** a subscription URL you can paste into Google Calendar,
  Apple Calendar or Outlook so your sessions appear there automatically. You can
  regenerate or revoke it at any time. There’s also an option to get a calendar invite by email when your GM confirms or moves a session.
- **Your display name**, if you want something other than the name you
  signed up with.

## During a session

Each session has its own page with:

- **Your own notes.** Only you and your GMs can read them. `/note <text>` in Discord
  writes one against the next session, so you can write something without leaving the table.
- **Notes your GM has shared** with the party.
- **The table view**, if your GM is using the Session Reference Shelf. It shows the cards they’ve revealed to the party, such as a handout, an NPC portrait or a description, and nothing they haven’t. It refreshes on its own, so it’s worth keeping open on a phone or tablet.
- **Add to calendar**, for that one session, once it’s confirmed.

## Being recorded

If your group records its sessions, the bot joins the voice channel and says so
in the channel when recording starts. It records each speaker separately so the
transcript can attribute lines correctly.

If your GM records the room with one microphone, or uploads a recording, your GM names each voice before Wayside Table writes the summary.

When you joined the campaign, you agreed that its GMs can record its sessions. The announcement is a reminder, not a request. If you aren’t comfortable with it, talk to your GM. Wayside Table has no setting for it.

Wayside Table transcribes and summarizes each recording, and your GM checks the result. Your group can read the summary before that. Wayside Table posts it to Discord only after your GM approves it. Only GMs can read the transcript. Your GM sets how long Wayside Table keeps each campaign’s audio and transcripts.

## Finding out what happened

- **Sessions:** the campaign page. Played sessions carry their recap and
  summary.
- **Wiki:** the campaign’s encyclopedia of NPCs, places, factions, items and the player characters. Pages link to each other and keep their history, and you can search all of it.
- **Highlights:** the table’s most memorable lines, collected per campaign and filterable by who said them.
- **`/recap <session_id>`** in Discord, for a summary without opening a browser.
  `/history` lists recent sessions with their IDs, `/next` says when the next one
  is, `/quests` lists the plot threads you’re supposed to know about, and
  `/ask <question>` will look through the campaign’s history for you.
  `/help` lists everything the bot can do.

## Your character

On the campaign page, your own row in the member list lets you add a character:
a name, pronouns, a link to your sheet wherever it lives, and notes. If you run
more than one, you can add several and mark which is active.

You can also link your character to a wiki page in the campaign’s encyclopedia, which you can edit yourself.

## Leaving

**Leave** on the campaign page removes you from a campaign. You’ll need a working invite link to come back. The campaign’s **owner** is the one person who can’t leave: they transfer ownership to another member first.

Deleting your Wayside Table account entirely is under **Profile**. Wayside Table won’t delete it while you own a campaign. Transfer ownership first. Being a campaign’s only GM doesn’t block it.
