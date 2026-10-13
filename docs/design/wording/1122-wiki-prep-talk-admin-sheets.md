# Wording pass, part 2b: wiki, Prep and Planning, Talking, sheets, Admin (#1122)

Follows `1122-busiest-pages.md` and uses its rules: cut filler and restated
context, keep the consequence in a confirmation (D12), keep names of things
as other pages and Help use them, no explanatory callouts on frequent pages
(D20, D208). Audience, privacy, safety and Admin-warning wording is untouched.
Only real changes are listed. File paths are under `webapp/frontend/src/`.

## The wiki

| Where | Before | After |
|---|---|---|
| `pages/wiki/Front.jsx`, empty wiki (GM) | Nothing is written down yet. Pages appear here as you write them, and as you approve what each recording suggests. | Nothing written yet. Pages appear as you write them and as you approve what recordings suggest. |
| `pages/wiki/Front.jsx`, empty wiki (player) | Nothing is written down yet. Pages appear here as the GMs write them and as the story goes. | Nothing written yet. Pages appear here as the GMs write them. |
| `pages/wiki/ArticleMore.jsx`, rephrase | The LLM rewrites the page in plainer words. It keeps every fact, link and GM block, and nothing changes until you have read the draft. | Rewrites the page in plainer words, keeping every fact, link and GM block. You read the draft before anything changes. |
| `pages/wiki/ArticleMore.jsx`, backstory | Drafts where they came from, out of what the wiki and the sessions already say. You read it before it goes anywhere. | Drafts where they came from, from what the wiki and sessions already say. You read it first. |
| `pages/wiki/ArticleMore.jsx`, stat block | Drafts stats that fit what the page says they can do. You read them before they are saved. | Drafts stats to fit what the page says. You read them before they are saved. |
| `pages/wiki/Draft.jsx`, nothing to convert | That is an answer, not a failure: the page never gives the numbers. Write a stat block from scratch instead. | The page never gives the numbers. Write a stat block from scratch instead. |
| `pages/wiki/Editor.jsx`, cannot edit this page | In this campaign, who may change a page is set in the wiki's settings. | Who may change a page is set in the wiki's settings. |
| `pages/wiki/Editor.jsx`, sent to the GM | It waits in Suggested wiki updates, and nothing changes until a GM accepts it. What you wrote is kept with it. | It waits in Suggested wiki updates until a GM accepts it. What you wrote is kept with it. |
| `pages/wiki/Editor.jsx`, suggest-only banner | In this campaign players suggest. Yours goes to Suggested wiki updates, and nothing changes until a GM accepts it. | Yours goes to Suggested wiki updates, and nothing changes until a GM accepts it. |
| `pages/wiki/Map.jsx`, upload hint | An image; there is no drawing tool. A big one is cut into tiles so it pans smoothly on a phone. | An image; there is no drawing tool. Big ones are tiled so they pan smoothly on a phone. |
| `pages/wiki/Map.jsx`, lead (GM) | Everything on it, including what the players can’t see. A place that has its own map opens it. | Everything, including what players can’t see. A place with its own map opens it. |
| `pages/wiki/Map.jsx`, lead (player) | …A place that has its own map opens it. | …A place with its own map opens it. |
| `pages/wiki/Suggestions.jsx`, empty | Nothing suggested right now. Suggestions arrive after a session’s recording is summarised, and when a player suggests a change. | Nothing suggested. Suggestions arrive when a session’s recording is summarised or a player suggests a change. |
| `pages/wiki/Suggestions.jsx`, failed to load | They are all still there. Try again in a moment. | They are all still there. |
| `pages/wiki/Rules.jsx`, add-to-wiki dialog | A new page in the wiki, for the GMs until you share it, starting from this entry. It keeps a link back to the rules entry. | A new wiki page from this entry, for the GMs until you share it. It links back to the rules entry. |
| `pages/wiki/Rules.jsx`, lead | The game system’s rules and creatures, from its content pack, and this table’s house rules. | The game system’s rules and creatures, and this table’s house rules. |

## Prep and Planning

| Where | Before | After |
|---|---|---|
| `pages/prep/PrepSheet.jsx`, `NextSheet.jsx`, not a GM | Prep is for the GMs of this campaign: it is where a GM gets each session ready. What the table sees of it arrives on the night. | Prep is for the GMs of this campaign. What the table sees of it arrives on the night. |
| `pages/prep/Planning.jsx`, not a GM | Planning is for the GMs of this campaign: it is where a GM gets its sessions, arcs and scenes ready. What the table sees of it arrives on the night. | Planning is for the GMs of this campaign. What the table sees of it arrives on the night. |
| `pages/prep/PrepSheet.jsx`, offline banner | …What you have written is still here, and it saves as soon as the connection is back. | …What you have written is still here and saves when the connection is back. |
| `pages/prep/PrepSheet.jsx`, nothing carried forward | Nothing is carried forward. Pin something on a sheet and it rides along from then on. | Nothing carried forward. Pin something on a sheet and it rides along. |
| `pages/prep/PrepSheet.jsx`, "What I want" placeholder | One line is enough. It steers the plan and the tools. | One line steers the plan and the tools. |
| `pages/prep/Planning.jsx`, nothing pinned | …it is listed here for as long as it rides along. | …it is listed here while it rides along. |
| `pages/prep/Planning.jsx`, no scenes | No scenes yet. A scene can be made before it has anything in it. | No scenes yet. A scene can start empty. |
| `pages/prep/Planning.jsx`, nothing kept | Nothing kept for later. Keep something from the tools here, and it waits in this list until it is moved to a sheet. | Nothing kept for later. Keep something from the tools and it waits here until it is moved to a sheet. |
| `pages/prep/PlanSection.jsx`, slow draft | Still drafting after a minute. It will appear here when it is done. | Still drafting after a minute. It will appear here. |
| `pages/prep/tools/Names.jsx`, names not ready | Ready-made names are not available right now. A feel still works; the first one takes a little longer. | Ready-made names are not available. A feel still works; the first one takes a little longer. |
| `pages/prep/tools/Lookups.jsx`, search failed | The search did not answer. Try again in a moment. | The search did not answer. Try again. |

