# Wording pass, part 1: the busiest pages (#1122)

Owner decision Q166 (c): tighten the text on Home, This week, a session's
pages and the table before v4.5.0. The rest of the app is a later release.

Rules used: cut filler and restated context, keep the consequence in a
confirmation (D12), keep names of things as other pages and Help use them, no
explanatory callouts on frequent pages (D20). Only real changes are listed.

## Home (`/dashboard`) — `src/pages/Home.jsx`

| Where | Before | After |
|---|---|---|
| Needs you failed to load, banner body | Your campaigns are below as usual. | Your campaigns are below. |
| One star, one wish, thank-you body | {GM} sees every star and wish with {session}’s recap — without names, unless you put yours in. | {GM} sees them with {session}’s recap, unnamed unless you signed. |
| One star, one wish, hint | A line each, for {GM}. Not required, and gone from here tomorrow either way. | A line each, for {GM}. Optional; gone tomorrow either way. |
| One star, one wish, "Sign it" toggle hint | Off, {GM} sees the lines without knowing whose they are. | Off, {GM} cannot see whose they are. |
| Join, joined banner body | It is in your campaigns now. | It is in your campaigns. |
| Join, asked-to-join banner body | Its GM approves new players. It appears here once they say yes. | It appears here once its GM approves. |
| Join field placeholder | Paste the link, or type the code | Paste the link or code |
| Join button reason | Paste the link or type the code first. | Paste the link or code first. |
| No campaigns at all | You are not in a campaign yet. Start one, or join one with the link or code your GM sent you. | You are not in a campaign yet. Start one, or join with a link or code. |
| Only put-away campaigns | No campaigns on the go. The ones you have put away are below. | No active campaigns. Put-away ones are below. |

## This week (`/campaigns/:id`)

| Where | Before | After |
|---|---|---|
| `ThisWeek.jsx`, The table card | It is here while the session is being played. Open it early to lay out the shelf. / Open it to see what the GM shows. | Open it early to lay out the shelf. / Open it to see what the GM shows. |
| `ThisWeek.jsx`, no session yet | Nothing is scheduled yet. Once there is a session, this page becomes it — the time, who is coming, and what still needs doing before you play. | Once there is a session, this page shows its time, who is coming and what is left to do. |
| `ThisWeek.jsx`, archived campaign intro | The campaign is put away, so nothing can be scheduled. Everything that happened in it is here to read. | Nothing can be scheduled. What happened is here to read. |
| `ThisWeek.jsx`, archived banner (can restore) | …reminders have stopped. Everything in it is kept and still readable. | …reminders have stopped. Everything is kept and readable. |
| `ThisWeek.jsx`, archived banner (cannot restore) | …reminders have stopped. Restoring it takes {owner}, or an instance administrator. | …reminders have stopped. Only {owner} or an instance administrator can restore it. |
| `ThisWeek.jsx`, at-risk banner | …It has not been cancelled; nobody has to do anything yet. | …It has not been cancelled; nothing to do yet. |
| `components/session/AreYouIn.jsx`, hint before answering (vote) | The vote on a time is where you say whether you are coming. | Say whether you are coming in the vote. |

## A session (`/sessions/:id`)

| Where | Before | After |
|---|---|---|
| `forms.jsx`, edit conflict banner | What you typed is still here and has not been saved. Loading theirs replaces it. | Your edits are unsaved. Loading theirs replaces them. |
| `forms.jsx`, cancel dialog | Everyone at the table is told, on Discord and by email if they asked for it. The notes and the times stay, so you can put it back on the calendar later. | Everyone at the table is told, on Discord and by email if they asked. The notes and times stay, so you can put it back later. |
| `forms.jsx`, put back dialog | It goes back to Upcoming as it was before it was called off, and everyone is told. Why it was called off stays in its history. | It goes back to Upcoming as it was, and everyone is told. Why it was cancelled stays in its history. |
| `VoteGrid.jsx`, legend | — not answered, which is not a no | — not answered, not a no |
| `ReviewSummary.jsx`, hint while a rewrite runs | A rewrite is running — editing, rewriting and approving wait until it has finished. | A rewrite is running. Editing, rewriting and approving wait for it. |
| `ReviewSummary.jsx`, edit conflict | Your edit is still here, not saved. Saving it replaces what is there now, which stays in Versions. | Your edit is not saved. Saving replaces what is there now, which stays in Versions. |
| `ReviewTranscript.jsx`, edit conflict | Your edit is still here, not saved. Saving it replaces what is there now. | Your edit is not saved. Saving replaces what is there now. |
| `ReviewEvents.jsx`, events blocked by a rewrite | A rewrite is running — the events can be corrected again once it has finished. | A rewrite is running. Events can be corrected once it finishes. |
| `RecordingPanel.jsx`, recorder not heard from | Nothing has been heard from the recorder yet. This clears as soon as it answers. | Nothing heard from the recorder yet. This clears when it answers. |

## The table (`/sessions/:id/table`)

| Where | Before | After |
|---|---|---|
| `GmTable.jsx`, empty shelf | Cards come from Prep and the wiki (“Add to the shelf”), or from Find. | Add cards from Prep, the wiki or Find. |
| `GmTable.jsx`, position did not save | It stays where you left it on this screen. Reloading before this saves would put it back. | It stays here for now. Reloading before it saves puts it back. |
| `ScenesPanel.jsx`, intro | A scene lasts beyond tonight. The docks are the docks next month too. | A scene lasts beyond tonight. |
| `Preview.jsx`, rule already a card | Added as a card. Show it and the players see only its name and what you write for them. | Added as a card. Players see only its name and what you write for them. |
| `PlayersTable.jsx`, nothing shown yet | Nothing has been shown to the table yet. Anything your GM shows this session will appear here. | Nothing shown to the table yet. What your GM shows appears here. |
| `TableDialogs.jsx`, keys list footer | The single keys work while you are on the board or the stage, so typing in a note never moves the stage. | Single keys work on the board or the stage, so typing in a note never moves the stage. |
| `RevealModal.jsx`, nothing to show | There is nothing here for the players yet. Write what they see, and it is shown instead of the card. | Nothing here for the players yet. Write what they see; it is shown instead of the card. |

## Considered and left

- Recording announcement banner ("Recording — but I couldn’t post the announcement. / Tell the table it’s being recorded."): the consent wording (D171), also in the test-the-bot flow and journey `j4b`.
- "Lines and veils this table has agreed. Anything you raise here is anonymous — no name is stored, ever.": a promise about anonymity; the wording is the commitment.
- Note audience lines ("You and the GM can read this. Nobody else at the table can."): privacy statements.
- Confirmation bodies that state a consequence (approve, withdraw approval, rewrite, delete a highlight, mark as played): already one consequence each.
- "The rest of this page is fine." and "Nothing has changed." under load failures: short reassurance that the failure is contained.
- "The bot lives there." under "No Discord server is set up for this campaign.": says why it matters; the second clause is four words.
- Names of tabs, buttons and sections (Needs you, This week, Read, Review, Notes, Manage, Versions): used by Help and the bot.
- "add one instead" in the start-the-vote dialog: a pinned button label in many tests.
- Public front door, Settings, Help, backend and bot text: out of scope for this pass.
