"""What a made NPC is, wants, hides, looks like and sounds like (#1858).

Written for Wayside Table, one line each, and drawn with no AI. Nothing in them
says what somebody is from how they look or speak, or makes a joke of it.

``{they}``, ``{them}``, ``{their}``, ``{theirs}`` and ``{themself}`` become the person's own
pronouns. Keep the verb after ``{they}`` in the past tense: it is the same word
for she, he, they and xe.
"""


def lines(text: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in text.strip().splitlines() if x.strip())


OCCUPATIONS = lines("""
ferry hand
beekeeper
well digger
bell ringer
candle maker
tax collector
midwife
gravedigger
innkeeper
night guard
mapmaker
horse doctor
letter carrier
rope maker
salt trader
charcoal burner
herb seller
traveling judge
court clerk
bridge keeper
goat herder
glassblower
locksmith
lamplighter
fishmonger
ship’s cook
stonecutter
bookbinder
falconer
wagon driver
barber
baker
brewer
potter
tinker
weaver
dyer
shepherd
miller
cooper
fortune teller
lighthouse keeper
rat catcher
street sweeper
puppeteer
ballad singer
pawnbroker
money changer
gatekeeper
gamekeeper
tanner
toy maker
wig maker
clockmaker
river pilot
net mender
diver
quarry foreman
mine surveyor
retired soldier
temple cleaner
pilgrim
tutor
translator
portrait painter
sign painter
chimney sweep
roof thatcher
hedge witch
apothecary
bonesetter
executioner
jailer
auctioneer
knife sharpener
cheese maker
orchard keeper
mushroom picker
trapper
ice cutter
wine merchant
spice trader
cloth merchant
secondhand bookseller
messenger
squire
herald
steward of a large house
stable hand
laundry worker
actor between jobs
dance teacher
fencing teacher
wrestler
gambler
bounty hunter
caravan guard
shipwright
sail maker
harbor inspector
archivist
astronomer
coffin maker
bell founder
mosaic tiler
""")

WANTS = lines("""
a place on a ship that goes to sea
to be paid what {they} earned last winter
to see the capital once
to find out who wrote the letter {they} carried
a quiet room and a week of sleep
to win back a house lost at cards
a teacher who will take {them} seriously
to sell 1 thing and never say where it came from
to get a brother out of jail before the trial
news of a caravan that is 9 days late
to beat an old rival at anything
to be invited to the midsummer feast
to marry, and for nobody to ask whom
to leave town without anyone following
a cure for a sick horse
to hear {their} own song sung in a tavern
somebody to read a contract before the signing
a second chance with {their} sister
to buy the shop {they} rented for years
to know what is under the old mill
a good sword, though {they} can’t use one
to be forgiven by a friend who moved away
to keep {their} children out of the army
to finish a map that has 1 blank corner
to be asked for advice
an honest buyer for a strange animal
to get a stolen ring back before anyone notices
to see a dragon from a safe distance
to retire, as soon as somebody can replace {them}
to prove that the old treaty is a fake
company on the north road
to have {their} name carved on something
to be owed a favor by somebody important
to stop a wedding
to learn to read
enough coin to pay off 1 debt and start another
to find {their} dog
to hear the truth about {their} father
to move the market back to where it used to be
to stay out of this, whatever it is
a witness who will speak up
to taste the food {they} grew up with
to close the business before winter
to get rid of a guest who won’t leave
to be the first to cross the pass this year
a better lock
to talk to the dead, for 1 minute
to buy back a promise
to be left out of the song about the battle
to keep the bridge open, whoever pays for it
a letter delivered by hand, and no questions
to be captain of something
to get home before the baby comes
an apology from the temple
to sleep without the same dream
to know who keeps leaving flowers at the door
to trade a family secret for a better one
to win the harvest contest fairly, this time
to have somebody else in charge
""")

HIDES = lines("""
{they} sold the ferry’s timetable to smugglers
{they} deserted from the army 6 years ago
{they} found the missing money and kept it
{they} never passed the exam {their} job needs
{their} real name is on a wanted notice 2 towns over
{they} saw who set the fire
the medicine {they} sold last month was colored water
{they} let the prisoner go
{their} family still serves the old queen
{they} can’t read, and signed anyway
there is a door behind the shelves, and something knocks
{they} gave the guards a wrong description on purpose
{they} wrote the anonymous letters
the map {they} sold leads somewhere {they} never went
{they} owed money to the person who was found in the river
{they} married twice and ended neither marriage
the sword over the fireplace isn’t {theirs}
{they} sent for help, and told nobody that it was refused
{they} once worked for the people you are looking for
{they} buried something under the new floor
{their} brother leads the bandits on the north road
{they} swapped the relic for a copy
{they} heard the victim call for help and did nothing
the curse is real, and {they} asked for it
{they} took a payment to lose the contest
{they} read other people’s letters, and never forgot 1 of them
{they} promised the same land to 2 buyers
{they} lied about the age of the wine
{they} hid a child from the soldiers, and the child is still here
{they} blamed a friend for {their} own mistake
{their} coin comes from a noble who wants reports
{they} came back from the woods a day before {they} said
{they} found the way in, and lost 2 friends there
{they} started the rumor about the well
{they} kept the key after {they} lost the job
{they} met the duke once, and it did not go well
{they} can’t stand the sight of blood, and the whole town thinks otherwise
{they} made a deal with something in the lake
{they} gave up a claim to the title, in writing
the old dog isn’t a dog
{they} voted against the village and never said so
{they} broke the bell
{they} heard the ghost say {their} name
{they} paid for {their} license with a favor
{they} watered down the lamp oil the night of the wreck
{they} kept a list of everyone who passed through
{they} never fought in the war, whatever the stories say
{they} took the blame for somebody, and was paid for it
{they} took 1 last job, and it isn’t done
{they} planned to run away tonight
""")

LOOKS = lines("""
rope-burned hands, a coat 2 sizes too big
1 silver earring and a very clean collar
ink on every finger
boots that cost more than the rest of the outfit
hair cut short with a knife
a patched cloak with good buttons
a burn on the left sleeve, never mended
gray braids pinned up with a pencil
a soldier’s posture and a baker’s apron
freckles, and a gap between the front teeth
a scarf in summer
small round glasses mended with wire
a ring of keys, and only 2 of them worn
tall, and used to low doors
broad shoulders, and a bad knee
flour up to the elbows
a hat with a feather that has seen better years
mud to the knees and a clean face
a walking stick with a carved fox on top
a mended nose and a friendly smile
pockets full of string
a fine coat with somebody else’s initials
sunburn on 1 side of the face
paint under the nails
a wheeled chair with brass fittings, well oiled
a crooked little finger
a blue glass bead on a cord
a leather apron with a hundred small tools
straw in the hair
a hand missing 2 fingers, and quick with the rest
dark circles under the eyes
a wide belt with nothing on it
gloves, always
a tattoo of a ship on the forearm
a shaved head and a thick gray beard
a scar through 1 eyebrow
clothes folded and mended with great care
a wooden leg with a pattern of leaves
long sleeves with something up 1 of them
a coat that smells of smoke
bright embroidery on a plain shirt
a stoop, and sharp eyes
bare feet, even on stone
a face people think they know
a very old uniform, without its badges
wet hair, whatever the weather
a basket that never gets put down
a hearing horn on a ribbon
too many rings
a different hat every day
""")