## Talking

| Where | Before | After |
|---|---|---|
| `pages/discussions/Board.jsx`, lead | …the Discord scroll. Threads about one article or one session are here too, and on its Talk tab. | …the Discord scroll. |
| `pages/discussions/NewThread.jsx`, About hint (twice) | A thread about something is listed on its Talk tab as well as here. | Also listed on its Talk tab. |

## Character sheets

| Where | Before | After |
|---|---|---|
| `pages/sheet/LevelUp.jsx`, sheet changed elsewhere | This sheet changed somewhere else since you opened it. Nothing was changed: open the sheet again, then level up. | This sheet changed elsewhere since you opened it. Nothing was changed. Open the sheet again, then level up. |
| `pages/sheet/LevelUp.jsx`, level would not load | The sheet is as it was. Try again in a moment. | The sheet is as it was. |
| `pages/sheet/SheetPage.jsx`, sheet would not load (twice) | The page is still here. Try again in a moment. | The page is still here. |
| `pages/sheet/StartCharacter.jsx`, character would not load | Try again in a moment. (banner body, beside a Try again button) | (no body; the title and the button say it) |

## Admin

| Where | Before | After |
|---|---|---|
| `pages/admin/AdminAbout.jsx`, tagline hint | Optional, and one line. It finishes the sentence on the front door: … Left empty, the sentence simply ends after who runs it. | Optional, one line. It finishes the front door sentence: … Left empty, it ends after who runs it. |
| `pages/admin/AdminAbout.jsx`, privacy policy intro | …how to have it removed. What you write here goes above it, in your own voice. | …how to have it removed. What you write goes above it. |
| `pages/admin/AdminAbout.jsx`, lead | …The retention lines on the privacy page are not here: they follow Recording & retention. | …The privacy page’s retention lines follow Recording & retention. |
| `pages/admin/AdminImport.jsx`, lead | It is the same as New campaign → Import a file on Home, here for doing it on someone else's behalf. | Same as New campaign → Import a file on Home, but on someone else's behalf. |
| `pages/admin/AdminUsers.jsx`, offer ownership | What the owner is for: nobody can remove the owner as an administrator or delete the account, so… | Nobody can remove the owner as an administrator or delete the account, so… |
| `pages/admin/AdminPacks.jsx`, loading in the background | It is big enough to take a few minutes. It shows in the list above as it goes. | It can take a few minutes. It shows in the list above as it goes. |
| `pages/admin/AdminIndex.jsx`, lead | Everything about this server rather than any one campaign. Only its administrators see it. | About this server, not any one campaign. Only its administrators see it. |
| `pages/admin/*` (About, AI, Backup, Discord, Email, Recording, Users), failed to load | Nothing has changed. Try again in a moment. | Nothing has changed. |
| `pages/admin/*` (Audit, Backup, Campaigns, Health ×2, Notices, Plans, Recording, Usage ×2), failed to load | Try again in a moment. (banner body, beside a Try again button) | (no body; the title and the button say it) |

## Considered and left

- Table rules & safety (`pages/safety/`): the anonymity promises (“no name is stored, ever”, “Nobody’s name is on these”, “there was never a name on it”) and the lead’s “Everyone can read it”. Left as written.
- Audience statements: “Just you and the GMs can read it” (handouts), “Only GMs will see it”, “The narrowest, to start… narrowing it later hides what was already said” (new thread), the player-facing Stop lines for Draft, Suggestions and Wiki health (who the page is for), and “You are editing what players can see. Anything the GM keeps private… stays exactly as it is.” (editor).
- Admin warnings about what an action exposes or deletes: make an administrator, delete an account, the audit log’s “recorded here and nowhere else”, the Campaigns lead (“who and how, never what”), the Discord lead (“nothing here sends a message anywhere”), retention and cap text in Recording & retention, notice-action “All or nothing” line.
- Recording consent and retention: not touched anywhere.
- “A character isn’t here… cleared after 30 days untouched”: retention.
- Licence notices (ORC, CC BY) and the game’s printed reminders on a sheet: verbatim.
- Confirmation consequences (Versions “How it is now is kept as a version”, Quests “kept in Deleted articles, where you can put it back”, Map “It goes from the map for everyone who could see it”, Start a character “Everything chosen so far goes, and the rolls with it”): already one consequence each.
- “Nothing in the wiki has been lost.” and its kin under load failures: short reassurance that the failure is contained.
- Tool, tab and button names (Talk, History, Suggested wiki updates, Deleted articles, Wiki health, Rules & bestiary, the margin tools): used by Help and other pages.
- Short hints that are already a clause (“Optional”, “One line”, “Optional. Read the page as a visitor sees it.”).
- `components/SeriesManager.jsx` and `components/TitleIdeas.jsx`: series text lives in campaign Settings, which another builder has.
- Shared `src/ui/` components: no string on these pages was both wordy and safe to change for every caller.
- Wiki editor text about pictures, `WikiText`, `RecapText`: assigned elsewhere (#1138).
