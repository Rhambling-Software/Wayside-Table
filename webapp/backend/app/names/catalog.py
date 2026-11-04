"""The catalogue of styles offered (#1257): id, label, kind of word and blurb.

Order, ids and labels are the feedback site's ``name-styles.js``; the blurbs and the
kind (person, place, group or thing: person names are held to the flow check) are
the names page's own. The five styles retired on 3 Nov are not here.
"""

#: (id, label, kind, blurb), in the order the Names drawer shows them within a kind.
STYLE_ROWS = [
    (
        "hearth",
        "Human: Hearthland",
        "person",
        "Plain-spoken, old-English-flavoured country folk. Given names join two old name elements (Ald + ric, Wil + fled); family names are a place or a trade.",
    ),
    (
        "sun",
        "Human: Sunreach",
        "person",
        "Warm, open southern names, ending on a vowel more often than not (Casiro, Liamira). Family names are a home town, or a house name ending -ezzi, -etti, -ani.",
    ),
    (
        "north",
        "Human: Northmarch",
        "person",
        "Cold-coast seafarers, Norse-flavoured but invented: given names of two old pieces (Sig + run, Kol + brand); family names are a father's or mother's name with -sson or -sdottir, or a byname like Crow-Eye.",
    ),
    (
        "elf",
        "Elvish",
        "person",
        "Long, soft and vowel-led, made of invented syllables. Family names are an invented house name.",
    ),
    (
        "dwarf",
        "Dwarvish",
        "person",
        "Short, hard and consonant-heavy given names; clan names are two plain words from the forge and the deep.",
    ),
    (
        "halfling",
        "Halfling",
        "person",
        "Short, friendly given names you could shout across a garden (Pippa, Cobby); family names are two homely words run together (Butterbank, Thistlewick).",
    ),
    (
        "gnome",
        "Gnomish",
        "person",
        "Bright, bouncy, many-syllabled given names (Fizzlewick, Nimbalin); family names are a tinkerer's two words (Cogspindle, Whistlebottle).",
    ),
    (
        "orc",
        "Orcish",
        "person",
        "Short and hard, but sayable: one or two heavy syllables (Grokash, Mogul). The second name is a deed or a mark, two plain words run together (Skullsplitter, Ironjaw).",
    ),
    (
        "goblin",
        "Goblin",
        "person",
        "Quick, sneaky, a little silly: a clipped name (Snikle, Vixter) and a byname for what they're known for (Ratbiter, Spoonsnatcher).",
    ),
    (
        "kobold",
        "Kobold",
        "person",
        "Quick, clicking kobold names, a syllable or two (Kesk, Yipka), with a name earned in the tunnels (Sparktail, Flintsnout) or their warren (of the Ember Warren).",
    ),
    (
        "leshy",
        "Leshy",
        "person",
        "Leshies are named for what they grew from: a plant and a soft ending (Thistlewisp, Mossling, Briarbell), sometimes with the grove they woke in.",
    ),
    (
        "catfolk",
        "Catfolk",
        "person",
        "Soft, purring catfolk names (Mirra, Kessa, Talwen) with a hunting name earned young (Soft-Step, Quick-Ear, Moon-Whisker).",
    ),
    (
        "ratfolk",
        "Ratfolk",
        "person",
        "Quick, clever ratfolk names (Skittle, Nibby, Tesik) with a family name from the trade or the hoard (Buttoncounter, Rivetfinder, Crumbsniff).",
    ),
    (
        "kitsune",
        "Kitsune",
        "person",
        "Light, open kitsune names of two or three syllables (Kanami, Yoruko, Sahime), with a fox-name for the tail they show (Ambertail, Mistwhisker).",
    ),
    (
        "tengu",
        "Tengu",
        "person",
        "Clipped, cawing tengu names (Kraku, Ruki, Tenro) with a name for the wing or the beak (Inkfeather, Stormbeak, Rainquill).",
    ),
    (
        "dragonborn",
        "Dragonborn",
        "person",
        "Hard, ringing dragonborn given names (Torash, Vexar, Sulinn) and a long clan name before them or after (Voranthar, Kesharmir).",
    ),
    (
        "tiefling",
        "Tiefling",
        "person",
        "Tieflings take an old infernal-sounding name (Malaris, Zevion, Kasira) or a word they mean to live by, or down (Sorrow, Vigil, Temperance), with the family name of wherever they were raised.",
    ),
    (
        "village",
        "Hamlets & villages",
        "place",
        "Hamlets and villages: a plain first part and a land ending (Ashford, Nettlecombe), sometimes Little or Nether in front, or a Green or an End after.",
    ),
    (
        "towns",
        "Towns",
        "place",
        "Market towns: a town ending (Wexbury, Hartbridge), or the market, the king or the river in the name (Market Harrow, Kings Lockford, Ambridge-on-Esk).",
    ),
    (
        "city",
        "Cities",
        "place",
        "Cities: older, shorter roots with a grand ending (Ostminster, Calcaster, Lunden), a port on its river (Port Calder), or a crown-and-seat name (Kingsreach, Highgate).",
    ),
    (
        "tavern",
        "Taverns",
        "place",
        "Signboard names for a drink and a song: an adjective and a thing (the Laughing Badger), two things, a number of things, or a keeper's alehouse.",
    ),
    (
        "lodging",
        "Inns & lodgings",
        "place",
        "Somewhere to sleep: a traveller's rest (the Wayfarer's Rest), an old house turned inn (the Old Post House), a lodge by its place (Kettlecombe Lodge), a keeper's coaching inn, or a stop on the road (the Mile Gate Waystation).",
    ),
    (
        "forest",
        "Forests & woods",
        "place",
        "Woods and forests, mostly by the place they belong to (Salwick Forest, Pikeham Wood), sometimes the Wood of a river or an old name (the Wood of Arle), and now and then one known by what it's like (the Whispering Woods).",
    ),
    (
        "mountain",
        "Mountains & hills",
        "place",
        "Peaks, fells and hills: the Broken Teeth, the Iron Spire, a place's fells (Harrowmere Fells), Mount and a name, or a story in the rock (the Giant's Chair).",
    ),
    (
        "cave",
        "Caves & the deep",
        "place",
        "Caves and the deep: the Echoing Deeps, the Glittering Grotto, a place's hole (Harrowley Hole), or what lives there (the Wyrm's Mouth, Goblin Hole).",
    ),
    (
        "water",
        "Rivers, lakes & falls",
        "place",
        "Rivers, lakes and falls: the River Wend, Lake Merrow or Loch Calder, a place's mere or tarn (Ashcombe Mere), Heron Lake, a river's falls (Esk Falls), or the Weeping Falls.",
    ),
    (
        "coast",
        "Coasts & seas",
        "place",
        "Coasts and seas: the Shingle Strand, Wreckers' Cove, a place's bay or point (Ashcombe Bay), Cape and a name, or a whole sea (the Grey Narrows).",
    ),
    (
        "wild",
        "Marshes, moors & plains",
        "place",
        "Marshes, moors and plains: the Curlew Fens, the Endless Steppe, a place's moor or levels (Harrowley Moor, Saltwick Levels).",
    ),
    (
        "realm",
        "Countries & realms",
        "place",
        "Invented country names (Velmark, Ilthara), mostly as the name alone, sometimes with what kind of place it is (the Kingdom of, the Free Cities of, the Holy See of), and rarely a New one that replaced an older realm.",
    ),
    (
        "street",
        "Streets, districts & landmarks",
        "place",
        "A city's streets, districts and landmarks: Tanner's Row, the Saltgate, Bellfounders' Yard, the Old Exchange, the Lantern Quarter, Fairley Street.",
    ),
    (
        "temple",
        "Temples & shrines",
        "place",
        "Temples and shrines: the Shrine of the Quiet Ford, St Odile's, the Lantern House, the Temple of Asha, the Chapel of the Silver Bell.",
    ),
    (
        "house",
        "Noble houses",
        "group",
        "Noble houses: a family name, its seat and its motto, as it would be cried at a feast (House Varro of Kettlebridge — We Hold).",
    ),
    (
        "guild",
        "Guilds",
        "group",
        "Trade guilds: the Guild of Lamplighters, the Glassblowers' Guild, the Worshipful Company of Coopers, a town's own (the Wexford Chandlers' Guild), or a guild's hall.",
    ),
    (
        "company",
        "Companies",
        "group",
        "Businesses, from a corner shop to a trading house: Tilda's Bakehouse, the Copper Kettle Smithy, Hask & Daughters, Thornley Ironworks, Ostbridge & Vane, Moneylenders, the Saltmarsh Trading Company, House Merrow Shipping, and the odd free company of sellswords.",
    ),
    (
        "order",
        "Orders & secret societies",
        "group",
        "Orders, brotherhoods and secret societies: the Order of the Silent Key, the Veiled Circle, the Keepers of the Hourglass, the Brotherhood of the Ashen Rose.",
    ),
    (
        "deity",
        "Deities & saints",
        "person",
        "Gods with the name they're called on by (Asha the Lantern-Bearer, the Lady of Locks, Ilura of the Long Roads), and saints of a place or a virtue (Saint Odile of the Ford).",
    ),
    (
        "boat",
        "Small boats",
        "thing",
        "Fishing boats, river boats and ferries, named by the folk who work them: Nan's Shrimper, Dorothy May, Little Wren, Good Hope.",
    ),
    (
        "merchant",
        "Merchant ships",
        "thing",
        "Merchantmen proud of their port, their cargo or their owner: the Calder Lady, Pride of Wexford, the Golden Bounty, the Saffron Trader, Kessel's Venture.",
    ),
    (
        "warship",
        "Warships",
        "thing",
        "Ships of war: a word to live up to (Resolute, Thunderer), something with teeth (the Iron Wyvern), the fleet's own (the Kingfleet's Vigilant), a realm's fury, or a sovereign of the narrows.",
    ),
    (
        "animal",
        "Horses & animals",
        "thing",
        "Horses, hounds, pets and the ship's cat: Old Biscuit, Duchess, Grey Nell, Sir Pudding, and now and then a Thunderhoof.",
    ),
    (
        "book",
        "Books, scrolls & documents",
        "thing",
        "Books, scrolls and documents: A Treatise on the Tides of Varn, the Ledger of Brother Cael, the Book of Small Mercies, Nine Sermons on Salt.",
    ),
    (
        "item",
        "Magic items & named weapons",
        "thing",
        "Magic items and named weapons: Morrowbite, the Ember Blade; the Widow's Lantern; Ysolde's Mirror; the Weeping Spear.",
    ),
    (
        "battle",
        "Battles & historical events",
        "thing",
        "Battles and history: the Siege of Harrowmere, the Salt Riots, the Long Winter, the War of the Two Crowns, the Kettlebridge Accord.",
    ),
    (
        "festival",
        "Festivals & holidays",
        "thing",
        "Festivals and holidays: Lanternmas, the Feast of First Barley, Drowning Night, the Goose Fair, St Odile's Day, the Blessing of the Boats.",
    ),
]
