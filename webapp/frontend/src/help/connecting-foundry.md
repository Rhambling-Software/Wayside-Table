# Connecting Foundry

If your group plays in Foundry VTT, Wayside Table can pair with your world. Then
you can send NPCs, creatures, wiki pages and characters into Foundry, see your
players’ characters on Members, and keep a record of what happened in Foundry
while you played.

Pairing is for GMs. Players don’t need to do anything in Wayside Table.

If you’re new to Wayside Table, read
[Running your first campaign](/help/gm) first.

---

## Before you start

- **Pathfinder 2e gets the most.** NPCs and creatures arrive with their stat
  blocks, Members shows each character’s level, HP and AC, and character sheets
  go to and from Foundry. Other game systems get the basics: an NPC arrives with
  its name and picture in Foundry’s own NPC type, with its description in a
  GM-only journal.
- **Your Wayside Table must be on https.** Foundry connects to Wayside Table over a
  secure connection. Whoever runs your Wayside Table sets this up once.
- **You need to be a Gamemaster in Foundry** to pair the world.

## 1. Install the module

In the campaign, open **Settings → Foundry** and copy the manifest link.

In Foundry’s setup screen, open **Add-on Modules**, choose **Install Module**,
and paste the link. Then turn the module on in your world.

When whoever runs your Wayside Table updates it, update the module too, in the same place. A few things work only with the latest module, and Wayside Table says so where it matters (“Update the Wayside Table module in Foundry…”).

## 2. Pair your world

On **Settings → Foundry**, choose **Get a code**. In Foundry, open **Game
Settings**, then **Wayside Table connection**, and type the code.

The code works once, for 10 minutes. Each GM who opens the world pairs once,
with a code of their own (**Pair another GM**).

Settings → Foundry then says **Connected** while the world is open in Foundry,
and whose browser holds the link. Only one GM’s browser holds it at a time; if
that GM closes Foundry, another GM’s open world takes over.

The campaign’s owner can **Unpair** the world, which stops everything and
switches off every picture link Wayside Table gave Foundry.

## 3. Characters on Members

Once the world is paired, **Members** shows a Foundry line under each linked
character: level, class, HP, AC, and when it was last refreshed. GMs and the
character’s own player see it.

Only **player characters** appear: a Character actor with at least one player
(not a GM) as its **Owner** in Foundry. If your world’s characters are owned
only by GMs, Members says the world has no player characters yet. Give each
player Owner of their character in Foundry’s Configure Ownership, then press
**Refresh**.

Characters link to their Foundry actors by name automatically, including any “heard as” names. If one doesn’t, use **Link to…** in the Foundry characters
block. Each link has **Change** and **Unlink**.

The same block lists the world’s **Foundry users** and the member each one is.
Wayside Table works this out from who owns which character, and you can change
it. Linking matters for privacy:

- When a member asks to be erased, Wayside Table erases what they typed in Foundry too.
- Those 2 players can read a whisper between them once a GM confirms who they are by linking them or their characters.
- Wayside Table credits typed chat to whoever typed it, even if they speak as someone else’s character.

## 4. Sending things to Foundry

**Send to Foundry** is on NPC and creature pages, on creatures in the rules
library, and on NPCs you make in Prep. It’s also on every other wiki page:

- An **NPC or creature** arrives as an actor in a “Wayside Table” folder, with its
  stat block, its page text as notes for everyone, and its GM blocks as notes
  for GMs only.
- **Any other page** (a place, a group, an item) arrives as a journal with 2 pages: **For the table**, which players can read when the wiki page is
  visible to everyone, and **GM notes**, for GMs only. Wayside Table never sends what only certain players can see.
- A page’s **picture** comes too, as the actor’s portrait and token.
- **Wiki links** become Foundry links when the page they point to is also in
  Foundry, and plain words when it isn’t. A link to a page players can’t see
  is always plain words.

If no GM has the world open, the page says **Waiting for Foundry**, and Wayside Table sends it as soon as one does. A page already in Foundry says **Send again**, which updates it.
Settings → Foundry lists anything still waiting, with Cancel.

## 5. Character sheets

A character linked on Members can go to and from Foundry (Pathfinder 2e).

- **Send to Foundry**, on the character’s sheet, creates the character in Foundry
  the first time and updates its build later: ancestry, class, level, ability
  scores, skills, feats, spells and gear. The character’s player or a GM can
  send it. Wayside Table can’t give a player ownership in Foundry, so after the
  first send you get a whisper asking you to give them Owner.
- **During play, Foundry keeps the sheet up to date** whenever the world is open:
  hit points, conditions, hero points, spell slots, focus, and potions and ammo
  used. While the world is open, those controls on the sheet are read-only.
- **If the build changes in Foundry** (a level-up, a new feat or item), the sheet
  says **Foundry’s build differs**. **See what’s different** lists the changes,
  and **Update from Foundry** brings them in as a new version of the sheet,
  which you can put back.
- **A character already in both places**, like one you made by hand in
  Foundry, asks once which version should be used: **Keep Wayside Table’s**
  (update Foundry to match) or **Keep Foundry’s** (update the sheet to match).
- **Hero points** go back to 1 at the start of each session, as the rules say.
  Wayside Table sends that to Foundry.

Wayside Table doesn’t send coins to Foundry yet. Track the party’s gold in Wayside Table.

## 6. What Foundry records during a session

While a session is in progress, Wayside Table keeps what happens in your Foundry
world: rolls, attacks, damage, saves, skill checks, spells, initiative, combat
rounds and turns, typed chat, and bookmarks.

- **Bookmarks.** Anyone at the table can press **Mark this moment** in Foundry’s
  chat panel (or set a key for it in Configure Controls). The events around a
  bookmark count as important in the summary, and the quotes around it lead the
  highlights.
- **After the session,** its page shows a **From Foundry** list of everything at
  its time. On the Review tab, a line’s time opens the transcript at that
  moment.
- **The summary uses the dice** for numbers and outcomes (a hit or a miss,
  damage, who went down), and the transcript for what people said and decided.
- **Typed chat** joins the transcript as lines marked **[typed]**. Whispers never
  do.
- **Turns.** Foundry’s combat runs the order while Foundry is connected. In Table mode, **Turns** shows the order and the round and says **Foundry is running this fight.** Add, remove and advance turns in Foundry. **Hidden** or **Shown** on a creature follows Foundry.
- **What stays with the GMs:** blind rolls, whispers to the GM, and hidden
  tokens’ turns are shown to GMs only. A creature whose name players can’t see
  in Foundry reads as “a creature” to players and in the summary, including
  when someone types its name in chat. GMs see the name.

## 7. Portraits

When a character’s wiki page has no picture, its Foundry portrait becomes the
page’s picture. Wayside Table never replaces a picture someone chose.

If your Foundry server is on your own network rather than the internet, Wayside
Table won’t fetch from it until an administrator trusts it: **Admin → Discord →
Foundry worlds on your network**, then **Trust** next to the world. Trusting
names the exact world and address. Pairing the world again clears it.

## When something isn’t working

- **Settings → Foundry says Not connected:** open the world in Foundry, as a GM
  who has paired.
- **Nothing on Members after Refresh:** check that each player owns their
  character in Foundry.
- **“Update the Wayside Table module…”:** update it in Foundry’s Add-on Modules.
- **No portraits from a Foundry on your own network:** an administrator needs to
  trust the world. If it was paired before v5.0, pair it again first.
- **Something waited too long:** Wayside Table drops a send that waits 14 days for the world to open. Send it again from its page.
