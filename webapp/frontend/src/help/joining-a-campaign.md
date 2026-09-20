# Joining a campaign

Quest Board is where your group agrees when you are playing, and where what
happened last time is written down. This is the players' side of it.

If you are the one running the game, read
[Running your first campaign](/help/gm) instead.

---

## Getting in

Your GM will send you a link that looks like
`https://your-quest-board/join/xxxxxxxxx`.

Open it. It tells you which campaign you are being invited to and who invited
you, and gives you a button to join. If you are not signed in yet it asks you to
sign in first and then brings you straight back to the invite, so you only have
to click the link once.

Signing in uses your group's identity provider — the same account you use for
whatever else your host runs. There is no separate Quest Board password.

If your GM approves new members, joining sends them a request instead. The page
says **Request sent**, and the campaign appears on your dashboard once they let
you in. Until then you cannot see anything in it.

Invite links do not last for ever. Your GM chooses how long each one works and
how many people can use it, and can withdraw one at any time. If yours says
**This invite link doesn't work**, it has expired, been used up or been
withdrawn — ask your GM for a new one.

If a link will not open on your device, choose **Join** on your dashboard and
paste the whole link, or just the code at the end of it.

## Connect your Discord account

Do this once, if your group uses Discord. In your server, run:

```text
/link
```

The bot sends you a link. Follow it, sign in if it asks, and that is that.

Until you do, Quest Board has no way of knowing that the person reacting to a
poll in Discord is you. Reactions will not count as votes, RSVP reactions will
not register, and `/note` will not have anywhere to put your note.

If it goes wrong, the page you land on says why. "Expired" means run `/link`
again. "Already linked" means that Discord account is attached to a *different*
Quest Board account — sign in as that one, run `/unlink`, then link again.

`/unlink` disconnects it whenever you want.

## Say when you can play

There are two different questions, and they get asked at different times.

**"Which of these times works?"** — when your GM proposes a session with several
possible times, you get a voting grid on the session page. Click your way
through each row: yes, maybe, no, or clear it again. Everyone can see the grid,
which is the point — the slot with the most support is marked, and your GM
confirms one of them.

If Discord is connected you can react to the poll there instead, with the emoji
next to each time. Same vote, either way, as long as you have run `/link`.

**"Are you coming to this one?"** — once a session has a time, its page shows
**Are you in?** with Yes, Maybe and No, and the roster of who has answered.
Maybe is a real answer; use it. Change it whenever your plans change.

Neither of these is attendance. Attendance is what your GM records afterwards
about who actually turned up.

## The dashboard

**Needs you**, at the top of your dashboard, is the short answer to "is there
anything waiting on me?" — a vote you have not cast, a session that still needs
your RSVP, a session running right now. Every line takes you straight there.
When there is nothing pending it is simply not there.

Below that are your campaigns, each showing a countdown to its next session.

## Keeping the calendar honest

On your **Profile** you can set:

- **Standing weekly availability** — the evenings you are generally free or
  generally not. It shows up as a hint on the voting grid, so your GM can see
  that a Tuesday slot clashes with half the table before proposing it.
- **Absences** — a date range you will be away. Same idea, for holidays.
- **A calendar feed** — a subscription URL you can paste into Google Calendar,
  Apple Calendar or Outlook so your sessions appear there automatically. You can
  regenerate or revoke it at any time. There is also an option to be emailed a
  calendar invite when a session is confirmed or moved.
- **Your display name** — if you want to be called something other than what
  your sign-in provider says.

## During a session

Each session has its own page with:

- **Your private notes.** Only you can see them. `/note <text>` in Discord
  writes one against the next session, so you can get something down without
  leaving the table.
- **Notes your GM has shared** with the party.
- **The table view**, if your GM is using the Session Reference Shelf. It shows
  the cards they have revealed to the party — a handout, an NPC portrait, a
  description — and nothing they have not. It refreshes on its own, so it is
  worth keeping open on a phone or tablet.
- **Add to calendar**, for that one session, once it is confirmed.

## Being recorded

If your group records its sessions, the bot joins the voice channel and says so
in the channel when recording starts. It records each speaker separately so the
transcript can attribute lines correctly.

Your group has already agreed to this as a condition of playing — the
announcement is a reminder, not a request. If you are not comfortable with it,
that is a conversation to have with your GM, not a setting in here.

Recordings are transcribed and summarised, and your GM reviews the result before
any of it is published. How long the audio and transcripts are kept is a
per-campaign setting your GM controls.

## Finding out what happened

- **Sessions** — the campaign page. Completed sessions carry their recap and
  summary.
- **Wiki** — the campaign's encyclopedia: NPCs, places, factions, items, and the
  player characters. Entries link to each other and keep their history, so you
  can look up who that merchant was three sessions ago. There is a search box.
- **Highlights** — the lines the table will not let anyone forget, collected per
  campaign and filterable by who said them.
- **`/recap <session_id>`** in Discord, for a summary without opening a browser.
  `/history` lists recent sessions with their IDs, `/next` says when the next one
  is, `/quests` lists the plot threads you are supposed to know about, and
  `/ask <question>` will look through the campaign's history for you.
  `/help` lists everything the bot can do.

## Your character

On the campaign page, your own row in the member list lets you add a character:
a name, pronouns, a link to your sheet wherever it lives, and notes. If you run
more than one, you can add several and mark which is active.

You can also link your character to a wiki entry, which gives them a page in the
campaign's encyclopedia that you can edit yourself.

## Leaving

**Leave** on the campaign page removes you from a campaign. You will need a
working invite link to come back. The campaign's **owner** is the one person who
cannot leave: they transfer ownership to another member first.

Deleting your Quest Board account entirely is under **Profile**. It will refuse
while you own a campaign — transfer ownership of it first. Being a campaign's
only GM does not block it.
