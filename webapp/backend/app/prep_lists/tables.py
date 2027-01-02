"""The random tables that come with Wayside Table (#1858).

Each is 12 results for any fantasy game: no rules, no level, no named world. A
result is something the players meet, not what they do about it. The id is kept
in History, so it never changes once released.
"""

from dataclasses import dataclass

from app.prep_lists.people import lines


@dataclass(frozen=True)
class WrittenTable:
    id: str
    name: str
    results: tuple[str, ...]


TABLES: tuple[WrittenTable, ...] = (
    WrittenTable(
        "road",
        "On the road",
        lines("""
A cart with a broken wheel, and a driver who won’t say what’s in it
Fresh tracks that cross the road and stop
A traveling musician who knows 1 of you by name
A toll gate that wasn’t here last month
Rain, and a barn with a light in it
A dog with a letter tied to its collar
2 families going opposite ways, each sure the other is headed for trouble
A milestone with the wrong town carved on it, recently
A riderless horse, still saddled and not tired
Soldiers asking everyone the same question
A roadside shrine with today’s flowers and no village for miles
A bridge with a fresh rope across it, and nobody near
"""),
    ),
    WrittenTable(
        "street",
        "In a city street",
        lines("""
A child follows you for 3 streets, then asks for help
A funeral goes by, and 1 of the mourners is smiling
Somebody has painted over every street sign
A shopkeeper insists that you already paid
2 guards chase a goose and lose
A window opens, and a bag lands at your feet
Everyone on this street is indoors, at midday
A street preacher describes 1 of you exactly
A cart of fruit tips over, and there is something else under the fruit
A stranger hands you a key and keeps walking
The bells ring an hour that doesn’t exist
A crowd watches a house that isn’t doing anything, yet
"""),
    ),
    WrittenTable(
        "tavern",
        "In a tavern",
        lines("""
Somebody is buying drinks for everyone and looks miserable
The best table is laid for a guest who is 10 years late
A card game where every player is cheating
The cook has quit, and the innkeeper asks whether you can make soup
A song about a battle, and somebody who was there disagrees
An arm-wrestling champion looking for a loss that looks real
A map is carved into the underside of your table
The room you paid for is already slept in
2 strangers are wearing the same disguise
A bard is paying for stories, and pays more for true ones
The cellar door is nailed shut, from this side
Everyone stops talking when you say where you came from
"""),
    ),
    WrittenTable(
        "woods",
        "In the woods",
        lines("""
A ring of stumps, cut all on the same day
Washing hung out to dry, and no house
A deer that isn’t afraid of you, and should be
Somebody’s camp, with the fire still warm and the food untouched
A path that is easier to follow at night
Bird calls that answer each other in a pattern
An old boundary stone, moved 20 paces
A hunter’s trap with a boot in it
Trees full of ribbons, each with a name
A well, far from anything, with a new bucket
Children’s laughter, always the same distance away
A tree that fell across the path, and has an axe still in it
"""),
    ),
    WrittenTable(
        "sea",
        "At sea",
        lines("""
A ship’s boat with oars, water and nobody in it
A light where the chart shows open water
The ship’s cat won’t come on deck
A passenger isn’t on the list, and 1 on the list isn’t aboard
Fog, and another ship’s bell, very close
The water is warm here, in winter
A barrel floats by, and something inside it moves
Birds, far from any land, all sitting on the water
A sail on the horizon that turns whenever you turn
The anchor comes up with a door handle on it
A sailor swears that yesterday’s star is gone
The wind stops, and the ship doesn’t
"""),
    ),
    WrittenTable(
        "underground",
        "Underground",
        lines("""
A draft that smells of fresh bread
Chalk arrows, half of them rubbed out
A staircase that goes up for longer than you came down
Mining tools, set down neatly in a row
An echo that comes back with 1 extra word
A lit lantern, and a second one a long way ahead
Water that flows uphill, slowly
A door with its bolts on the other side
Bones, sorted by size
A sleeping bag, a book and a half-eaten apple
The floor is newer than the walls
A knocking that stops when you do
"""),
    ),
    WrittenTable(
        "market",
        "At a market stall",
        lines("""
A cage with a sign that says “Empty,” and it is heavy
A portrait of 1 of you, 50 years old
Honey that the seller won’t let children buy
A box of keys, sold by weight
Your own stolen goods, at a good price
A cloak that was returned 3 times this week
Seeds with no name, and a seller who wants to know what grows
A sword with a name on it that isn’t for sale to that family
A bottle of something labeled only with a date, next month
Secondhand letters, still sealed
A bird that repeats 1 address
A tent with a long line outside, and nobody who can say what for
"""),
    ),
    WrittenTable(
        "pockets",
        "In somebody’s pockets",
        lines("""
A child’s drawing of a house with too many windows
A receipt for 12 shovels
Half of a torn playing card
A tooth wrapped in silk
A love letter, corrected in red ink
A key with a room number and no inn
A list of names, with the last one still wet
A whistle that makes no sound
Foreign coins, all from the same year
A pressed flower that grows only in 1 valley
A ticket for a boat that left this morning
A note in the owner’s own writing: “Don’t trust me after dark”
"""),
    ),
    WrittenTable(
        "ruin",
        "In a ruin",
        lines("""
A table set for 8, with dust on 7 of the plates
A statue whose face has been replaced
Writing on the wall, in chalk, in your language
A garden that somebody still waters
A throne turned to face the wall
A bell with no rope, and a rope with no bell
Footprints that start in the middle of the room
A mosaic with 1 piece missing, and it fits in a hand
Doors marked with the same warning in 4 languages, and in a fifth it’s a welcome
A birdcage big enough for a person
A library where every book is open to the same page
A newer camp, left in a hurry
"""),
    ),
    WrittenTable(
        "weather",
        "Weather that matters",
        lines("""
Fog so thick that people walk with a hand on the wall
Warm wind in the wrong season, and the ice is moving
Hail that breaks roof tiles and keeps everyone in 1 room
A dry storm: lightning, and no rain for weeks
3 days of rain, and the ford is gone
Snow that fell only on 1 side of the street
A red sunset, and the old people go indoors
Wind that carries voices from the next valley
Frost in the shape of footprints
Heat that stops all work from noon to evening
A rainbow at night, and everyone wants a meaning
Sudden calm, and every animal lies down
"""),
    ),
    WrittenTable(
        "trouble",
        "Something goes wrong",
        lines("""
The person you came to meet was arrested this morning
Somebody got here first and did a worse job of it
The guide admits that it was 1 visit, and years ago
The key breaks in the lock
A witness turns up, aged 6 and very sure
The wrong crate was delivered, and its owner is on the way
Your description is posted at the gate, and it’s nearly right
The price has doubled since yesterday
Somebody recognizes the horse
The plan depended on a holiday, and it was last week
A friend is on the other side of this, and didn’t know about you either
The fire spreads
"""),
    ),
    WrittenTable(
        "notices",
        "On the notice board",
        lines("""
Lost: 1 goat. Found: 1 goat. 2 different goats
Wanted: somebody to sleep in a house for 1 night
Reward for the return of a ladder, no questions asked
The well on Cooper’s Lane is closed until it stops
Strong swimmer needed. Bring a knife
For sale: wedding dress, never collected
Would the person leaving flowers at my door please stop
A town meeting tonight, and a second notice that says it’s canceled
Apprentice wanted. The last 3 were unsuitable
Do not feed the thing in the moat
A reward for a name, signed by nobody
Help wanted with a very large egg
"""),
    ),
)

BY_ID = {t.id: t for t in TABLES}
