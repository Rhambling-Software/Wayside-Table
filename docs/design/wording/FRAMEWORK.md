# Wayside Table wording framework

Owner decision, 2026-12-19 (D391). **Every word Wayside Table shows follows these
rules.** New wording that follows them needs no separate approval. The Wording
Review artifact is for passes the owner asks for, not for every change.

**Aim:** brief and impossible to misread, for users and admins alike.

**Scope:** everything a user or admin reads, including the app, emails, the bot's
Discord posts, Help, and error responses (`{"detail": ...}`). Not covered: code
identifiers, and the names other products give their own things (Foundry's
"Observer", a game's own terms), which are quoted as they are.

## The rules

1. **One message, said once.** Use the fewest words that carry the meaning,
   usually one sentence. Never follow it with a sentence that restates it.
2. **Plain, literal words.** Use common words in their ordinary meaning. No
   idioms, metaphors, jokes or flavour in anything Wayside Table says.
3. **One name per thing, everywhere.** A feature has one name: the one on its
   button or page title. No synonyms for variety ("Archive" and "archived",
   never "put away").
4. **Say exactly what happened, to what.** Name the thing and the outcome ("The
   session was canceled", not "Done"). Give specifics (which, how many, when)
   wherever a reader could wonder.
5. **Say who acts.** "Dana approved the summary", "Wayside Table couldn't reach
   Foundry". No agentless passive ("It was not saved").
6. **Buttons say what they do.** A verb and its object ("Delete session", "Send
   to Foundry"). Never "OK", "Yes" or "Submit". A button's label matches the
   heading of the dialog it opens.
7. **Errors: what went wrong, then what to do.** No apology, no "Oops", no blame,
   no error codes for users.
8. **Confirmations state the consequence:** what changes or is lost, and whether
   it can be undone (D12).
9. **No hedging or filler.** No "just", "simply", "please note", "currently", or
   a "may" that isn't real uncertainty.
10. **Explain only where a choice is genuinely unclear.** One line at most, and
    never on frequently used pages (D20).
11. **Times and dates can't be misread.** Always give the time zone (D17), add
    the weekday where it helps, and never write "tomorrow" for something read
    in another zone.
12. **Admins get the same rules.** Technical detail, when it helps, comes after
    the plain sentence.
13. **Consistent mechanics.**
    - Sentence case.
    - Full stops on sentences, none on labels or buttons.
    - No exclamation marks.
    - Curly quotes and apostrophes.
    - No dashes used as asides.
14. **Contractions.** "isn't", "can't", "won't". Write "not" in full only for
    stress: "Do not share this link."
15. **American spelling.** "summarize", "color", "canceled".
16. **Numerals for numbers.** "4 at the table", "3 cards".
17. **Wayside Table speaks by name, never "we".**

## Names (rule 3)

One name per thing, chosen by the owner on 2026-12-19. Use these words and no synonyms.

| Thing | Name | Not |
|---|---|---|
| Where deleted things wait before they're gone for good | **trash** ("Moved to the trash", "Restore from the trash") | bin |
| A session that has happened | **played** (including the Sessions tab) | completed |
| A wiki page | **page** | lore entry, entry |
| Anything Wayside Table proposes for the GM to accept | **suggestion** | proposal |
| A campaign put out of use | **archived** ("Archive") | put away |
| Bringing back an old version, or something from the trash (owner, 2026-12-27) | **Restore** ("Restore this version", "Restored by Dana") | put back |

**The players' own voice is not Wayside Table's.** Table headings that speak as
the group ("Where we left it", "What we carry") keep their "we"; rule 17 is about
Wayside Table speaking of itself.

## How it is used

- **Writing new text:** whoever writes it applies these rules. No approval round
  is needed (owner, 2026-12-19).
- **A wording pass:** each change is listed with the rule it applies, and the
  owner reviews it in the Wording Review artifact.
- **When a rule and an older decision disagree, the rule wins,** and the older
  text is changed in the next pass.
