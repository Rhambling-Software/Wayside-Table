/* "Fill it in" (#1328), slice 1: the recipes, as data, to be rated on the
   companies page (companies.html) before anything reaches Wayside Table.

   Jobs first, not trades first (D327 to D329): every job is listed once, with
   the trades it works in. A trade then only says its sizes, its headcount, the
   job that runs it, and the jobs it must have; every other place is filled from
   every job that lists the trade, so adding a job adds it everywhere it fits
   without touching a trade.

   Written for Wayside Table. No real people, no published setting's names. Where
   a line would need to know someone's sex it is worded so it need not.

   Read by companies.html (through fill-engine.js) and by the engine test. Each
   list is plain data: edit a line and the page shows it. */
window.QB_FILL = (function () {
  var ALL = ["tavern", "inn", "brewery", "provisions", "smithy", "carpenter", "textiles", "tannery", "jeweller", "mill", "quarry", "farm", "fishing", "healer", "apothecary", "stables", "carter", "bank", "books", "theatre", "mercenary", "pawnbroker", "magic"];

  /* ── Jobs ──
     id        stable name, used by the trades below
     label     the job's plain name; a trade may give its own title
     trades    every trade the job can work in
     titles    {trade: title} where the trade calls it something else
     minSize   the smallest company that has the job
     max       how many of it one company may have (1 if left out)
     young     a relative in this job is a child, or a sibling's child
     traits    four or more things that fit the job
     relativeChance  how often the person is the owner's kin */
  var JOBS = [
    /* Running a company */
    { id: "senior-partner", label: "Senior partner", minSize: "large", relativeChance: 0.1,
      trades: ["inn", "brewery", "provisions", "smithy", "carpenter", "textiles", "tannery", "jeweller", "mill", "quarry", "fishing", "apothecary", "stables", "carter", "bank", "books", "theatre", "magic"],
      titles: { inn: "Proprietor", brewery: "Master of the brewhouse", provisions: "Master victualler", smithy: "Master of the ironworks", carpenter: "Master of the works", textiles: "Master clothier", tannery: "Master tanner and owner", jeweller: "Master goldsmith", mill: "Master miller and owner", quarry: "Quarry owner", fishing: "Fleet owner", apothecary: "Master apothecary", stables: "Master of horse", books: "Master of the scriptorium", theatre: "Master of the playhouse", magic: "Warden of the house" },
      traits: ["Never raises a voice and never forgets a debt", "Remembers every face and what it owed", "Sits in the same chair at every meeting, and the others have learned to leave it", "Gives to the temple loudly and to the poor quietly", "Reads every letter before it is sent", "Has a ledger of grudges as well as a ledger of accounts"] },
    { id: "junior-partner", label: "Junior partner", minSize: "large", relativeChance: 0.3,
      trades: ["inn", "brewery", "provisions", "smithy", "carpenter", "textiles", "tannery", "jeweller", "mill", "quarry", "fishing", "apothecary", "stables", "carter", "bank", "books", "theatre", "magic", "mercenary", "farm"],
      titles: { theatre: "Leading player", mercenary: "Second in command", farm: "Estate reeve", stables: "Master of the yard" },
      traits: ["Bought a seat with a late spouse's savings", "Wants the senior partner's chair and says so only to the mirror", "Signs everything twice", "Is always the first in and pretends otherwise", "Has a cousin in every rival house", "Is far better liked than the senior partner and knows it"] },
    { id: "manager", label: "Manager", minSize: "medium", relativeChance: 0.15, trades: ALL,
      titles: { tavern: "Head server", inn: "House steward", brewery: "Brewhouse foreman", provisions: "Shop manager", smithy: "Forge foreman", carpenter: "Yard foreman", textiles: "Loom master", tannery: "Pit foreman", jeweller: "Workshop master", mill: "Mill foreman", quarry: "Pit foreman", farm: "Farm reeve", fishing: "Harbour master", healer: "Head nurse", apothecary: "Shop master", stables: "Yard master", carter: "Dispatcher", bank: "Counting-house manager", books: "Head scribe", theatre: "Stage manager", mercenary: "Camp master", pawnbroker: "Shop manager", magic: "House steward" },
      traits: ["Writes every instruction down and checks it was read", "Is blamed for everything and passes none of it on", "Knows which door sticks and which hinge sings", "Keeps a spare coat for the day the owner shouts", "Has a list of who is owed a favour", "Counts the staff aloud each morning"] },

    /* Office and floor, in most places */
    { id: "clerk", label: "Clerk", minSize: "medium", relativeChance: 0.2,
      trades: ["bank", "carter", "books", "brewery", "textiles", "mill", "quarry", "tannery", "jeweller", "mercenary", "stables", "magic", "farm", "inn", "theatre", "provisions", "fishing", "smithy", "carpenter", "apothecary", "pawnbroker"],
      titles: { bank: "Scrivener", carter: "Tally clerk", mercenary: "Muster clerk", fishing: "Catch clerk", theatre: "Ticket clerk", farm: "Estate clerk", magic: "Records keeper", quarry: "Weigh-house clerk" },
      traits: ["Keeps a second ledger nobody has seen", "Writes in a hand nobody else can read", "Corrects the owner's sums in the margin, in pencil", "Has ink on every cuff and most of the furniture", "Knows the price of everything and the worth of nothing", "Eats lunch over the ledger and has the stains to show it"] },
    { id: "bookkeeper", label: "Bookkeeper", minSize: "medium", relativeChance: 0.2,
      trades: ["bank", "carter", "brewery", "textiles", "mill", "quarry", "mercenary", "inn", "provisions", "fishing", "carpenter", "stables", "tavern", "jeweller", "theatre", "magic", "farm", "smithy", "pawnbroker"],
      titles: { mercenary: "Paymaster's clerk", farm: "Estate accountant", theatre: "Treasurer" },
      traits: ["Has never once been out by a farthing and is proud of it", "Reckons everything in tallies on a slate first", "Distrusts anyone who rounds up", "Knows exactly who is in debt and to whom", "Cannot sleep until the day's books balance", "Lets the owner think the sums are harder than they are"] },
    { id: "apprentice", label: "Apprentice", minSize: "small", max: 2, young: true, relativeChance: 0.4,
      trades: ["smithy", "carpenter", "textiles", "tannery", "jeweller", "mill", "healer", "apothecary", "stables", "books", "theatre", "magic", "brewery", "provisions", "fishing", "tavern", "inn", "quarry", "carter", "bank", "pawnbroker"],
      titles: { smithy: "Apprentice smith", carpenter: "Apprentice carpenter", textiles: "Apprentice tailor", tannery: "Apprentice tanner", jeweller: "Apprentice goldsmith", mill: "Miller's boy", healer: "Apprentice barber", apothecary: "Apprentice dispenser", stables: "Stable boy", books: "Apprentice scribe", theatre: "Understudy", magic: "Apprentice enchanter", brewery: "Brewer's boy", provisions: "Baker's boy", fishing: "Net boy", tavern: "Potboy", inn: "Boots", quarry: "Water carrier", carter: "Yard boy", bank: "Junior clerk", pawnbroker: "Counter boy" },
      traits: ["Wants to go to sea instead", "Is always hungry and never admits it", "Copies the owner's walk when nobody is looking", "Has already broken the one thing they were told not to touch", "Practises the trade in secret on scrap", "Sleeps under the bench and is not supposed to"] },
    { id: "journeyman", label: "Journeyman", minSize: "medium", max: 2, relativeChance: 0.15,
      trades: ["smithy", "carpenter", "textiles", "tannery", "jeweller", "books", "magic", "brewery", "mill", "apothecary", "stables"],
      titles: { smithy: "Journeyman smith", carpenter: "Journeyman carpenter", textiles: "Journeyman tailor", tannery: "Journeyman tanner", jeweller: "Journeyman goldsmith", books: "Journeyman binder", magic: "Journeyman enchanter", brewery: "Journeyman brewer", mill: "Journeyman miller", apothecary: "Journeyman dispenser", stables: "Journeyman farrier" },
      traits: ["Travelled three towns for a better wage and came back", "Has a mastery piece half finished and a plan to leave", "Quietly does the apprentice's mistakes over", "Is saving for a shop of their own", "Carries their own tools wrapped in an oiled cloth"] },
    { id: "labourer", label: "Labourer", minSize: "small", max: 3, relativeChance: 0.25,
      trades: ["brewery", "provisions", "smithy", "carpenter", "textiles", "tannery", "mill", "quarry", "farm", "fishing", "carter", "stables", "inn", "tavern", "theatre", "mercenary", "bank", "books"],
      titles: { brewery: "Brewhouse hand", provisions: "Store hand", smithy: "Bellows hand", carpenter: "Yard hand", textiles: "Wool carder", tannery: "Pit hand", mill: "Sack hand", quarry: "Quarryman", farm: "Farmhand", fishing: "Deckhand", carter: "Bargehand", stables: "Yard hand", inn: "Odd-job hand", tavern: "Cellar hand", theatre: "Stagehand", mercenary: "Camp hand", bank: "Porter", books: "Press hand" },
      traits: ["Lifts twice what is asked and complains of neither", "Has a bad knee and a good memory", "Is paid on Fridays and spent by Saturday", "Whistles the one tune they know", "Can be bought for a hot meal", "Has been here longer than the owner"] },
    { id: "guard", label: "Guard", minSize: "medium", max: 2, relativeChance: 0.15,
      trades: ["bank", "jeweller", "pawnbroker", "carter", "quarry", "brewery", "magic", "inn", "tavern", "theatre", "books", "mill"],
      titles: { inn: "Doorman", tavern: "Doorman", theatre: "Doorkeeper", carter: "Yard guard", quarry: "Gate watch", books: "Night watch", mill: "Night watch", brewery: "Gate watch" },
      traits: ["Stands very still and sees everything", "Can be talked round with a good story", "Was once a soldier and will not say whose", "Knows the owner's habits better than the owner", "Naps standing up and denies it"] },
    { id: "messenger", label: "Errand runner", minSize: "small", young: true, relativeChance: 0.35,
      trades: ["bank", "carter", "books", "provisions", "apothecary", "healer", "inn", "tavern", "theatre", "magic", "pawnbroker", "textiles", "stables", "fishing", "brewery", "jeweller"],
      titles: { bank: "Courier", carter: "Message runner", books: "Copy boy", provisions: "Delivery boy", apothecary: "Delivery boy", healer: "Runner", inn: "Boots", tavern: "Potboy", theatre: "Call boy", magic: "Courier", pawnbroker: "Runner", textiles: "Pattern runner", stables: "Stable runner", fishing: "Catch runner", brewery: "Delivery boy", jeweller: "Runner" },
      traits: ["Knows every back alley and who lives in it", "Runs everywhere and arrives out of breath", "Is paid by three people and tells each a different story", "Reads the letters on the way and forgets nothing", "Knows a rumour before the owner does"] },
    { id: "sweeper", label: "Sweeper", minSize: "small", relativeChance: 0.3,
      trades: ["tavern", "inn", "provisions", "healer", "apothecary", "theatre", "books", "pawnbroker", "textiles", "jeweller"],
      titles: { theatre: "House cleaner", healer: "Ward cleaner", inn: "Cleaner", tavern: "Cleaner", textiles: "Floor sweeper" },
      traits: ["Hears everything and is thought to hear nothing", "Finds coins in the corners and hands in half", "Has strong views on the previous owner", "Knows which floorboards creak", "Has swept up things that were never explained"] },
    { id: "counter-hand", label: "Counter hand", minSize: "small", max: 2, relativeChance: 0.3,
      trades: ["provisions", "pawnbroker", "books", "jeweller", "apothecary", "textiles", "tannery", "stables", "magic"],
      titles: { provisions: "Shop hand", pawnbroker: "Counter hand", books: "Shop assistant", jeweller: "Shop assistant", apothecary: "Shop hand", textiles: "Draper's assistant", tannery: "Shop hand", stables: "Tack-room hand", magic: "Shop assistant" },
      traits: ["Smiles at everyone and means it for about half", "Can name any price without looking", "Hides a favourite item under the counter", "Never forgets a regular's order", "Gives short change only to people who are rude"] },
    { id: "carter", label: "Carter", minSize: "small", max: 2, relativeChance: 0.2,
      trades: ["carter", "mill", "brewery", "quarry", "farm", "provisions", "fishing", "tannery"],
      titles: { brewery: "Drayman", quarry: "Stone carter", farm: "Wagoner", fishing: "Fish carter", mill: "Meal carter", provisions: "Delivery carter", tannery: "Hide carter" },
      traits: ["Talks to the horses and trusts them more than people", "Knows every bad bridge from here to the coast", "Keeps a bottle under the seat for the cold", "Has a different story for each toll", "Sings badly and loudly on empty roads"] },
    { id: "groom", label: "Groom", minSize: "small", max: 3, relativeChance: 0.3,
      trades: ["stables", "inn", "carter", "mercenary", "farm"],
      titles: { inn: "Ostler", carter: "Horse handler", mercenary: "Horse handler", farm: "Stockman" },
      traits: ["Knows each horse by its footfall", "Smells of hay and is happy about it", "Sleeps in the loft with a dog called Duchess", "Can calm a horse with one hand and a hum", "Has a cure for every cough and trusts none of them"] },

    /* Food and lodging */
    { id: "publican", label: "Publican", minSize: "small", relativeChance: 0.1, trades: ["tavern", "inn"],
      titles: { inn: "Innkeeper" },
      traits: ["Warm until the price of a round is mentioned", "Never forgets a face or what it drank", "Keeps a cudgel under the bar and a smile over it", "Knows whose secret is whose and sells none", "Waters the wine only for the people who deserve it", "Believes the house is cursed and will not say how"] },
    { id: "cook", label: "Cook", minSize: "small", relativeChance: 0.3, trades: ["tavern", "inn", "mercenary"],
      titles: { mercenary: "Camp cook" },
      traits: ["Sings to the stew", "Has one dish that makes strangers weep", "Tastes everything three times and trusts nobody's palate", "Chases pigeons out of the kitchen with a ladle", "Has strong views on onions"] },
    { id: "server", label: "Server", minSize: "small", max: 2, relativeChance: 0.35, trades: ["tavern", "inn"],
      traits: ["Carries six mugs at once and has never dropped one", "Remembers every order without writing it", "Hears everything and repeats little", "Has a name for every regular, none of them kind", "Knows which table to avoid"] },
    { id: "scullion", label: "Scullion", minSize: "medium", max: 2, young: true, relativeChance: 0.4, trades: ["tavern", "inn", "mercenary"],
      titles: { mercenary: "Camp scullion" },
      traits: ["Has red hands and a quick temper", "Knows the cook's mood by the clatter", "Dreams of a better kitchen", "Has overheard more than anyone knows", "Hides a stray cat in the scullery"] },
    { id: "chambermaid", label: "Chambermaid", minSize: "small", max: 2, relativeChance: 0.3, trades: ["inn"],
      titles: { inn: "Chamber hand" },
      traits: ["Has seen every kind of guest and been surprised by a few", "Returns what matters and keeps what does not", "Reads the letters left on tables", "Counts the spoons twice", "Has a pocket of stray buttons and a story for each"] },
    { id: "cellarman", label: "Cellarman", minSize: "medium", relativeChance: 0.2, trades: ["tavern", "inn", "brewery"],
      titles: { brewery: "Cellar master" },
      traits: ["Taps a barrel by ear", "Hides a bottle in every cellar corner", "Fears the dark below and goes down whistling", "Knows which barrels are older than the label says", "Will lend the key to nobody"] },
    { id: "musician", label: "Musician", minSize: "medium", relativeChance: 0.2, trades: ["tavern", "inn", "theatre"],
      titles: { tavern: "Fiddler", inn: "Fiddler" },
      traits: ["Plays one tune beautifully and the rest adequately", "Is paid in ale and prefers it", "Writes songs about the regulars, unkindly", "Knows a song for every funeral and wedding", "Has an instrument worth more than the rest of the room"] },
    { id: "brewer", label: "Brewer", minSize: "small", relativeChance: 0.2, trades: ["brewery", "tavern"],
      titles: { brewery: "Master brewer", tavern: "House brewer" },
      traits: ["Tastes the mash before the day begins", "Swears the water is the secret and will not name the well", "Sours in the rain", "Has a recipe handed down and a better one hidden", "Argues with the maltster about everything"] },
    { id: "maltster", label: "Maltster", minSize: "medium", relativeChance: 0.2, trades: ["brewery", "mill"],
      traits: ["Turns the barley by hand for the feel of it", "Knows the grain by smell and the weather by the grain", "Keeps cats to deal with the mice and loves them", "Is rarely seen outside the malting floor", "Can tell a wet harvest by the first handful"] },
    { id: "distiller", label: "Distiller", minSize: "medium", relativeChance: 0.1, trades: ["brewery"],
      titles: { brewery: "Master distiller" },
      traits: ["Guards the still like a child", "Has lost an eyebrow and counts it a lesson", "Will not say what goes in the third cask", "Sniffs every visitor's coat", "Writes labels in a code only they use"] },
    { id: "cooper", label: "Cooper", minSize: "medium", relativeChance: 0.2, trades: ["brewery", "carpenter", "fishing", "provisions"],
      titles: { fishing: "Barrel maker", provisions: "Barrel maker" },
      traits: ["Taps every stave and listens", "Has a hammer older than their parent", "Can tell the oak by its smell", "Prides themselves on a barrel that never weeps", "Bets on how long a cask will last"] },
    { id: "taster", label: "Taster", minSize: "large", relativeChance: 0.2, trades: ["brewery"],
      titles: { brewery: "House taster" },
      traits: ["Has a famous nose and a famous thirst", "Takes notes in a shorthand nobody can read", "Was paid once to praise a rival and still feels guilty", "Is sensitive to smoke and quarrels", "Has a favourite cup nobody else may use"] },
    { id: "shopkeeper", label: "Shopkeeper", minSize: "small", relativeChance: 0.2, trades: ["provisions"],
      titles: { provisions: "Grocer" },
      traits: ["Weighs everything with a thumb on the scale, lightly", "Knows what everyone on the street ate last week", "Gives credit to the poor and interest to the rich", "Talks to the cat more than the customers", "Rearranges the shelves every morning"] },
    { id: "baker", label: "Baker", minSize: "small", relativeChance: 0.3, trades: ["provisions"],
      traits: ["Rises at three and is grumpy until noon", "Never sells day-old bread as fresh, and never gives it away either", "Has flour in every pocket and some in the soup", "Keeps a starter older than the shop", "Trades loaves for news"] },
    { id: "butcher", label: "Butcher", minSize: "medium", relativeChance: 0.3, trades: ["provisions"],
      traits: ["Whistles while cutting", "Can price a carcass with one look", "Gives the dogs the best scraps", "Knows which farmers cheat on weight", "Is the town's best source of gossip"] },
    { id: "dairy-hand", label: "Dairy hand", minSize: "medium", relativeChance: 0.35, trades: ["farm", "provisions"],
      titles: { provisions: "Cheesemonger" },
      traits: ["Smells of milk and is proud of it", "Has a name for every cow and a rank for each", "Is said to tell the weather by the cream", "Will not sell a poor cheese and eats it themselves", "Rises with the cows and sleeps with them"] },
    { id: "fishmonger", label: "Fishmonger", minSize: "small", relativeChance: 0.3, trades: ["fishing", "provisions"],
      traits: ["Has a voice that carries across the market", "Swears every fish was caught this morning", "Gives the cats the heads and the gulls the rest", "Knows every boat by its bow-wave", "Is hoarse by noon and cheerful by two"] },

    /* Crafts */
    { id: "smith", label: "Smith", minSize: "small", relativeChance: 0.25, trades: ["smithy", "stables", "mercenary", "carter", "quarry"],
      titles: { stables: "Farrier", mercenary: "Camp smith", carter: "Yard smith", quarry: "Tool smith" },
      traits: ["Hums hymns off-key over the anvil", "Tests every blade by listening to it", "Has burn scars and a story for each, none of them true", "Keeps a horseshoe over the door and another in a pocket", "Mends anything for a copper and nothing for a thank-you"] },
    { id: "armourer", label: "Armourer", minSize: "medium", relativeChance: 0.15, trades: ["smithy", "mercenary"],
      titles: { mercenary: "Company armourer" },
      traits: ["Fits armour to the wearer with a tape and a frown", "Has a name for every dent", "Can tell a coward by what they ask for", "Keeps a ledger of whose armour came back and whose did not", "Is more pious than the temple"] },
    { id: "locksmith", label: "Locksmith", minSize: "medium", relativeChance: 0.15, trades: ["smithy", "bank", "pawnbroker"],
      titles: { bank: "Strongbox maker" },
      traits: ["Cannot walk past a lock without trying it", "Keeps duplicate keys to nothing in particular", "Has an honest face and an expert's hands", "Never answers questions about who has bought what", "Sleeps with the window barred"] },
    { id: "toolmaker", label: "Toolmaker", minSize: "large", relativeChance: 0.2, trades: ["smithy", "quarry", "carpenter"],
      traits: ["Cannot use a tool they did not make", "Has a drawer of unfinished experiments", "Keeps a chisel nobody else may touch", "Disapproves of fashion in anything but handles", "Is happiest with a file in hand"] },
    { id: "carpenter", label: "Carpenter", minSize: "small", relativeChance: 0.25, trades: ["carpenter", "theatre", "mill", "carter", "farm"],
      titles: { carpenter: "Master carpenter", theatre: "Set carpenter", mill: "Millwright", carter: "Cartwright", farm: "Farm carpenter" },
      traits: ["Measures twice and talks once", "Has a pencil behind each ear and cannot find either", "Swears at warped timber like a fishwife", "Knows how old a tree is by touching it", "Keeps off-cuts for a rainy day"] },
    { id: "joiner", label: "Joiner", minSize: "medium", relativeChance: 0.2, trades: ["carpenter", "theatre", "inn"],
      titles: { theatre: "Prop maker", inn: "Handyman" },
      traits: ["Finishes every joint as if it would be judged", "Cannot bear a crooked line", "Whittles when thinking and leaves shavings everywhere", "Has made one perfect chair and will not sell it", "Collects old doors"] },
    { id: "sawyer", label: "Sawyer", minSize: "medium", max: 2, relativeChance: 0.25, trades: ["carpenter", "mill", "quarry"],
      titles: { quarry: "Stone sawyer" },
      traits: ["Can saw a plank to a hair without a mark", "Has one finger short and will not be asked", "Argues for the long grain", "Sings in time to the stroke", "Trusts a pit saw over a mill"] },
    { id: "wheelwright", label: "Wheelwright", minSize: "medium", relativeChance: 0.2, trades: ["carpenter", "carter", "stables"],
      titles: { stables: "Cartwright" },
      traits: ["Can hear a cracked rim from across a field", "Boasts that none of their wheels has come off", "Does not trust anything with fewer than four spokes", "Mends carts for people who did not ask", "Is lyrical about oak"] },
    { id: "boatwright", label: "Boatwright", minSize: "medium", relativeChance: 0.25, trades: ["carpenter", "fishing", "carter"],
      titles: { fishing: "Boat builder", carter: "Barge builder" },
      traits: ["Knows the shape of a hull the way others know a face", "Will not launch a boat on a Friday", "Names every boat after someone who left", "Has a pitch pot that never cools", "Mistrusts a straight line"] },
    { id: "mason", label: "Mason", minSize: "medium", max: 2, relativeChance: 0.25, trades: ["quarry", "carpenter"],
      titles: { quarry: "Stonemason", carpenter: "Stonemason" },
      traits: ["Taps the stone to hear its flaws", "Carves a tiny mark on every block", "Distrusts mortar and respects weight", "Has dust in the lungs and hope in the hands", "Refuses to build on the wrong side of a hill"] },
    { id: "tailor", label: "Tailor", minSize: "small", relativeChance: 0.3, trades: ["textiles"],
      traits: ["Pins a hem with eyes shut", "Can tell a person's trade from their coat", "Gossips with a mouthful of pins", "Is certain that nobody wears black properly", "Measures every visitor with a glance"] },
    { id: "weaver", label: "Weaver", minSize: "medium", max: 2, relativeChance: 0.3, trades: ["textiles"],
      traits: ["Knows a pattern by the beat of the loom", "Hums a different tune for every cloth", "Keeps a hidden thread of gold in each piece", "Can spot a flaw from the doorway", "Teaches the apprentices through riddles"] },
    { id: "dyer", label: "Dyer", minSize: "medium", relativeChance: 0.2, trades: ["textiles"],
      traits: ["Has blue arms to the elbow and does not mind", "Guards the madder recipe", "Is superstitious about the colour green", "Smells of alum and onion skins", "Wears grey, out of tact"] },
    { id: "spinner", label: "Spinner", minSize: "small", max: 2, relativeChance: 0.4, trades: ["textiles", "farm"],
      titles: { farm: "Wool spinner" },
      traits: ["Spins as they walk", "Has a distaff handed down three generations", "Judges everyone by the evenness of their thread", "Sings old spinning songs, mostly rude", "Works in the dark better than others in daylight"] },
    { id: "fuller", label: "Fuller", minSize: "medium", relativeChance: 0.2, trades: ["textiles", "mill"],
      traits: ["Stamps cloth with bare feet and is proud of it", "Has the cleanest feet in town", "Counts strokes aloud", "Can tell by a squeeze if the cloth is ready", "Has a quiet feud with the dyer"] },
    { id: "cutter", label: "Cutter", minSize: "medium", relativeChance: 0.2, trades: ["textiles", "tannery"],
      titles: { tannery: "Hide cutter" },
      traits: ["Measures a hundred times and cuts once", "Is never wrong and hates being asked", "Has shears nobody else may touch", "Hates waste more than lies", "Cuts cloth for the nobility and never forgives their tailors"] },
    { id: "draper", label: "Draper", minSize: "large", relativeChance: 0.1, trades: ["textiles"],
      traits: ["Sells cloth by the feel and not the price", "Buys from three countries and owes loyalty to none", "Can tell a counterfeit silk by the sound", "Keeps a hidden sample of the best cloth", "Wears one good coat for every season"] },
    { id: "tanner", label: "Tanner", minSize: "small", relativeChance: 0.25, trades: ["tannery"],
      traits: ["Has lost their sense of smell and boasts of it", "Believes the pits are alive", "Never wears a good coat", "Grumbles about the neighbours downstream", "Can name the animal from the grain of the leather"] },
    { id: "currier", label: "Currier", minSize: "medium", relativeChance: 0.2, trades: ["tannery"],
      traits: ["Works the leather soft with a patience that is almost holy", "Can tell the age of a hide by its feel", "Oils everything, including the door hinges", "Keeps a stack of especially good hides out of sight", "Argues the tanner is wrong about oak bark"] },
    { id: "cobbler", label: "Cobbler", minSize: "medium", relativeChance: 0.3, trades: ["tannery"],
      titles: { tannery: "Cobbler and bootmaker" },
      traits: ["Reads a stranger's character from their soles", "Hums while hammering", "Will mend a shoe twice and refuse a third time", "Has a last for every well-known foot in town", "Wears the worst shoes in the shop"] },
    { id: "saddler", label: "Saddler", minSize: "medium", relativeChance: 0.2, trades: ["stables", "tannery", "mercenary"],
      titles: { mercenary: "Harness maker" },
      traits: ["Fits a saddle to horse and rider as one", "Can tell a bad rider by the wear on the girth", "Distrusts any horse that is too well behaved", "Has one stirrup they will never sell", "Is superstitious about brass buckles"] },
    { id: "goldsmith", label: "Goldsmith", minSize: "small", relativeChance: 0.2, trades: ["jeweller"],
      traits: ["Weighs everything twice, including promises", "Never takes off a loupe, even at dinner", "Remembers every piece ever made and who wore it", "Is nervous around anyone with sticky fingers", "Has a safe so well hidden it has been forgotten once"] },
    { id: "gem-cutter", label: "Gem cutter", minSize: "medium", relativeChance: 0.15, trades: ["jeweller", "quarry"],
      traits: ["Hates a flaw more than a thief", "Has steady hands and a nervous voice", "Collects stones that look like eyes", "Is superstitious about opals", "Works only by north light"] },
    { id: "engraver", label: "Engraver", minSize: "medium", relativeChance: 0.15, trades: ["jeweller", "books", "bank"],
      titles: { books: "Plate engraver", bank: "Seal cutter" },
      traits: ["Cuts a line so fine it can be read only with a lens", "Never signs anything", "Can forge a seal and sleeps badly because of it", "Works through the night when the light is kind", "Has a steady hand and a secret tremor"] },
    { id: "assayer", label: "Assayer", minSize: "medium", relativeChance: 0.1, trades: ["jeweller", "bank", "pawnbroker", "quarry"],
      titles: { pawnbroker: "Valuer", quarry: "Ore assayer" },
      traits: ["Bites a coin and gives away nothing", "Trusts the acid and nothing else", "Keeps a case of fakes for teaching", "Refuses to be hurried", "Was once fooled, once, and never again"] },

    /* Raw goods */
    { id: "miller", label: "Miller", minSize: "small", relativeChance: 0.3, trades: ["mill"],
      traits: ["Is dusted white from hat to boot", "Says the wheel talks and tells them who is cheating", "Takes a toll of the grain and a toll of the talk", "Is much too fond of the weight of a thumb", "Has a child who runs the sluice and the books"] },
    { id: "millwright", label: "Millwright", minSize: "medium", relativeChance: 0.2, trades: ["mill", "quarry"],
      titles: { quarry: "Engine wright" },
      traits: ["Listens to the wheel like a doctor listens to a chest", "Has oil under every nail", "Can fix anything with a mallet and a curse", "Has measured the stream at every season", "Does not trust a bridge they did not build"] },
    { id: "grain-factor", label: "Grain factor", minSize: "large", relativeChance: 0.1, trades: ["mill"],
      traits: ["Buys the harvest before it is sown", "Knows the price in the capital before the capital does", "Is loved by no farmer and needed by every one", "Never carries a sack, only a tally stick", "Keeps three sets of weights"] },
    { id: "dam-keeper", label: "Dam keeper", minSize: "medium", relativeChance: 0.2, trades: ["mill", "carter"],
      titles: { carter: "Lock keeper" },
      traits: ["Knows the river's mood before the rain does", "Sleeps lightly and wakes at a changed sound", "Keeps a ledger of every pike", "Opens the gate for payment, and sometimes for pity", "Has a very old dog that watches the water"] },
    { id: "quarrymaster", label: "Quarrymaster", minSize: "small", relativeChance: 0.2, trades: ["quarry"],
      traits: ["Reads a rock face the way others read a letter", "Has never lost a worker and counts them each morning", "Can tell the weather by the way the dust rises", "Is sure the hill has a temper", "Dislikes anyone who asks about the old tunnels"] },
    { id: "stone-carver", label: "Stone carver", minSize: "medium", relativeChance: 0.2, trades: ["quarry"],
      traits: ["Carves faces into every project, hidden", "Is far better at gargoyles than at saints", "Talks to the stone as it comes away", "Signs every piece with a tiny beetle", "Hates being rushed more than being underpaid"] },
    { id: "miner", label: "Miner", minSize: "small", max: 3, relativeChance: 0.25, trades: ["quarry"],
      titles: { quarry: "Pitman" },
      traits: ["Has never liked the dark and works in it anyway", "Carries a charm against falling rock", "Hears the mountain breathing", "Knows the old shafts and fears them", "Never works the seam alone"] },
    { id: "surveyor", label: "Surveyor", minSize: "large", relativeChance: 0.1, trades: ["quarry", "farm", "carpenter"],
      titles: { farm: "Land surveyor" },
      traits: ["Pegs out a line twice and still doubts it", "Never trusts a boundary that is only a hedge", "Is known to disagree with the neighbours' deeds", "Counts paces in a whisper", "Is paid by whichever party is nearer"] },
    { id: "smelter", label: "Smelter", minSize: "large", relativeChance: 0.2, trades: ["quarry", "smithy"],
      traits: ["Reads the colour of the flame like scripture", "Is half deaf from the bellows", "Sells the slag to anyone who asks", "Wears a scarf in the hottest weather", "Never lets anyone near the tap"] },
    { id: "farmer", label: "Farmer", minSize: "small", relativeChance: 0.35, trades: ["farm"],
      traits: ["Keeps a tally of every dry spell since a grandparent's day", "Knows the weather in a knee", "Counts the sheep twice and the neighbours thrice", "Does not trust a tax or a taxman", "Has never left the valley and is wary of those who have"] },
    { id: "landholder", label: "Landholder", minSize: "large", relativeChance: 0.3, trades: ["farm"],
      traits: ["Inspects the hedges instead of the people", "Has a title older than the roof", "Sends a gift to the temple every harvest and a bill to the tenants", "Remembers every tenant's grandparents", "Never allows the east field to be sold"] },
    { id: "steward", label: "Steward", minSize: "large", relativeChance: 0.1, trades: ["farm"],
      traits: ["Runs the estate as if it were their own and sometimes does", "Knows who is behind with the rent and who is about to be", "Walks the boundaries on the first of each month", "Has a drawer of seals", "Is thanked by none and thanked in the will by one"] },
    { id: "shepherd", label: "Shepherd", minSize: "small", max: 2, relativeChance: 0.3, trades: ["farm"],
      traits: ["Has a dog that is smarter than most of the household", "Names every ewe and remembers each lamb", "Talks to the wind and expects an answer", "Knows every wolf track on the hill", "Carries a crook cut by a late parent"] },
    { id: "ploughman", label: "Ploughman", minSize: "small", max: 2, relativeChance: 0.3, trades: ["farm"],
      traits: ["Draws a furrow as straight as a rule", "Speaks only to the oxen", "Counts the stones turned up and reports each", "Prefers the dawn to company", "Will plough on a holy day if the frost allows"] },
    { id: "beekeeper", label: "Beekeeper", minSize: "medium", relativeChance: 0.3, trades: ["farm", "apothecary"],
      titles: { apothecary: "Honey and wax seller" },
      traits: ["Tells the bees every family secret", "Is certain the bees know when someone is lying", "Keeps a skep with a name on it", "Sells honey that tastes of each field it came from", "Is gentler than anyone in the district"] },
    { id: "fisher", label: "Fisher", minSize: "small", relativeChance: 0.3, trades: ["fishing"],
      titles: { fishing: "Skipper" },
      traits: ["Is afraid of nothing at sea and everything ashore", "Never whistles on the boat", "Has lost a sibling to the water and speaks of them often", "Can find the shoals in the dark", "Tells a bigger story each time and a smaller catch"] },
    { id: "net-mender", label: "Net mender", minSize: "medium", max: 2, relativeChance: 0.4, trades: ["fishing", "textiles"],
      titles: { textiles: "Net maker" },
      traits: ["Works faster than the eye can follow", "Has a rhyme to count the meshes", "Has the oldest hands on the dock", "Believes a net is only as lucky as its maker", "Tangles on purpose when annoyed"] },
    { id: "smoker", label: "Fish smoker", minSize: "medium", relativeChance: 0.3, trades: ["fishing", "provisions"],
      titles: { fishing: "Smokehouse master", provisions: "Smokehouse hand" },
      traits: ["Smells of oak smoke and is delighted by it", "Argues that herring is better than salmon", "Does not allow anyone to open the door early", "Has one smoked fish they refuse to sell", "Never eats what they cure"] },
    { id: "salter", label: "Salter", minSize: "large", relativeChance: 0.2, trades: ["fishing", "provisions"],
      traits: ["Knows exactly how much salt a cod can bear", "Has a mark in every barrel", "Distrusts fresh fish", "Believes salt keeps the world from rotting", "Has sore hands and a calm nature"] },
    { id: "harbour-pilot", label: "Harbour pilot", minSize: "large", relativeChance: 0.1, trades: ["fishing", "carter"],
      titles: { carter: "River pilot" },
      traits: ["Knows every sandbar by its moods", "Has brought a thousand boats in and lost one", "Never takes a new route on a spring tide", "Gives advice nobody asks for and everyone needs", "Is allergic to haste"] },

    /* Healing, medicine and animals */
    { id: "barber-surgeon", label: "Barber-surgeon", minSize: "small", relativeChance: 0.2, trades: ["healer"],
      traits: ["Hums to the patient and sings to the corpse", "Boils everything, and no one knows why it helps", "Keeps a skull on the shelf and a cat on the skull", "Is gentle with children and brutal with fools", "Is paid in eggs as often as coin"] },
    { id: "barber", label: "Barber", minSize: "medium", relativeChance: 0.3, trades: ["healer"],
      traits: ["Knows everyone's gossip by the neck", "Talks too much and listens more", "Hates beards, in principle", "Has a chair nobody else may sit in", "Knows what the mayor looked like before the wig"] },
    { id: "midwife", label: "Midwife", minSize: "medium", relativeChance: 0.3, trades: ["healer"],
      traits: ["Has delivered half the town and remembers all of them", "Knows every family's secrets and none of them is told", "Carries a blessed knot in a pocket", "Believes babies come on the tide", "Is more respected than the priest and knows it"] },
    { id: "bonesetter", label: "Bonesetter", minSize: "medium", relativeChance: 0.3, trades: ["healer"],
      traits: ["Has hands that can feel a break through a coat", "Was a wrestler once, and it shows", "Tells terrible jokes while pulling a bone back", "Has a rule about not setting on a full moon", "Is always followed by a nervous apprentice"] },
    { id: "herbalist", label: "Herbalist", minSize: "medium", relativeChance: 0.3, trades: ["healer", "apothecary", "magic"],
      titles: { magic: "Hedge herbalist" },
      traits: ["Names every plant with a rhyme", "Knows a cure for any ailment and a poison for any rival", "Dries the herbs in the rafters and will not let anyone touch them", "Is wary of lilies for reasons nobody asks", "Insists on being paid after the cure"] },
    { id: "physician", label: "Physician", minSize: "large", relativeChance: 0.1, trades: ["healer", "apothecary", "mercenary"],
      titles: { mercenary: "Company surgeon" },
      traits: ["Has read more books than the town has", "Speaks in Latin when frightened", "Charges the rich and treats the poor, quietly", "Washes hands more than strictly seemly", "Believes in bleeding, and does not like to be asked"] },
    { id: "nurse", label: "Nurse", minSize: "medium", max: 2, relativeChance: 0.35, trades: ["healer"],
      traits: ["Never sits down and never complains of it", "Can tell a fever from the sound of a cough", "Gently lies about the prognosis, and is usually right", "Sings an old hymn to anyone who cannot sleep", "Keeps every thank-you note in a box"] },
    { id: "chaplain", label: "Chaplain", minSize: "large", relativeChance: 0.05, trades: ["healer", "mercenary"],
      titles: { mercenary: "Company chaplain" },
      traits: ["Hears more confessions than a priest and tells fewer", "Is better at listening than at preaching", "Prays for both sides at every battle", "Is fond of the cook and the cook knows it", "Has been to war and has opinions about it"] },
    { id: "apothecary", label: "Apothecary", minSize: "small", relativeChance: 0.2, trades: ["apothecary"],
      traits: ["Labels every jar twice, in two hands", "Will not discuss what is in the blue bottle", "Never makes a promise about a cure", "Is more afraid of a mistake than of a customer", "Has one jar kept locked and does not say why"] },
    { id: "alchemist", label: "Alchemist", minSize: "medium", relativeChance: 0.1, trades: ["apothecary", "magic"],
      traits: ["Has singed eyebrows and a calm voice", "Believes lead can be made to behave with enough patience", "Takes notes in a cipher that changes weekly", "Has a cabinet of failures and loves them", "Is not allowed to cook anymore"] },
    { id: "dispenser", label: "Dispenser", minSize: "medium", relativeChance: 0.3, trades: ["apothecary"],
      traits: ["Reads every prescription as if it were poetry", "Never sells a poison without a long look", "Has never mixed up a bottle and often dreams they have", "Writes the label before the tincture", "Weighs a pinch as carefully as a pound"] },
    { id: "herb-gatherer", label: "Herb gatherer", minSize: "small", relativeChance: 0.4, trades: ["apothecary", "healer"],
      traits: ["Knows every hedge and every ditch for miles", "Is out before dawn and back before the dew dries", "Sells to three shops and tells each it is the only", "Is stung by every nettle and thanks it", "Has stories about the plants that are not good for you"] },
    { id: "glassblower", label: "Glassblower", minSize: "large", relativeChance: 0.15, trades: ["apothecary", "magic"],
      traits: ["Has a perfect breath and a shaky hand", "Never makes the same bottle twice", "Sells their flawed ones for pennies", "Is not fond of cold draughts", "Has a plate of melted glass they call a masterpiece"] },
    { id: "stable-master", label: "Stable master", minSize: "small", relativeChance: 0.25, trades: ["stables"],
      traits: ["Knows a horse's temper before it is led out", "Keeps a ledger of every horse's parentage", "Has been kicked by every horse in the county", "Refuses to sell to an unkind buyer", "Swears the best horse is always the grey one"] },
    { id: "horse-trainer", label: "Horse trainer", minSize: "medium", relativeChance: 0.2, trades: ["stables", "mercenary"],
      titles: { mercenary: "Master of horse" },
      traits: ["Whispers to horses and hears things back", "Has a limp from a horse they still love", "Is calm with animals and wary of people", "Is less patient with owners than with colts", "Keeps a silver bell that quiets the wildest"] },
    { id: "horse-dealer", label: "Horse dealer", minSize: "medium", relativeChance: 0.1, trades: ["stables"],
      traits: ["Will praise a nag until it sounds like a champion", "Looks in the mouth first and the purse second", "Has a dozen cousins who just happen to sell horses", "Always has a better horse in the yard behind", "Lies charmingly and never about teeth"] },
    { id: "riding-master", label: "Riding master", minSize: "large", relativeChance: 0.15, trades: ["stables"],
      traits: ["Sits a horse so well it looks like standing", "Has taught three generations to fall off correctly", "Shouts a lot and means a little", "Believes every lord rides worse than they say", "Has a favourite pupil and will not name them"] },
    { id: "coachman", label: "Coachman", minSize: "medium", relativeChance: 0.2, trades: ["stables", "carter", "inn"],
      traits: ["Has a horn and uses it too often", "Drives like the road owes them money", "Knows every inn and what is wrong with it", "Has a story about a highwayman, and it changes", "Is on first-name terms with every toll-keeper"] },

    /* Carting and shipping */
    { id: "yard-master", label: "Yard master", minSize: "medium", relativeChance: 0.15, trades: ["carter"],
      traits: ["Counts barrels under their breath", "Knows which cart will break and when", "Can tell a load is a stone light by the sound of the axle", "Sleeps in the yard office and owns no other bed", "Is more feared than the owner"] },
    { id: "head-carter", label: "Head carter", minSize: "medium", relativeChance: 0.25, trades: ["carter"],
      traits: ["Knows every bad bridge from here to the next county", "Is respected by horses and drovers alike", "Settles quarrels with a look", "Likes a straight road and distrusts a short cut", "Keeps a lucky nail in the cart"] },
    { id: "barge-captain", label: "Barge captain", minSize: "medium", max: 2, relativeChance: 0.25, trades: ["carter", "fishing"],
      titles: { fishing: "Boat captain" },
      traits: ["Is superstitious about red sails", "Has a dog that steers better than the crew", "Knows the river's moods by the smell", "Dislikes bridges and says they are low on purpose", "Keeps the tiller carved with a tally of trips"] },
    { id: "factor", label: "Factor", minSize: "large", relativeChance: 0.1, trades: ["carter", "bank", "mill"],
      titles: { carter: "Factor at the coast", bank: "Foreign factor", mill: "Grain agent" },
      traits: ["Speaks four harbour tongues, badly", "Knows the price of salt in six ports", "Never writes down the real figure", "Has a contract for everything and a loophole for each", "Disappears around inspections"] },
    { id: "warehouse-keeper", label: "Warehouse keeper", minSize: "large", relativeChance: 0.2, trades: ["carter", "mill", "brewery", "provisions"],
      titles: { mill: "Granary keeper", brewery: "Store keeper", provisions: "Store keeper" },
      traits: ["Knows what is in every crate without a list", "Has a cat for every corner", "Seals every door with their own mark", "Counts twice and trusts neither count", "Is slow to open and slower to close"] },
    { id: "insurers-man", label: "Insurer's man", minSize: "large", relativeChance: 0.05, trades: ["carter", "fishing", "bank"],
      titles: { fishing: "Underwriter's man", bank: "Underwriter" },
      traits: ["Bets on the barges they insure", "Reads the weather like a ledger", "Is never wrong about a shipwreck", "Is hated by captains and begged by owners", "Drinks only when the books balance"] },
    { id: "drover", label: "Drover", minSize: "medium", max: 2, relativeChance: 0.25, trades: ["carter", "farm", "provisions"],
      titles: { provisions: "Cattle drover" },
      traits: ["Whistles to a herd and never to a person", "Has walked every road in three counties", "Carries a staff with a name", "Never loses a beast, or admits to it", "Is fond of cattle and wary of dealers"] },
    { id: "porter", label: "Porter", minSize: "small", max: 2, relativeChance: 0.3, trades: ["carter", "inn", "bank", "mercenary", "books"],
      titles: { carter: "Dock porter", bank: "Strongroom porter", mercenary: "Baggage porter", books: "Book porter" },
      traits: ["Carries twice what looks possible", "Has a bad back and a good heart", "Knows which crate is not what it says", "Never drops anything, once", "Is surprisingly learned on the subject of knots"] },
    { id: "ferryman", label: "Ferryman", minSize: "small", relativeChance: 0.3, trades: ["carter", "fishing"],
      traits: ["Takes a coin from the living and a story from the dead", "Never rushes a crossing", "Is cheerfully rude to nobles", "Knows who crossed the river last night and why", "Has a bell on a rope and a rhyme for it"] },

    /* Money, books and curios */
    { id: "moneylender", label: "Moneylender", minSize: "small", relativeChance: 0.15, trades: ["bank"],
      traits: ["Smiles at the late and winks at the early", "Writes every loan twice, once true", "Is gentle with the poor and brutal to the proud", "Remembers every debt of three generations", "Knows exactly what everyone in town owns"] },
    { id: "teller", label: "Teller", minSize: "medium", max: 2, relativeChance: 0.25, trades: ["bank"],
      traits: ["Counts coins faster than they can be seen", "Remembers every customer's face and balance", "Glances at the door at every sound", "Can smell a clipped coin", "Is too polite to be trusted"] },
    { id: "debt-collector", label: "Debt collector", minSize: "medium", relativeChance: 0.1, trades: ["bank", "pawnbroker"],
      titles: { bank: "Collector", pawnbroker: "Collector" },
      traits: ["Is oddly polite and never raises a hand", "Knows where every debtor sleeps", "Visits at dinner and leaves hungry", "Writes a letter before a visit and a different one after", "Is rumoured to have forgiven a debt once"] },
    { id: "notary", label: "Notary", minSize: "large", relativeChance: 0.1, trades: ["bank", "books", "carter"],
      titles: { bank: "House notary" },
      traits: ["Reads a contract like a sworn enemy", "Has a seal nobody has seen unwaxed", "Knows what is in every will in town", "Insists on a pen of their own choosing", "Has never been seen to hurry"] },
    { id: "vault-keeper", label: "Vault keeper", minSize: "large", relativeChance: 0.1, trades: ["bank", "jeweller", "pawnbroker"],
      titles: { bank: "Strongroom keeper", pawnbroker: "Strongroom keeper" },
      traits: ["Has a ring of keys and a ring of rumours", "Never lets a visitor in the vault alone, even the owner", "Dreams of the floor giving way", "Is more afraid of fire than of thieves", "Has memorised every combination and written none down"] },
    { id: "bookseller", label: "Bookseller", minSize: "small", relativeChance: 0.2, trades: ["books"],
      traits: ["Cannot sell a book they have not read", "Hands over a book as if it were a baby", "Lets a customer read for hours", "Has a rare volume at the back, not for sale", "Knows what the baron reads and says nothing"] },
    { id: "scribe", label: "Scribe", minSize: "medium", max: 2, relativeChance: 0.2, trades: ["books", "bank", "mercenary", "magic", "theatre"],
      titles: { bank: "Scrivener", mercenary: "Company scribe", magic: "Spell scribe", theatre: "Playbook copyist" },
      traits: ["Has the neatest hand in three counties and the worst temper", "Copies a page without reading it, on purpose", "Always leaves a tiny flourish in the margin", "Knows more than they are paid to", "Hums while writing and goes quiet at a name"] },
    { id: "illuminator", label: "Illuminator", minSize: "medium", relativeChance: 0.15, trades: ["books", "magic"],
      titles: { magic: "Sigil painter" },
      traits: ["Paints in gold leaf with a held breath", "Hides a tiny self-portrait in every initial", "Refuses to work in a draught", "Mixes colours that never quite dry", "Never finishes on time and always finishes beautifully"] },
    { id: "binder", label: "Binder", minSize: "medium", relativeChance: 0.25, trades: ["books", "tannery"],
      titles: { books: "Bookbinder", tannery: "Bookbinder" },
      traits: ["Folds paper like a priest folds hands", "Has glue under every nail", "Hates a book left open on its face", "Is gentler with a spine than with a person", "Keeps a clamp older than the shop"] },
    { id: "mapmaker", label: "Mapmaker", minSize: "medium", relativeChance: 0.1, trades: ["books", "carter"],
      titles: { carter: "Route mapper" },
      traits: ["Draws rivers that are more beautiful than true", "Has been to half the places on the map and lied about the rest", "Leaves a deliberate error to catch copyists", "Hates a blank space", "Keeps a chart of a place that is not quite known"] },
    { id: "papermaker", label: "Papermaker", minSize: "large", relativeChance: 0.2, trades: ["books", "mill"],
      traits: ["Collects rags from three counties", "Is never without damp hands", "Counts sheets by feel", "Will not make paper in thunder", "Is oddly poetic about linen"] },
    { id: "translator", label: "Translator", minSize: "large", relativeChance: 0.1, trades: ["books", "bank", "carter", "mercenary"],
      titles: { bank: "Interpreter", carter: "Interpreter", mercenary: "Interpreter" },
      traits: ["Hears the pause before the lie in any tongue", "Never translates a joke, only its meaning", "Dreams in three languages and swears in all", "Sells silence at a higher rate than speech", "Has a lost accent they cannot place"] },
    { id: "pawnbroker", label: "Pawnbroker", minSize: "small", relativeChance: 0.1, trades: ["pawnbroker"],
      traits: ["Knows the value of everything and the cost of nothing", "Never asks where a thing came from, only when", "Keeps a drawer of unredeemed wedding rings", "Gives a fair price for grief and a lower one for pride", "Is more sentimental than they appear"] },
    { id: "appraiser", label: "Appraiser", minSize: "medium", relativeChance: 0.1, trades: ["pawnbroker", "bank", "magic"],
      titles: { magic: "Identifier" },
      traits: ["Can price a ring with one look and a lie with less", "Wears gloves, even at supper", "Does not put a price on a keepsake aloud", "Has a private shelf of things they could not bear to value", "Is more suspicious of generosity than of greed"] },
    { id: "fence", label: "Quiet buyer", minSize: "medium", relativeChance: 0.1, trades: ["pawnbroker"],
      traits: ["Is always out when the watch calls", "Pays in small coin and large silence", "Has a back door that opens onto three streets", "Never remembers a name", "Has been arrested twice and never convicted"] },
    { id: "curator", label: "Curator", minSize: "large", relativeChance: 0.1, trades: ["pawnbroker", "magic", "books"],
      titles: { pawnbroker: "Keeper of curios", books: "Keeper of the rare shelf" },
      traits: ["Knows the story behind every object and half are true", "Handles a relic as if it could bite", "Is secretly afraid of a certain cupboard", "Rearranges the shelves when no one is looking", "Is delighted by broken things"] },

    /* The stage */
    { id: "troupe-master", label: "Troupe master", minSize: "small", relativeChance: 0.2, trades: ["theatre"],
      traits: ["Is always on stage, even at breakfast", "Has a speech for every occasion and a debt for each", "Believes every play should end with a feast", "Is superstitious about whistling and green", "Pays the cast late and thanks them early"] },
    { id: "actor", label: "Actor", minSize: "small", max: 3, relativeChance: 0.25, trades: ["theatre"],
      titles: { theatre: "Player" },
      traits: ["Cannot enter a room quietly", "Speaks in blank verse when drunk", "Has played the king and has the cloak to prove it", "Forgets lines and invents better ones", "Cries on cue and on no cue"] },
    { id: "playwright", label: "Playwright", minSize: "medium", relativeChance: 0.1, trades: ["theatre"],
      traits: ["Writes at night and sleeps through rehearsal", "Steals a line from every overheard quarrel", "Cannot end a play and kills someone to solve it", "Hides an unfinished play in every drawer", "Leaves every manuscript ink-spattered"] },
    { id: "costumer", label: "Costumer", minSize: "medium", relativeChance: 0.3, trades: ["theatre", "textiles"],
      titles: { textiles: "Costume maker" },
      traits: ["Can turn a curtain into a king's robe", "Pins a hem on a moving actor", "Keeps every old costume for a role that may come", "Knows who has lost weight and who has found it", "Stitches a tiny charm in each hem"] },
    { id: "prompter", label: "Prompter", minSize: "large", relativeChance: 0.2, trades: ["theatre"],
      traits: ["Knows every play word for word and every actor's weakness", "Is invisible and indispensable", "Never forgives a cut", "Has a stool in the wings and a cough in the pit", "Is unmoved by applause"] },
    { id: "acrobat", label: "Acrobat", minSize: "small", max: 2, relativeChance: 0.35, trades: ["theatre"],
      titles: { theatre: "Tumbler" },
      traits: ["Is happiest upside down", "Does not trust the floor", "Has a past that includes a fair and a fall", "Laughs when scared", "Is superstitious about the left shoe"] },
    { id: "scene-painter", label: "Scene painter", minSize: "large", relativeChance: 0.2, trades: ["theatre", "books"],
      titles: { books: "Sign painter" },
      traits: ["Paints a castle in an afternoon and a face in a week", "Has paint behind every ear", "Is secretly better than the director thinks", "Leaves a tiny hidden joke in each backdrop", "Talks to the canvas like an old rival"] },
    { id: "storyteller", label: "Storyteller", minSize: "medium", relativeChance: 0.2, trades: ["theatre", "inn", "tavern"],
      traits: ["Has never told the same tale the same way twice", "Charges extra for an ending", "Knows a legend for every hill", "Swears to every word of it and believes little", "Keeps one story unfinished, on purpose"] },

    /* Sellswords */
    { id: "captain", label: "Captain", minSize: "medium", relativeChance: 0.1, trades: ["mercenary"],
      traits: ["Keeps a rule: the pay comes before the oath", "Remembers every soldier who has died on their order", "Never fights a battle they cannot afford", "Stands at the back of a line so as to see it", "Has a letter they will not open"] },
    { id: "marshal", label: "Lord marshal", minSize: "large", relativeChance: 0.1, trades: ["mercenary"],
      traits: ["Has a bigger reputation than company and knows it", "Prefers a negotiated peace and is paid for a war", "Is on first-name terms with three banks", "Gives a speech before every battle and never the same one", "Is rumoured to have a title they do not use"] },
    { id: "sergeant", label: "Sergeant", minSize: "medium", max: 2, relativeChance: 0.15, trades: ["mercenary"],
      traits: ["Shouts when quiet would do and goes quiet when a shout would", "Is feared by recruits and quoted by veterans", "Hates a gap in the line more than the enemy", "Has opinions about marching songs", "Is shy about being praised"] },
    { id: "quartermaster", label: "Quartermaster", minSize: "large", relativeChance: 0.2, trades: ["mercenary"],
      traits: ["Counts every boot and every biscuit", "Knows exactly who has not been paid", "Hoards a barrel of something good for the right occasion", "Has a keen mistrust of suppliers", "Is the most popular person in camp, except at pay time"] },
    { id: "scout", label: "Scout", minSize: "medium", max: 2, relativeChance: 0.2, trades: ["mercenary"],
      traits: ["Walks lighter than a rumour", "Can read a trail three days old", "Is not at ease in a crowd", "Prefers a ditch to a bed", "Carries a very small knife and a very large map"] },
    { id: "sellsword", label: "Sellsword", minSize: "medium", max: 3, relativeChance: 0.2, trades: ["mercenary"],
      traits: ["Has fought for three flags and loved none", "Has a prayer for each weapon", "Writes letters home and never sends them", "Collects small coins from every country", "Is surprisingly kind to dogs"] },
    { id: "standard-bearer", label: "Standard bearer", minSize: "large", relativeChance: 0.2, trades: ["mercenary"],
      traits: ["Has never let the banner touch the ground", "Is proud of the colours and fond of the stains", "Believes the banner has a will", "Is young for the post and old for the job", "Does not speak before a march"] },
    { id: "recruiter", label: "Recruiter", minSize: "medium", relativeChance: 0.1, trades: ["mercenary"],
      traits: ["Promises a bounty and delivers a pot of stew", "Knows who has just lost a farm", "Is generous with ale and strict with contracts", "Always arrives on market day", "Has never been refused a second drink"] },
    { id: "paymaster", label: "Paymaster", minSize: "large", relativeChance: 0.1, trades: ["mercenary", "bank"],
      traits: ["Has the most dangerous job in camp and the most polite manner", "Pays on the day and never a minute early", "Has a strongbox with a story", "Is widely thanked and silently resented", "Sleeps on the box"] },

    /* Magic */
    { id: "enchanter", label: "Enchanter", minSize: "small", relativeChance: 0.1, trades: ["magic"],
      traits: ["Charges by the hour and by the miracle", "Never works on the new moon", "Speaks to doorways before opening them", "Hates being asked how it works", "Is more careful with a spell than with a person"] },
    { id: "rune-carver", label: "Rune carver", minSize: "medium", relativeChance: 0.1, trades: ["magic", "smithy"],
      titles: { smithy: "Rune smith" },
      traits: ["Carves the same line each morning to keep it sharp", "Never leaves a rune half done", "Has a scar that glows in the rain", "Refuses to carve a name", "Keeps a bowl of fine ash"] },
    { id: "warder", label: "Ward setter", minSize: "large", relativeChance: 0.1, trades: ["magic", "bank"],
      traits: ["Walks a room three times before saying anything", "Leaves a tiny knot on every threshold", "Whispers to windows", "Won't tell where the ward is weak", "Is much better at keeping things out than in"] },
    { id: "diviner", label: "Diviner", minSize: "medium", relativeChance: 0.1, trades: ["magic", "theatre"],
      titles: { theatre: "Fortune teller" },
      traits: ["Reads the sea in a bowl of water", "Never says what is seen, only what is wise", "Has been wrong about the weather and right about everything else", "Hates a mirror in a dark room", "Eats the same breakfast every day, for a reason"] },
    { id: "reagent-buyer", label: "Reagent buyer", minSize: "large", relativeChance: 0.1, trades: ["magic", "apothecary"],
      traits: ["Knows which supplier waters the powders", "Will not buy anything that is too cheap", "Haggles in six languages and a few unrecorded ones", "Can tell dragon bone from horse by taste", "Keeps a locked box of things from far away"] }
  ];

  /* ── Trades ──
     id, label, group, noun   what the page shows, and how a line calls it
     sizes                    the sizes it comes in
     headcount                {size: [lowest, highest]}: owner, manager and key people
     runBy                    {size: job id}: who runs it at that size
     requires                 {size: [job ids]}: jobs it must have, besides who runs it
     needs                    where it can be, any one of: river, coast, hills, water
     namePatterns             [{p, sizes?}]; {given} {given's} {surname} are the ROLLED
                              owner's, {place} is where it is, other {words} come from slotWords
     does                     what it makes, sells or does; {words} come from slotWords,
                              and {river} {coast} {hills} {water} {town} from the location.
                              A line that needs a place the roll does not have is skipped.
                              A word with a number ({dish2}) is a second pick from the same list.
     slotWords                the trade's own words
     magic                    true on the one trade that is switched off for low-magic games */
  var TRADES = [
    { id: "tavern", label: "Tavern & eatery", group: "Food and lodging", noun: "tavern",
      sizes: ["small", "medium"], headcount: { small: [2, 2], medium: [4, 5] },
      runBy: { small: "publican", medium: "publican" },
      requires: { small: ["server"], medium: ["manager", "cook"] }, needs: [],
      namePatterns: [{ p: "The {sign}" }, { p: "The {sign} {kind}" }, { p: "{given's} {kind}" }, { p: "{given's} Kitchen" }, { p: "The {place} {kind}", sizes: ["medium"] }],
      does: ["Hot meals and cold ale, and a table by the fire for anyone who pays.", "Serves {dish} and {dish2}, with {drink} to wash them down.", "Known up and down the street for its {dish}; the {drink} is only fair.", "A lively taproom: {dish} at noon, and {drink} until the bell."],
      slotWords: { sign: ["Copper Kettle", "Three Magpies", "Salted Eel", "Lazy Heron", "Blue Lantern", "Ninepin", "Grey Goose", "Crooked Ladder", "Warm Hearth", "Painted Drum", "Brass Bell", "Sleeping Hound"], kind: ["Tavern", "Alehouse", "Cookhouse", "Taproom", "Eatery"], dish: ["eel pie", "barley broth", "roast mutton", "pease pudding", "fried herring", "onion dumplings", "pigeon pie", "boiled ham"], drink: ["brown ale", "cider", "small beer", "mulled wine", "plum brandy"] } },

    { id: "inn", label: "Inn & lodging", group: "Food and lodging", noun: "inn",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "publican", medium: "publican", large: "senior-partner" },
      requires: { small: ["chambermaid"], medium: ["manager", "cook", "groom"], large: ["manager", "junior-partner", "cook", "chambermaid", "groom"] }, needs: [],
      namePatterns: [{ p: "The {sign} {kind}" }, { p: "{given's} {kind}" }, { p: "The {sign}" }, { p: "The {place} {kind}", sizes: ["medium", "large"] }, { p: "{surname}'s Great {kind}", sizes: ["large"] }],
      does: ["Beds, stabling and a hot supper for travellers on the {road}.", "Rooms by the night or the week; {dish} in the common room.", "A coaching house with {beds} beds, a hot bath for a price, and a stable behind.", "Keeps a fire lit all night for late arrivals, and charges for it."],
      slotWords: { sign: ["Wayfarer", "Silver Stag", "Drowned Rat", "Traveller's Rest", "Golden Sheaf", "Crown and Candle", "Bent Bridge", "Marsh Lamp", "Rising Sun", "Wandering Star"], kind: ["Inn", "Lodge", "Waystation", "Coaching Inn", "Hostel"], dish: ["lamb stew", "baked trout", "meat pasties", "bean soup"], road: ["north road", "old salt road", "river road", "drovers' road", "pilgrim road"], beds: ["twelve", "sixteen", "twenty", "thirty"] } },

    { id: "brewery", label: "Brewery & distillery", group: "Food and lodging", noun: "brewery",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "brewer", medium: "brewer", large: "senior-partner" },
      requires: { small: ["labourer"], medium: ["manager", "maltster"], large: ["manager", "junior-partner", "maltster", "cellarman", "distiller"] }, needs: [],
      namePatterns: [{ p: "{given's} Brewhouse" }, { p: "The {sign} Brewery" }, { p: "{surname} & Kin, Brewers", sizes: ["medium", "large"] }, { p: "{surname} Brewery", sizes: ["medium", "large"] }, { p: "The {place} Brewing Company", sizes: ["large"] }],
      does: ["{beer} and {beer2} by the barrel to the {customers}.", "Brews {beer} for the {customers}, and a little {spirit} that is not discussed.", "Sells {beer} by the cask, and takes the empties back for a penny.", "The house {beer} is known for miles; the {beer2} is bought by {customers}."],
      slotWords: { sign: ["Black Barrel", "Hopvine", "Two Hounds", "Golden Mash", "Old Kiln", "Red Cooper", "Standing Stone", "Bright Spring"], beer: ["brown ale", "small beer", "dark stout", "pale bitter", "honey mead", "barley wine", "spiced porter", "cider"], spirit: ["plum brandy", "barley spirit", "pear brandy", "herb liqueur"], customers: ["taverns of the town", "villages round about", "garrison", "waterfront inns", "coaching houses"] } },

    { id: "provisions", label: "Provisions (baker, butcher, grocer, general store)", group: "Food and lodging", noun: "provisioner's",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "shopkeeper", medium: "shopkeeper", large: "senior-partner" },
      requires: { small: ["baker"], medium: ["manager", "baker"], large: ["manager", "junior-partner", "baker", "butcher", "counter-hand"] }, needs: [],
      namePatterns: [{ p: "{given's} {kind}" }, { p: "The {sign} {kind}" }, { p: "{surname} & Family", sizes: ["medium", "large"] }, { p: "{place} Provisioners", sizes: ["large"] }, { p: "{surname} Victuallers", sizes: ["large"] }],
      does: ["{bread} baked at dawn, and {goods} by the pound.", "A shop for everything on a short list: {goods}, {goods2} and {bread}.", "Sells {goods} and {goods2}, and keeps a slate for the regulars.", "Supplies the street with {bread}, {goods} and whatever else is wanted by noon."],
      slotWords: { kind: ["Bakehouse", "Stores", "Grocery", "Provisions", "Pantry", "Larder"], sign: ["Wheatsheaf", "Golden Loaf", "Bushel", "Full Basket", "Honey Pot", "Three Sacks", "Salt Cellar"], bread: ["Crusty loaves", "Rye bread and buns", "Oatcakes and bread", "Seeded rolls and loaves", "Honey cakes and bread"], goods: ["salt pork", "cheese", "dried peas", "butter", "smoked sausage", "tallow candles", "apples", "pickled onions", "lamp oil"] } },

    { id: "smithy", label: "Smithy", group: "Crafts", noun: "smithy",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "smith", medium: "smith", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "apprentice"], large: ["manager", "junior-partner", "journeyman", "armourer", "toolmaker"] }, needs: [],
      namePatterns: [{ p: "{given's} Forge" }, { p: "The {sign} Smithy" }, { p: "{surname} & Kin", sizes: ["small", "medium"] }, { p: "{surname} Ironworks", sizes: ["medium", "large"] }, { p: "{place} Forge & Foundry", sizes: ["large"] }, { p: "{surname} & Family, Smiths", sizes: ["medium", "large"] }],
      does: ["{iron} for the street, and ploughs mended before the spring.", "Makes {iron} and {iron2}; will sharpen anything for a copper.", "Turns out {iron} by the dozen, and {iron2} to order.", "Mostly {iron}, and the occasional blade for someone who pays in advance."],
      slotWords: { sign: ["Black Anvil", "Glowing Coal", "Iron Hare", "Hammer and Tongs", "Red Horseshoe", "Seven Nails", "Cinder", "Bright Bellows"], iron: ["horseshoes", "hinges and nails", "ploughshares", "pots and kettles", "tools and chains", "gate-bars and hooks", "knives and shears", "wagon tyres"] } },

    { id: "carpenter", label: "Carpenter & builder", group: "Crafts", noun: "carpentry yard",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "carpenter", medium: "carpenter", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "joiner"], large: ["manager", "junior-partner", "joiner", "sawyer", "wheelwright"] }, needs: [],
      namePatterns: [{ p: "{given's} Yard" }, { p: "{surname} & Kin, Builders", sizes: ["small", "medium"] }, { p: "The {sign} Yard" }, { p: "{surname} Building Works", sizes: ["medium", "large"] }, { p: "{place} Builders", sizes: ["large"] }],
      does: ["{wood} for the town, and roofs mended before the rains.", "Builds {wood}, and repairs anything with a hinge.", "Makes {wood} to order and always starts a week late.", "A yard of seasoned timber, with {wood} and {wood2} for sale."],
      slotWords: { sign: ["Square and Rule", "Oak Beam", "Three Planes", "Mortice", "Long Saw", "Cedar", "Open Roof"], wood: ["doors and windows", "carts and barrows", "barns and sheds", "stairs and shutters", "tables and chairs", "gates and fences", "scaffolds and ladders", "coffins and cradles"] } },

    { id: "textiles", label: "Textiles & tailoring", group: "Crafts", noun: "tailor's shop",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "tailor", medium: "tailor", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "weaver"], large: ["manager", "junior-partner", "weaver", "dyer", "draper"] }, needs: [],
      namePatterns: [{ p: "{given's} {kind}" }, { p: "The {sign} {kind}" }, { p: "{surname} & Family", sizes: ["small", "medium"] }, { p: "{surname} Clothiers", sizes: ["medium", "large"] }, { p: "The {place} Weaving Company", sizes: ["large"] }],
      does: ["Cuts {cloth} to measure, and turns a hem by the next market day.", "Weaves {cloth} and sells {cloth2} by the ell.", "Makes {cloth} for the {customers} and mends anything for a fee.", "Fine {cloth} for those who can pay, and honest {cloth2} for those who cannot."],
      slotWords: { kind: ["Tailoring", "Drapery", "Cloth House", "Needle Shop", "Weaving Shed"], sign: ["Blue Needle", "Silver Thimble", "Open Shears", "Red Spool", "Fine Thread", "Folded Cloth"], cloth: ["wool coats", "linen shirts", "dyed cloaks", "wedding clothes", "work smocks", "fine gowns", "caps and gloves", "heavy blankets"], customers: ["merchants' houses", "guildhall", "market stalls", "temple"] } },

    { id: "tannery", label: "Tannery & leatherwork", group: "Crafts", noun: "tannery",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "tanner", medium: "tanner", large: "senior-partner" },
      requires: { small: ["labourer"], medium: ["manager", "currier"], large: ["manager", "junior-partner", "currier", "cobbler", "saddler"] }, needs: ["water"],
      namePatterns: [{ p: "{given's} Tannery" }, { p: "{surname} & Kin, Tanners", sizes: ["medium", "large"] }, { p: "The {sign} Leatherworks" }, { p: "{place} Hides & Leather", sizes: ["medium", "large"] }, { p: "{surname} Leather Company", sizes: ["large"] }],
      does: ["{leather} cured by the {water}, and sold to the cobblers.", "Tans {leather} and {leather2}, and buys hides from every butcher in the district.", "Sells {leather} and {leather2}; the smell comes free.", "Turns raw hides into {leather} in a long, loud and unmistakable way."],
      slotWords: { sign: ["Oak Bark", "Red Hide", "Steady Last", "Long Strap", "Brown Bull", "Waxed Thread"], leather: ["boots and belts", "harness and saddles", "gloves and aprons", "bags and satchels", "armour padding", "book covers", "waterskins", "heavy straps"] } },

    { id: "jeweller", label: "Jeweller & goldsmith", group: "Crafts", noun: "goldsmith's",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "goldsmith", medium: "goldsmith", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "gem-cutter"], large: ["manager", "junior-partner", "gem-cutter", "engraver", "assayer"] }, needs: [],
      namePatterns: [{ p: "{given's} Goldsmith" }, { p: "{surname} & Kin, Goldsmiths" }, { p: "The {sign}" }, { p: "{surname} & {surname2}, Jewellers", sizes: ["medium", "large"] }, { p: "The {place} Goldsmiths' House", sizes: ["large"] }],
      does: ["{pieces} made to order, with a good eye for gold and a better one for flaws.", "Sells {pieces} and {pieces2}; will value anything, honestly, for a fee.", "Rings, chains and settings; {pieces} are the speciality.", "Buys old gold, remakes it, and keeps no questions."],
      slotWords: { sign: ["Gilded Hand", "Little Crown", "Bright Stone", "Silver Hare", "Open Locket", "Fine Scale"], pieces: ["wedding rings", "chains and pendants", "signet rings", "brooches and clasps", "cups and plate", "seals and badges", "chased bracelets", "ornamental buckles"] } },

    { id: "mill", label: "Mill", group: "Raw goods", noun: "mill",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "miller", medium: "miller", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "dam-keeper"], large: ["manager", "junior-partner", "millwright", "grain-factor", "dam-keeper"] }, needs: ["water"],
      namePatterns: [{ p: "{given's} Mill" }, { p: "The {sign} Mill" }, { p: "{surname} Mill" }, { p: "{place} Mill" }, { p: "{surname} & Kin, Millers", sizes: ["medium", "large"] }, { p: "The {place} Milling Company", sizes: ["large"] }],
      does: ["Grinds {grain} for the farms round about, turned by the {water}.", "Mills {grain} and {grain2}, and takes a toll of the grain and the gossip.", "The wheel turns on the {water}; {grain} comes out white and flour goes out by cart.", "{grain} ground to order, and stored dry for the winter."],
      slotWords: { sign: ["Old Wheel", "White Sluice", "Dusty Hopper", "Millrace", "Grey Stones", "Willow Weir"], grain: ["wheat", "barley", "oats", "rye", "malt", "beans and peas"] } },

    { id: "quarry", label: "Quarry, mine & materials", group: "Raw goods", noun: "quarry",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "quarrymaster", medium: "quarrymaster", large: "senior-partner" },
      requires: { small: ["miner"], medium: ["manager", "mason"], large: ["manager", "junior-partner", "mason", "stone-carver", "surveyor"] }, needs: ["hills"],
      namePatterns: [{ p: "{surname} Quarry" }, { p: "The {sign} Quarry" }, { p: "{place} Stoneworks" }, { p: "{surname} & Kin, Stone", sizes: ["medium", "large"] }, { p: "The {place} Stone & Slate Company", sizes: ["large"] }],
      does: ["Cuts {stone} from the face under {hills}, and sells it by the cartload.", "Quarries {stone} and {stone2}; dressed stone costs half as much again.", "Works the old face for {stone}, and a little {stone2} when the vein is kind.", "Supplies {stone} for walls and roads, and rubble for anyone who will haul it."],
      slotWords: { sign: ["Grey Face", "Deep Cut", "Old Vein", "Lime Kiln", "White Scar", "Slate Heap"], stone: ["building stone", "roofing slate", "limestone", "lime for mortar", "cobbles and kerbs", "flagstones", "millstones", "clay and sand"] } },

    { id: "farm", label: "Farm & estate", group: "Raw goods", noun: "farm",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "farmer", medium: "farmer", large: "landholder" },
      requires: { small: ["ploughman"], medium: ["manager", "shepherd"], large: ["manager", "junior-partner", "steward", "shepherd", "ploughman"] }, needs: [],
      namePatterns: [{ p: "{surname} Farm" }, { p: "{given's} Holding" }, { p: "The {sign} Farm" }, { p: "{place} Manor Farm", sizes: ["medium", "large"] }, { p: "The {surname} Estate", sizes: ["large"] }],
      does: ["Grows {crop} and keeps {stock}, selling what the family does not eat.", "Raises {stock} and grows {crop}; the harvest decides everything.", "Mixed farm: {crop} in the lower fields, {stock} on the hill.", "Sells {crop} and {crop2} at the market, and {stock} at the fair."],
      slotWords: { sign: ["Long Meadow", "Three Oaks", "Barley Field", "Hawthorn", "Stony Acre", "Wet Ground"], crop: ["wheat and barley", "oats and beans", "turnips and cabbages", "apples and pears", "flax and hemp", "hay and clover"], stock: ["sheep", "milking cows", "pigs", "geese and hens", "a few horses", "bees and goats"] } },

    { id: "fishing", label: "Fishing & fishmonger", group: "Raw goods", noun: "fishing house",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "fisher", medium: "fisher", large: "senior-partner" },
      requires: { small: ["labourer"], medium: ["manager", "net-mender"], large: ["manager", "junior-partner", "net-mender", "barge-captain", "smoker"] }, needs: ["coast", "river"],
      namePatterns: [{ p: "{given's} Boats" }, { p: "The {sign}" }, { p: "{surname} & Kin, Fishers", sizes: ["small", "medium"] }, { p: "{place} Fisheries", sizes: ["medium", "large"] }, { p: "The {place} Fishing Company", sizes: ["large"] }],
      does: ["{catch} landed daily at {coast} and sold from the quay.", "Fishes the {river} for {catch}, and sells what the market will take.", "Brings in {catch} and {catch2}, and smokes what does not sell.", "Boats go out before dawn for {catch}; the catch is sold by noon."],
      slotWords: { sign: ["Silver Shoal", "Net and Gull", "Lucky Herring", "Tidewalker", "Low Water", "Salt Spray"], catch: ["herring", "cod and haddock", "eels", "mackerel", "salmon", "oysters and mussels", "river trout", "crab and lobster"] } },

    { id: "healer", label: "Barber-surgeon & healer", group: "Services", noun: "healer's house",
      sizes: ["small", "medium"], headcount: { small: [2, 2], medium: [4, 5] },
      runBy: { small: "barber-surgeon", medium: "barber-surgeon" },
      requires: { small: ["apprentice"], medium: ["manager", "midwife"] }, needs: [],
      namePatterns: [{ p: "{given's} Surgery" }, { p: "The {sign}" }, { p: "{surname}'s Infirmary", sizes: ["medium"] }, { p: "The {place} Infirmary", sizes: ["medium"] }, { p: "{given's} Barbering & Bleeding" }],
      does: ["Cuts hair, pulls teeth, sets bones, and lets blood on the first of each month.", "{cure} and {cure2}; the poor are treated for what they can pay.", "A house for the sick: {cure}, with beds for {beds} patients.", "The first stop for {cure}, and the last for anything worse."],
      slotWords: { sign: ["Striped Pole", "Open Hand", "White Cloth", "Healer's Rest", "Warm Bowl", "Mended Wing"], cure: ["bonesetting and bandages", "willow-bark and poultices", "midwifery and children's ills", "teeth drawn and wounds closed", "fevers and bad chests", "leeches and cupping"], beds: ["four", "six", "eight", "a dozen"] } },

    { id: "apothecary", label: "Apothecary & alchemist", group: "Services", noun: "apothecary",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "apothecary", medium: "apothecary", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "dispenser"], large: ["manager", "junior-partner", "dispenser", "alchemist", "herbalist"] }, needs: [],
      namePatterns: [{ p: "{given's} Apothecary" }, { p: "The {sign}" }, { p: "{surname} & Family, Apothecaries", sizes: ["medium", "large"] }, { p: "{surname} Physic House", sizes: ["medium", "large"] }, { p: "The {place} Dispensary", sizes: ["large"] }],
      does: ["{remedies}, ground and mixed on the premises.", "Sells {remedies} and {remedies2}; will not discuss the blue bottle.", "A narrow shop full of jars: {remedies}, and a cabinet kept locked.", "Mixes {remedies} to order and writes the label before the potion."],
      slotWords: { sign: ["Blue Bottle", "Golden Mortar", "Green Leaf", "Three Roots", "Mortar and Star", "Dried Thyme"], remedies: ["cough syrup and salves", "tonics and tinctures", "sleeping draughts", "fever powders", "poultices and plasters", "herbal teas and tisanes", "poisons for rats and a few for others", "cordials and balms"] } },

    { id: "stables", label: "Stables & farrier", group: "Services", noun: "stables",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "stable-master", medium: "stable-master", large: "senior-partner" },
      requires: { small: ["groom"], medium: ["manager", "smith"], large: ["manager", "junior-partner", "smith", "horse-trainer", "saddler"] }, needs: [],
      namePatterns: [{ p: "{given's} Stables" }, { p: "The {sign} Stables" }, { p: "{surname} & Kin, Horse Dealers", sizes: ["medium", "large"] }, { p: "{place} Livery", sizes: ["medium", "large"] }, { p: "The {place} Riding School", sizes: ["large"] }],
      does: ["{horses}, with a farrier on the premises.", "Lets {horses} by the day, and boards anything that does not bite.", "Trains and sells {horses}; the farrier shoes while you wait.", "Livery, shoeing and feed: {horses}, and a stall for a traveller's own."],
      slotWords: { sign: ["Grey Mare", "Iron Hoof", "Bay Colt", "Brass Bridle", "Green Paddock", "White Blaze"], horses: ["riding horses and ponies", "carriage horses", "plough horses and mules", "war-horses and palfreys", "pack animals"] } },

    { id: "carter", label: "Carter & shipper", group: "Services", noun: "carrying company",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "carter", medium: "carter", large: "senior-partner" },
      requires: { small: ["labourer"], medium: ["yard-master", "manager"], large: ["yard-master", "manager", "junior-partner", "head-carter", "factor", "barge-captain", "warehouse-keeper"] }, needs: ["river", "coast"],
      namePatterns: [{ p: "{given's} Cartage" }, { p: "{surname} & Kin, Carriers", sizes: ["small", "medium"] }, { p: "{surname} Carrying Company", sizes: ["medium", "large"] }, { p: "The {surname} & {surname2} Carrying Company", sizes: ["large"] }, { p: "The {place} Freight Company", sizes: ["medium", "large"] }, { p: "The {place} Carrying Company", sizes: ["large"] }],
      does: ["{goods} down the {river} to the coast, and {goods2} back up.", "{goods} along the coast past {coast} to the next harbour, by cart and coaster.", "Carts and barges for hire: {goods}, {goods2}, and anything that fits.", "Carries {goods} by road on market days, and {goods2} by water."],
      slotWords: { goods: ["Wool", "Timber", "Salt", "Grain", "Barrel-staves", "Hides", "Stone", "Cloth", "Cheese", "Iron bars"], goods2: ["wine", "cloth", "salt fish", "oil", "spices", "tools", "coal", "dyes"] } },

    { id: "bank", label: "Bank & moneylender", group: "Services", noun: "counting-house",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "moneylender", medium: "moneylender", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "teller"], large: ["manager", "junior-partner", "teller", "notary", "vault-keeper"] }, needs: [],
      namePatterns: [{ p: "{given's} Loans" }, { p: "{surname} & Co., Moneylenders", sizes: ["small", "medium"] }, { p: "{surname} & {surname2}, Bankers", sizes: ["medium", "large"] }, { p: "The {place} Bank", sizes: ["medium", "large"] }, { p: "House {surname}", sizes: ["large"] }],
      does: ["{services}, at rates that depend on who is asking.", "Lends against {pledge}, and keeps the pledge safe.", "Changes foreign coin, keeps {pledge}, and writes {services}.", "A counting-house: {services}, {pledge} and a long memory."],
      slotWords: { services: ["loans and mortgages", "currency exchange", "letters of credit", "deposits kept safe", "bonds and sureties"], pledge: ["jewellery", "land deeds", "next season's crop", "a trader's stock", "a signet ring", "a good name"] } },

    { id: "books", label: "Books, maps & scribes", group: "Services", noun: "bookshop",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "bookseller", medium: "bookseller", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "scribe"], large: ["manager", "junior-partner", "scribe", "binder", "illuminator", "mapmaker"] }, needs: [],
      namePatterns: [{ p: "{given's} Books" }, { p: "The {sign} Bookshop" }, { p: "{surname} & Kin, Booksellers", sizes: ["small", "medium"] }, { p: "{place} Scriptorium", sizes: ["medium", "large"] }, { p: "The {place} Library & Press", sizes: ["large"] }],
      does: ["{wares} bought, sold and copied by hand.", "Sells {wares} and copies letters for those who cannot write.", "A narrow shop crammed with {wares}, and a desk at the back for the scribe.", "Makes {wares} to order, and hunts for any book that is wanted."],
      slotWords: { sign: ["Open Book", "Quiet Page", "Brass Quill", "Folded Map", "Red Ribbon", "Candle and Quill"], wares: ["books and pamphlets", "maps and charts", "psalters and prayer books", "ledgers and account books", "stories and songbooks", "legal copies and contracts", "inks, papers and pens", "illuminated manuscripts"] } },

    { id: "theatre", label: "Theater & entertainers", group: "Services", noun: "playhouse",
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "troupe-master", medium: "troupe-master", large: "senior-partner" },
      requires: { small: ["actor"], medium: ["manager", "actor", "musician"], large: ["manager", "junior-partner", "actor", "playwright", "costumer", "prompter"] }, needs: [],
      namePatterns: [{ p: "{given's} Players" }, { p: "The {sign} Players" }, { p: "The {sign} Playhouse", sizes: ["medium", "large"] }, { p: "The {place} Theatre", sizes: ["medium", "large"] }, { p: "{surname}'s Travelling Show", sizes: ["small", "medium"] }],
      does: ["{shows}, in the yard on market days and the barn when it rains.", "Plays {shows} to anyone with a penny, and a hat passed at the end.", "A playhouse with {shows}, and a stage that creaks on cue.", "Entertains with {shows}; the troupe is paid late and applauded early."],
      slotWords: { sign: ["Painted Mask", "Open Curtain", "Long Cloak", "Gilded Boards", "Silver Trumpet", "Last Bow"], shows: ["comedies and farces", "mystery plays and morals", "puppets and mummers", "music and dance", "tumbling and fire-eating", "songs and old legends", "mock battles and duels"] } },

    { id: "mercenary", label: "Mercenary company", group: "Services", noun: "company",
      sizes: ["medium", "large"], headcount: { medium: [4, 5], large: [8, 10] },
      runBy: { medium: "captain", large: "marshal" },
      requires: { medium: ["manager", "sergeant"], large: ["manager", "junior-partner", "sergeant", "quartermaster", "paymaster"] }, needs: [],
      namePatterns: [{ p: "{given's} Company" }, { p: "The {sign} Company" }, { p: "The Free Company of the {sign}" }, { p: "{surname}'s Sellswords", sizes: ["medium"] }, { p: "The {place} Free Lances", sizes: ["large"] }, { p: "The {sign} Blades", sizes: ["large"] }],
      does: ["Sellswords for hire by the month: {duty}, and {duty2}.", "Hires out {duty} and {duty2}, and a captain who reads the contract twice.", "A hard-bitten company: {duty}, paid half in advance.", "Guards {duty} for those who can pay, and will say so first."],
      slotWords: { sign: ["Red Hawk", "Black Wolf", "Iron Hand", "Grey Shield", "Broken Lance", "Pale Banner", "Seven Boars", "Burning Wheel"], duty: ["caravan escorts", "garrison duty", "bandit hunting", "bodyguards", "siege work", "scouting and patrol", "ransom runs", "harbour guards"] } },

    { id: "pawnbroker", label: "Pawnbroker & curios", group: "Services", noun: "pawnshop",
      sizes: ["small", "medium"], headcount: { small: [2, 2], medium: [4, 5] },
      runBy: { small: "pawnbroker", medium: "pawnbroker" },
      requires: { small: ["counter-hand"], medium: ["manager", "appraiser"] }, needs: [],
      namePatterns: [{ p: "{given's} Pawnshop" }, { p: "The {sign}" }, { p: "{surname} & Co., Curios", sizes: ["medium"] }, { p: "The {place} Exchange", sizes: ["medium"] }, { p: "{given's} Curiosities" }],
      does: ["Lends against {stock}, and sells what is not redeemed.", "Buys and sells {stock}; no questions, if the price is right.", "A cluttered shop of {stock} and unredeemed pledges.", "Pays a fair sum for {stock}, and a better one for secrets."],
      slotWords: { sign: ["Three Balls", "Open Drawer", "Lucky Key", "Second Chance", "Brass Scale", "Old Trunk"], stock: ["tools and instruments", "jewellery and watches", "weapons and armour", "furniture and clocks", "curios and relics", "good coats and bad boots", "odd keys and locks"] } },

    { id: "magic", label: "Magic & enchantments", group: "Magic", noun: "enchanters' house", magic: true,
      sizes: ["small", "medium", "large"], headcount: { small: [2, 2], medium: [4, 5], large: [8, 10] },
      runBy: { small: "enchanter", medium: "enchanter", large: "senior-partner" },
      requires: { small: ["apprentice"], medium: ["manager", "rune-carver"], large: ["manager", "junior-partner", "rune-carver", "warder", "appraiser", "curator"] }, needs: [],
      namePatterns: [{ p: "{given's} Enchantments" }, { p: "The {sign}" }, { p: "{surname} & Kin, Enchanters", sizes: ["medium", "large"] }, { p: "The {place} Arcanum", sizes: ["medium", "large"] }, { p: "House {surname}", sizes: ["large"] }],
      does: ["{works}, with a fee for the spell and another for the silence.", "Sells {works} and {works2}; the shop does not guarantee the results.", "Enchants {works}; the apprentice is not to be spoken to before noon.", "A small, dim shop: {works}, and a door that is kept shut."],
      slotWords: { sign: ["Silver Eye", "Sleeping Lamp", "Tide Bell", "Unlit Candle", "Whispering Door", "Seventh Star"], works: ["charms and wards", "enchanted blades and tools", "potions and philtres", "scrying glasses", "luck charms and curses lifted", "enchanted locks and seals", "scrolls and spell-casting", "identification of strange objects"] } }
  ];

  /* ── What a place needs, in the words a page shows ── */
  var NEEDS = {
    river: "a settlement on a river",
    coast: "a settlement on the coast",
    hills: "a settlement in or under hills",
    water: "a settlement beside running water"
  };

  /* ── Kin: how a relative of the owner is described ──
     young: true  suits an apprentice or a runner; false suits anyone. */
  var RELATIONS = [
    { label: "the owner's child", young: true }, { label: "the owner's sibling's child", young: true },
    { label: "the owner's godchild", young: true }, { label: "the owner's grandchild", young: true },
    { label: "the owner's cousin", young: false }, { label: "the owner's sibling", young: false },
    { label: "the owner's in-law", young: false, inLaw: true }, { label: "the owner's parent's cousin", young: false },
    { label: "the owner's old friend's child", young: true }, { label: "the owner's former ward", young: false },
    /* #1376: relationships beyond blood and binary. Each keeps a family name
       of their own (inLaw), as an in-law does. Wayside Table writes the
       spouse as wife, husband or spouse by their own pronouns. */
    { label: "the owner's spouse", young: false, inLaw: true }, { label: "the owner's partner", young: false, inLaw: true },
    { label: "the owner's ward", young: true, inLaw: true }, { label: "the owner's found family", young: false, inLaw: true },
    { label: "the owner's old guardian", young: false, inLaw: true }
  ];

  /* ── A trait for anyone, mixed with the job's own (never twice in one company) ── */
  var GENERAL_TRAITS = [
    "Hums the same three bars all day", "Never finishes a sentence about money", "Is early to everything and wants it noticed",
    "Cannot pass a stray cat without feeding it", "Talks to themselves while working", "Is afraid of one particular dog",
    "Collects buttons and will not say why", "Says grace over every meal, even cold ones", "Carries a lucky coin and fidgets with it",
    "Has a laugh that carries through walls", "Is sure the weather is following them", "Mutters when counting",
    "Keeps a small knife for peeling apples and not for anything else", "Has a cousin in every town and a debt in two",
    "Never forgets a kindness or an insult", "Sleeps badly and says so", "Is saving for a trip they will not take",
    "Has the best singing voice in the street and will not use it", "Is the first to volunteer and the last to finish",
    "Believes in omens and keeps a list", "Eats the same lunch every day", "Is sharp-tongued before breakfast and kind after",
    "Has a limp that comes and goes with the weather", "Writes letters to someone who never answers",
    "Cannot abide a closed window", "Loses gloves constantly", "Tells the same story to every new face",
    "Hates the smell of cabbage with a passion", "Prays aloud when frightened", "Is quietly proud of a very small garden",
    "Has a pet no one has seen", "Cannot lie convincingly and does not try", "Knows an old lullaby in a language nobody else speaks",
    "Is always cold, in all seasons", "Is lent money all the time and never asks for it back", "Gets lost in the same street each month",
    "Speaks respectfully of the dead and rudely of the living", "Doubles every order, just in case",
    "Has a scar they explain differently each time", "Keeps an eye on the door", "Plays dice and loses cheerfully",
    "Writes everything in the margins of a pocket almanac", "Has strong opinions about soup", "Is slow to anger and slower to forgive",
    "Wears a scarf all year round", "Is rumoured to have been somebody else, once", "Counts the steps up every staircase",
    "Is allergic to dust, which is unfortunate", "Is generous to strangers and mean to family", "Whistles at the wrong moment"
  ];

  /* ── The owner's three things, for any NPC: a secret, a want and a fear ──
     {company} and {place} are filled when the roll knows them. */
  var SECRETS = [
    "Owes more than {company} is worth, and has told nobody.", "Was once convicted of something, in another town, under another name.",
    "Has been quietly buying out the debts of the neighbours.", "Is not the child of the parent everyone assumes.",
    "Pays a regular sum to someone who is not talked about.", "Keeps a second set of books for the day the first is called for.",
    "Has a spouse in another town, and a family to match.", "Burned the old premises on purpose and has never explained.",
    "Knows where something valuable was buried, and has never dug it up.", "Cannot read as well as they pretend.",
    "Is a gifted forger and has never forged anything but a signature.", "Once ran from a battle and has been paying for it ever since.",
    "Helps people leave {place} in the dead of night.", "Is the secret informer of someone in the guard.",
    "Wrote the pamphlet that the council banned.", "Has never been to the temple they give so much to.",
    "Lost a fortune on a bet and made it back the same night, by means that do not bear scrutiny.",
    "Is far older than they look and has been a different person before.", "Keeps a locked room in the back and tells nobody what is in it.",
    "Was promised a title and has been waiting thirty years for the letter.", "Sells something under the counter that is not on any list.",
    "Receives letters from a rival and does not reply to any.", "Was once saved by a stranger and has never repaid it.",
    "Believes the founder of {company} was murdered.", "Cheats at cards, but only against people who deserve it.",
    "Knows the real reason the last owner left in a hurry.", "Dreams of selling up and leaving without a word.",
    "Is secretly kind to a rival's family and cruel to their own.", "Has a bastard child who knows nothing about it.",
    "Saw something on the road at night and has been afraid ever since.", "Holds a key to a door in {place} that nobody remembers.",
    "Owns the building next door under another name.", "Can read minds, they are sure, and has never been sure of that.",
    "Gave a false name at the register and has used it so long it has stuck.", "Once took a bribe and still has the coin.",
    "Is writing a book about the people of {place}, and nobody would like it.", "Was once a thief, and does not call it that.",
    "Is paying off a blackmailer in small instalments.", "Has a sibling in prison and sends them a parcel every month.",
    "Sells a little to the smugglers and a little to the customs.", "Keeps a drawer of other people's letters.",
    "Stole the idea for the business from a friend who died poor.", "Never signs a thing without a witness, and the reason is dark.",
    "Is quietly dying and has told nobody."
  ];
  var WANTS = [
    "To be on the town council before the next election.", "To see a child married well and far away.",
    "To pay off the last of the loan and burn the paper.", "To buy the building next door and knock through.",
    "To be remembered kindly after a long and mostly unkind life.", "To outlast a hated rival by one day.",
    "To find a sibling who left and was never heard from.", "To retire to the coast and never smell the shop again.",
    "To be admitted to the guild, at last.", "To have a grandchild who takes the business over.",
    "To see the old rival's sign taken down.", "To be asked, once, for advice by someone they admire.",
    "To get a letter from the old country.", "To learn to read properly, and to tell nobody.",
    "To take a long journey, once, before it is too late.", "To buy back a family heirloom sold in hard times.",
    "To make the best product of its kind in {place}.", "To find a reliable heir who is not a relative.",
    "To spend a night in the finest inn in the land.", "To clear a family name that was blackened long ago.",
    "To be left alone, for a month, with no visitors.", "To see {company} in every town in the region.",
    "To get the temple to bless the shop's doorway.", "To find out who has been leaving the small gifts at the back door.",
    "To win an argument they lost twenty years ago.", "To be forgiven by someone who will not speak to them.",
    "To teach someone good the whole of the trade.", "To save enough to free a debtor from prison.",
    "To own the best sign in {place}.", "To be taken seriously by the old families.",
    "To marry again, quietly, to someone nobody would expect.", "To find the thing that was stolen from them in their youth.",
    "To see the bridge repaired before the winter.", "To be cheered when they walk into the market.",
    "To hear a particular piece of music played properly.", "To meet the founder's family and put something right.",
    "To keep the shop open through one more hard winter.", "To get a very large order from the lord's household.",
    "To find a better supplier than the one they have now.", "To prove that an old rumour about them is false.",
    "To buy a good horse that nobody else will want.", "To hand the keys over to someone who will love the place."
  ];
  var FEARS = [
    "Fire, above all else.", "Being found out.", "The tax collector, and what the books would show.",
    "The dark at the bottom of the stairs.", "Being poor in old age.", "Deep water, of any kind.",
    "A rival opening across the street.", "Losing a child to the road or the sea.", "Crowds that turn on a face.",
    "That the old debt will be called in at the worst time.", "Dogs, of every size.", "Being laughed at in public.",
    "That the roof will not last another winter.", "Thunder, and the way it rattles the stock.", "Being buried alive.",
    "Strangers who ask the wrong questions.", "A particular smell that reminds them of a bad year.", "A bad harvest and a worse price.",
    "The ghost they are certain walks the upper floor.", "Being alone at the end.", "Sickness spreading through the house.",
    "Rats in the cellar and what they might be carrying.", "A very specific person from a long time ago.", "Losing their memory.",
    "Being asked to speak in front of the council.", "That the apprentice will be better than them.",
    "That the guild will find out about the side arrangements.", "Being sent back to where they came from.",
    "The sound of a bell tolling at night.", "High places, and the edge of any bridge.", "A flood, and the water that follows.",
    "A customer who never leaves.", "Bad luck, and everything that might cause it.", "Mice in the grain.",
    "A knock at the door after dark.", "Being owed a favour by the wrong person.", "A particular shade of green.",
    "Their own temper, and what it has done before.", "Soldiers, and anyone who looks like one.",
    "That someone will recognise the old name.", "Being outlived by their debts.", "Open fires in a shut room."
  ];

  /* ── Rumours: about a company, or about a person in it.
     {company} {owner} {person} {other} {place} {trade}. {person} and {other} are two different
     people from the staff list; {owner} is the owner. ── */
  var RUMOURS = [
    { about: "company", text: "They say {company} has never once been audited, and that the last person who asked left town." },
    { about: "company", text: "People swear {company} waters its stock, though nobody has caught it." },
    { about: "company", text: "It is said the cellars under {company} go much further than the building above." },
    { about: "company", text: "Someone in {place} has been trying to buy {company} for a year and the offer goes up every month." },
    { about: "company", text: "The guild is said to be looking into {company}'s books." },
    { about: "company", text: "Everyone knows {company} is in debt, but nobody knows to whom." },
    { about: "company", text: "A stranger was seen leaving {company} by the back door at dawn, twice this week." },
    { about: "company", text: "Some say {company} is a front for something much older than the shop." },
    { about: "company", text: "It is whispered that {company} supplies a certain person nobody names, and charges them double." },
    { about: "company", text: "{company} has a ghost, they say, and it is bad for business and good for custom." },
    { about: "company", text: "The previous owner of {company} left in a hurry, and their things are still in the loft." },
    { about: "company", text: "A rival has been spreading word that {company} cheats on weights. The weights have been checked, and are fair." },
    { about: "company", text: "They say {company} is the only one in {place} that will give credit to soldiers." },
    { about: "company", text: "People say {company} was built on top of something, and was not meant to be dug up." },
    { about: "company", text: "Nobody has ever seen {company} closed, not even on a holy day." },
    { about: "company", text: "There is talk that {company} will close at the end of the season, and that {owner} is already packed." },
    { about: "company", text: "It is said the best of {company}'s stock is kept out of sight, for friends." },
    { about: "company", text: "They say {company} once had a very important visitor, who left a very important thing behind." },
    { about: "company", text: "Someone has been leaving threats at the door of {company}, and {owner} has not told the watch." },
    { about: "company", text: "Everyone says {company} used to be much better before the new management." },
    { about: "company", text: "A story goes round that {company} has two doors for a reason." },
    { about: "company", text: "They say {company} has a tunnel to the next street, and that it is used at night." },
    { about: "company", text: "People in {place} say {company} will not take a certain coin, and nobody will explain why." },
    { about: "company", text: "It is said that the {trade} at {company} is blessed, and nobody dares ask by whom." },
    { about: "person", text: "They say {owner} was somebody else, long ago, and is much better off not being found." },
    { about: "person", text: "It is said {owner} has never been seen to enter the temple, though gifts arrive there each month." },
    { about: "person", text: "People whisper that {owner} is secretly very rich, and lives poor on purpose." },
    { about: "person", text: "Someone says {person} was seen late at night with a stranger, near the old bridge." },
    { about: "person", text: "They say {person} knows something about the old fire, and will not say what." },
    { about: "person", text: "It is said {person} is looking for a better place, and that {other} knows where." },
    { about: "person", text: "People say {owner} and {person} have not spoken in a month, and shout in private." },
    { about: "person", text: "It is said {person} was a soldier, and left before the war was over." },
    { about: "person", text: "They say {owner} owes a debt to a person nobody wants to meet." },
    { about: "person", text: "A story goes round that {person} has a secret admirer in the guild." },
    { about: "person", text: "It is rumoured that {other} is about to leave and take a good part of the trade along." },
    { about: "person", text: "People swear {person} can tell fortunes, but will only do it at midnight, and for family." },
    { about: "person", text: "They say {owner} is quietly buying up the street, one building at a time." },
    { about: "person", text: "It is said {person} is not the child of the parents they claim." },
    { about: "person", text: "Some say {person} is the real owner, and {owner} only holds the name." },
    { about: "person", text: "People say {owner} was seen weeping at a grave in the night, and told nobody whose." },
    { about: "person", text: "A whisper in {place}: {other} has been taking something from the till, and {owner} knows." },
    { about: "person", text: "It is said {person} once saved a life in a flood and will not be thanked." },
    { about: "person", text: "They say {owner} has an enemy in high places who sends a gift every year, and a threat with it." },
    { about: "person", text: "People believe {person} is more than they seem, and has a better coat at home." },
    { about: "person", text: "A story goes that {other} and {person} are secretly wed, and have kept it from {owner}." },
    { about: "person", text: "Word is {owner} has been seen at the lawyer's three times this month." },
    { about: "person", text: "They say {person} would not take the job again for twice the money, and is afraid to leave." }
  ];

  /* ── Tables for the facts that are a value ──
     FACT_VALUES[pageType][fact] = { generic: [...], pf2e: [...], dnd5e: [...] }
     A system with no list of its own uses generic. An entry is a string, or
     {v: "text", w: weight} where some should come up more often. A list may say
     {fromJobs: true} (a job's label) or {fromTrades: true} (a trade's label), so a
     job or trade is written once. Population follows Size: {dependsOn: "Size", by: {...}}.
     Page types and fact labels are those of suggested_facts.json. */
  var FACT_VALUES = {
    npc: {
      Role: { generic: [{ fromJobs: true }] },
      Status: { generic: [{ v: "Alive", w: 27 }, "Dead", "Missing", "Unknown"] }
    },
    settlement: {
      Size: { generic: ["Hamlet", "Village", "Town", "City"] },
      Population: { dependsOn: "Size", by: {
        Hamlet: ["About 30", "About 50", "About 80"],
        Village: ["About 150", "About 250", "About 400"],
        Town: ["About 1,000", "About 2,500", "About 4,500"],
        City: ["About 8,000", "About 15,000", "About 30,000"] } },
      "Known for": { generic: ["Eel pie", "Its bell", "The toll bridge", "Salt", "A saint's bones", "Bad weather", "Its horse fair", "Fine cheese", "A dry well that is still blessed", "Its ropewalk", "Honest weights", "The tallest tower for a day's ride", "An annual duel", "Cheap lodgings and dear ale", "Its market on the first of the month"] }
    },
    country: {
      Government: { generic: ["Kingdom", "Republic", "Theocracy", "Merchant council", "Principality", "Free cities", "Elective crown", "Military junta", "Guild league", "Regency for a child"] },
      Population: { generic: ["Under 200,000", "About 500,000", "About 1 million", "About 3 million", "More than 5 million"] },
      Languages: {
        generic: ["Common, and a regional dialect", "Common and an old court tongue", "A trade-tongue and three local ones", "Two languages, one of them nearly forgotten", "Common only"],
        pf2e: ["Common", "Common and Dwarven", "Common and Elven", "Common and Halfling", "Common and Gnomish", "Common and Draconic", "Common and Jotun", "Common and Orcish", "Common and Sylvan"],
        dnd5e: ["Common", "Common and Dwarvish", "Common and Elvish", "Common and Halfling", "Common and Gnomish", "Common and Giant", "Common and Orc", "Common and Draconic", "Common and Sylvan"] },
      Currency: {
        generic: ["Crowns", "Marks", "Shells", "Silver bits", "Trade bars", "Guilders", "Ducats", "Notes backed by the guild"],
        pf2e: ["Gold, silver and copper pieces", "Gold pieces, with silver for small change", "Platinum for the rich, copper for the rest", "Silver pieces, the gold being kept for the crown"],
        dnd5e: ["Gold, silver and copper pieces", "Gold pieces, with silver for small change", "Platinum for the rich, copper for the rest", "Silver pieces, the gold being kept for the crown"] }
    },
    geography: {
      Kind: { generic: ["Forest", "Mountain range", "River", "Lake", "Marsh", "Moor", "Plain", "Coast", "Island", "Cave system", "Desert", "Valley", "Hills", "Canyon"] },
      Climate: {
        generic: ["Cold and wet", "Warm and dry", "Temperate", "Harsh winters, mild summers", "Damp and foggy", "Arid", "Mild all year", "Stormy"],
        pf2e: ["Cold and wet", "Warm and dry", "Temperate", "Harsh winters, mild summers", "Damp and foggy", "Arid", "Mild all year", "Stormy"],
        dnd5e: ["Arctic", "Temperate", "Tropical", "Arid", "Coastal and windy", "Mountain cold", "Swampy and humid", "Mild and wet"] },
      Dangers: { generic: ["Wolves", "Bandits", "Sudden floods", "Rockfalls", "Bad water", "Old ruins that collapse", "Fog that hides the road", "Something in the dark", "Poor roads", "Sinkholes", "Lost paths", "Biting insects", "Landslides"] }
    },
    organization: {
      Founded: { generic: ["Three years ago", "Twelve years ago", "Forty years ago", "A hundred and twenty years ago", "Older than anyone knows"] },
      Goals: { generic: ["Profit", "Protection", "A secret", "Revenge", "Faith", "Learning", "Order", "Power", "Mutual aid", "Reform", "Tradition", "Plunder"] },
      Symbol: { generic: ["A key", "A lantern", "A knot", "An open hand", "Three stars", "A bell", "A crossed pair of keys", "A crowned hare", "A broken chain", "A single eye", "A sheaf of wheat", "A sunburst"] }
    },
    deity: {
      Domains: { generic: ["Life and healing", "War and honour", "Knowledge and writing", "Nature and seasons", "Trickery and luck", "Sea and storm", "Death and memory", "Crafts and hearth", "Travel and roads", "Justice and law", "Sun and light", "Moon and dreams"] },
      Symbol: { generic: ["A key", "A lantern", "A knot", "An open hand", "Three stars", "A bell", "A scale", "A crescent", "A candle", "A wheel", "A hammer", "An unblinking eye"] },
      Worshippers: { generic: ["Farmers and the poor", "Soldiers and guards", "Merchants and travellers", "Scholars and scribes", "Sailors and fishers", "Smiths and craftsfolk", "Healers and midwives", "A secret few"], dnd5e: ["Farmers and the poor", "Soldiers and guards", "Merchants and travellers", "Scholars and scribes", "Sailors and fishers", "Smiths and craftsfolk", "Healers and midwives", "A secret few"] },
      "Holy days": { generic: ["The first day of each season", "Midsummer", "The longest night", "Harvest-end", "The first new moon of spring", "Every seventh day", "Mourning-tide", "The day the river floods"] }
    },
    business: {
      Trade: { generic: [{ fromTrades: true }] },
      Prices: { generic: ["Cheap", "Fair", "Dear", "Depends who is asking", "Fair, but never haggled", "Cheap until the stock runs low"] },
      Hours: { generic: ["Dawn to dusk", "Noon to midnight", "Market days only", "Mornings only", "Open all hours", "By appointment", "Closed on holy days", "Dusk to dawn"] }
    },
    historical_event: {
      Date: { generic: ["Last year", "Five years ago", "Twenty years ago", "Sixty years ago", "A hundred years ago", "Three hundred years ago", "Before the founding of the realm"] },
      Outcome: { generic: ["A decisive victory", "A bitter defeat", "A stalemate", "A treaty", "A great loss on both sides", "A quiet end that nobody trusts", "A mystery never resolved"] },
      Aftermath: { generic: ["A long peace", "Famine", "A new ruler", "Years of unrest", "A new law", "A quiet hatred", "A holiday", "A ruined town left as it stood", "An exodus"] }
    },
    artifact: {
      Kind: { generic: ["Sword", "Staff", "Ring", "Amulet", "Crown", "Book", "Lantern", "Mirror", "Cup", "Banner", "Key", "Bell", "Mask", "Shield"] },
      Powers: { generic: ["Wards its bearer from fire", "Reveals lies", "Calls the wind", "Heals but ages", "Never dulls", "Whispers secrets", "Shows the way home", "Lights the dark", "Binds an oath", "Speaks in dreams"] },
      Origin: { generic: ["A forgotten smith", "A fallen kingdom", "The temple's founders", "An unknown hand", "A pact with something old", "The sea, which gave it up", "A dying king", "A thief's bargain"], dnd5e: ["A forgotten smith", "A fallen kingdom", "The temple's founders", "An unknown hand", "A pact with something old", "A dying king", "A wizard's last work", "A thief's bargain"] }
    },
    creature: {
      Type: { generic: ["Beast", "Monstrosity", "Undead", "Fey", "Giant", "Construct", "Aberration", "Elemental", "Dragon", "Plant", "Spirit", "Ooze"] },
      Size: { generic: ["Tiny", "Small", "Medium", "Large", "Huge", "Gargantuan"] },
      Habitat: {
        generic: ["Forest", "Mountains", "Marsh", "Caves", "Plains", "Coast", "Ruins", "Desert", "Rivers", "Hills"],
        pf2e: ["Aquatic", "Arctic", "Desert", "Forest", "Mountain", "Plains", "Swamp", "Underground", "Urban", "Planar"],
        dnd5e: ["Arctic", "Coastal", "Desert", "Forest", "Grassland", "Hill", "Mountain", "Swamp", "Underdark", "Underwater", "Urban"] },
      Diet: { generic: ["Carnivore", "Herbivore", "Omnivore", "Scavenger", "Drinks blood", "Eats metal", "Feeds on fear", "Feeds on magic"], pf2e: ["Carnivore", "Herbivore", "Omnivore", "Scavenger", "Drinks blood", "Eats metal", "Feeds on fear", "Feeds on magic"] },
      Danger: { generic: ["Harmless", "A nuisance", "Dangerous to the careless", "Deadly", "A terror"] },
      Behaviour: { generic: ["Shy", "Territorial", "Curious", "Hunts at dusk", "Lives in packs", "Solitary", "Cunning", "Placid unless provoked", "Collects shiny things", "Mimics voices"] }
    },
    concept: {
      Kind: { generic: ["A belief", "A custom", "A law", "A holiday", "A superstition", "A prophecy", "A craft secret", "A taboo", "An oath", "A tradition of hospitality"] },
      Origin: { generic: ["An old war", "A founding story", "A famous failure", "A single stubborn teacher", "A plague year", "A treaty", "A great fire", "A vision"] }
    },
    document: {
      Written: { generic: ["Last year", "A generation ago", "A hundred years ago", "Before the founding of the realm", "In a single night", "Over ten years"] },
      Language: { generic: ["Common", "An old court tongue", "A trade code", "A dead language", "Two languages, side by side", "A cipher"], pf2e: ["Common", "Draconic", "Dwarven", "Elven", "Gnomish", "Goblin", "A cipher"], dnd5e: ["Common", "Draconic", "Dwarvish", "Elvish", "Gnomish", "Goblin", "A cipher"] },
      "Where kept": { generic: ["A temple library", "A merchant's strongbox", "A noble's study", "A guild archive", "A hidden shelf", "A museum case", "The back of a bookshop", "Buried under a hearth"] },
      Kind: { generic: ["Letter", "Contract", "Chronicle", "Treaty", "Map", "Ledger", "Prayer book", "Spellbook", "Will", "Diary", "Song-sheet", "Charter"] }
    }
  };

  /* Facts that are not tables. A page link is a new page (named by a generator) or an
     existing one; free text is for the GM to write. Every fact in suggested_facts.json
     is in FACT_VALUES, or is listed here, and the tests check it. */
  var FACT_NOT_TABLES = {
    link: ["Home", "Allegiances", "Allegiance", "Ruler", "Notable places", "Capital", "Religion", "Allies", "Rivals", "Inhabitants", "Leader", "Headquarters", "Owner", "Staff", "Place", "Involved", "Made by", "Author", "Known to"],
    free: ["player_character.Role"]
  };

  var SYSTEMS = ["generic", "pf2e", "dnd5e"];
  var SIZES = ["small", "medium", "large"];

  return { SIZES: SIZES, SYSTEMS: SYSTEMS, NEEDS: NEEDS, RELATIONS: RELATIONS, TRADES: TRADES, JOBS: JOBS, GENERAL_TRAITS: GENERAL_TRAITS, SECRETS: SECRETS, WANTS: WANTS, FEARS: FEARS, RUMOURS: RUMOURS, FACT_VALUES: FACT_VALUES, FACT_NOT_TABLES: FACT_NOT_TABLES };
})();
