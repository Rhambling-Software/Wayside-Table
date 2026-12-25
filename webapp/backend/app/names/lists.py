"""The name lists (#1257): every word the generators join, split by style.

These are the lists the feedback site's names page offered and the owner rated
(``tools/feedback-site/static/names.html``), ported word for word. They were
written for Wayside Table; none is taken from another generator. Each block is an
``ns`` (attribute access over lists), named as on that page.
"""

from types import SimpleNamespace


class Strs(list):
    """A list of words that can be extended in place of JavaScript's concat."""

    def concat(self, other):
        return Strs(list(self) + list(other))


def L(s: str) -> Strs:
    """Words from a whitespace-separated string."""
    return Strs(s.split())


def ns(**kw) -> SimpleNamespace:
    return SimpleNamespace(**kw)


HEARTH = ns(
    first=L(
        "Ald Bern Brand Cen Cuth Dun Ed Eld Folk Gar God Grim Hal Hay Her Rod Lef Mund Ord Os Ran Sig Stan Tid Theod Wal Wig Wil Wulf Wyn Ash Bert Ken Fen Hun Lind Aeld Bryn Dag Eg Frid Tun Ulf"
    ),
    second=L(
        "ric win wald mund stan helm ward frith gar bert red wulf wyn ulf hard lac noth ston fled hild run burga wen mer"
    ),
    place=L(
        "Ash Barrow Birch Black Bram Brook Broad Bur Chal Clay Cold Crow Dun East Elder Fair Fern Fox Gal Gorse Green Hal Hare Haw Heath High Holl Kirk Lang Lark Ley Lin Marsh Mill Moss Nether Oak Orch Pen Quarry Ray Red Rook Rush Salt Sand Sedge Shep Sloe Stain Stoke Thorn Tod Wad Wain West Whit Willow Wold Wren Yar Yew Hob Kettle Nettle Pike Alder Bell Cress Drum Elm Flax Hazel Kel Mallow Pond Rowan Thistle Tansy Wych"
    ),
    psuf=L(
        "ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton more gate holt wood croft dale mere"
    ),
    trade=L(
        "Cooper Fletcher Thatcher Chandler Tanner Fuller Wainwright Sawyer Carter Mason Dyer Tiler Webber Salter Collier Reeve Hayward Bowyer Brewer Cutler Glover Lorimer Napier Pinder Skinner Turner Weaver Wheeler Wright Shepherd Miller Baxter Barker Hooper Kemp Leech Marshall Parker Porter Spicer"
    ),
)
ELF = ns(
    a=L(
        "Ae Ael Al Ali Am An Ar Ari Cae Cal Cel Cir Ela Eli Ely Era Fae Hal Ili Ilu Isa Ith Kae Lae Lia Lir Lua Lyr Mae Mir Nae Nim Nyl Ori Qua Rae Ria Sae Sel Sil Syl Tae Tha Thi Ula Vae Val Ver Yla Ysa Zae"
    ),
    b=[
        "",
        "",
        "",
        "la",
        "li",
        "lo",
        "ra",
        "re",
        "ri",
        "na",
        "ne",
        "ni",
        "tha",
        "the",
        "va",
        "ve",
        "sa",
        "se",
        "ma",
        "me",
        "ya",
        "wa",
        "lu",
        "ry",
        "sha",
        "nae",
        "rie",
    ],
    c=L(
        "el iel ion wen wyn ra rae ith as oth ael ir ys anne ian eth is or ien aer une ise ara orn ial vyr sar thiel lis nor mir nae ree wyth essa ivar"
    ),
    fa=L(
        "Ama Cela Elo Faer Ila Lia Mira Nae Ori Sil Tha Vae Yl Aer Cae Esse Ilv Lor Myr Nyth Quel Rhi Sae Tir Ulv Vael Wyl Zir"
    ),
    fb=L(
        "dor thal vel wyn sae neth ryn lith mae quil sora thil vys aris lune drel fein mor ithe valen"
    ),
)
DWARF = ns(
    a=L(
        "Bal Bar Bel Bor Bram Brun Dag Dal Dor Drav Dun Dur Fal Gar Gor Gral Grim Gud Hal Har Hjal Hor Kar Kel Kor Mag Mor Nal Nor Od Orm Rag Rur Thar Tor Ul Vog Yor Bru Ek Gol Hrom Stur Thrag Ad Bek Durn Gund Hel Kram Skal"
    ),
    b=["", "", "", "", "da", "ri", "go", "ba", "ra", "di"],
    c=L(
        "in ik ur or grim dun rak li nar mek dum ek gar mir ri ol ain uk rin thur bek dal na ra hild dis ga ryn drun mund"
    ),
    ka=L(
        "Stone Iron Deep Anvil Coal Granite Copper Bronze Flint Slate Ember Ash Cinder Gold Silver Basalt Marble Quartz Tin Lead Steel Bright Grey Black Red Under Low High Cold Hearth Rune Shale Ore Salt Gem Garnet Jet Onyx Crag Ridge Vault Brass Chalk Clay Hollow Lantern Moss Mithe Pit Rock Root Seam Smoke Spark Tallow Thunder Torch Umber"
    ),
    kb=L(
        "forge beard hammer delve mantle fist vein helm shield hand brow shaft axe pick tongs bellows heart back stride song keeper wright breaker cutter digger mason born blood guard ward gate hall hold deep seam lode pike mark oath braid crown mug flagon tooth jaw knuckle maul rivet bolt chain kettle lamp"
    ),
)
TOWN = ns(
    pre=HEARTH.place.concat(
        L(
            "Ab Ac Ad Ax Bex Bran Brad Cam Cas Char Cran Dar Dray Ed Ems Ever Fal Fen Gil Glen Gold Ham Hart Hep Hol Ick Ivy Kin Knap Lam Lock Ludd Mar Mel Mor Nan Nor Ock Ot Pad Pel Pol Quen Rad Riv Sal Scar Sef Shil Shor Sib Tam Thur Tor Ul Up Wen Wex Wol Yel"
        )
    ),
    suf=L(
        "ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton more gate holt wood croft dale mere bury chester mouth haven side wold fold lees bridge stow cross hythe ness bourne"
    ),
    lead=L(
        "Upper Lower Nether Great Little Old East West North South Long Kings Abbots Bishops Market"
    ),
    river=L(
        "Wend Arle Colne Darrow Esk Fenn Hale Isk Kenn Lodd Merrow Nene Orrin Pell Quill Rill Severn Tamm Ure Wyle Yarrow Brede Calder Dove Evenlode"
    ),
)
INN = ns(
    adj=L(
        "Golden Silver Copper Iron Crooked Laughing Sleeping Drowned Wandering Lucky Merry Weary Painted Gilded Rusty Lonely Bold Blind Bashful Hungry Thirsty Dancing Singing Whistling Grinning Howling Leaping Limping Jolly Red Green Blue Black White Grey Scarlet Amber Velvet Brass Oaken Hollow Broken Burning Frozen Sunken Hidden Wise Foolish Fat Lean Tall Little Old Young Wild Tame Proud Humble Honest Wicked Sly Hidden Muddy Salty Smoky Gentle Restless Patient Second Last Lost Rolling Stubborn Mended Twisted Wooden Shining Brazen Cheerful Grumbling Sober Tipsy Sleepy Nimble Clumsy Bright Quiet Noisy Silent Spotted Striped Feathered Horned Hooded Crowned Three-Legged One-Eyed Barefoot Bearded Bald"
    ),
    noun=L(
        "Stag Boar Hound Fox Badger Otter Hare Crow Raven Rook Owl Heron Swan Goose Duck Hen Pig Ox Bull Goat Ram Ewe Mare Pony Wyvern Griffin Dragon Mermaid Giant Ogre Gnome Pixie Knight Bishop Abbot Miller Tinker Piper Fiddler Drover Ferryman Sailor Pilgrim Beggar Lantern Kettle Anvil Barrel Tankard Flagon Ladle Spoon Plough Harrow Sickle Wheel Bell Candle Crown Mitre Shield Helm Anchor Compass Quill Thimble Needle Spindle Loom Ladder Bucket Bridge Gate Well Mill Oak Ash Elm Yew Thorn Rose Thistle Acorn Apple Pear Plum Barley Hops Cask Pipe Drum Horn Harp Moon Star Sun Comet Kraken Eel Pike Trout Salmon Badger Weasel Magpie Wren Lark Nightingale Bear Wolf Lion Unicorn Hart Hedgehog Toad Frog Snail Beetle Bee Moth Lamb Calf"
    ),
    num=L("Two Three Four Five Six Seven Nine"),
    keep=L("Rest Hearth Table Lodging Respite Haven Retreat Den Cellar Taproom"),
    owner=[
        "Maudie",
        "Old Tam",
        "Widow Hoskins",
        "Brannock",
        "Fat Jory",
        "Ned",
        "Ellery",
        "Goodwife Pell",
        "Captain Rook",
        "Mother Hale",
        "Dunstan",
        "Ivo",
        "Marrow",
        "Gilly",
        "Bram",
        "Osgood",
        "Tilda",
        "Wynn",
        "Hesketh",
        "Agnes",
        "Corrie",
        "Lame Wat",
        "Big Sal",
        "Teague",
    ],
)

SUN = ns(
    a=L(
        "Al Ama Bel Ca Cor Da Dor Ela Fa Ga Ila Isa Lu Ma Mar Na Ori Pa Ra Ri Sa Sera Ta Te Va Vi Za Ade Bea Ce Fio Gio Li Lo Mi Ne Po Ro Si To"
    ),
    b=L(
        "dri lio mira nzo rena sario sia tina varo vello lena nara cino dora rico seo bella dino fino lessa mero nita rina sandro tessa vina zio lia mona"
    ),
    fa=L(
        "Bel Cor Mon Ser Val Ros Fal Tor Cas Lor Mar Pal Ves Cal Dor Fen Lan Mer Ren San Tal Ver Ard Bran Cer Mir Ost Sol"
    ),
    fb=L(
        "vara sano tessa rino mira dola cante ventura riano lanza vello dina sola mara fiore nesca rossi tani vento"
    ),
    house=L("ezzi etti ani ucci ino ari esi olli"),
)
NORTH = ns(
    a=L(
        "As Bjor Dag Frey Grim Hal Ing Jor Kol Rag Sig Sol Stein Ulf Vig Yr Arn Brin Ed Fin Geir Hrafn Ket Odd Run Sven Tor Ast Bryn Gunn Hild Ragn Sif Thyr Ylv"
    ),
    b=L(
        "a ar dis gerd hild ir mund olf rik run stein ulf vald bjorn brand dan fast leif mar ra unn"
    ),
    ea=L(
        "Crow Long Salt Grey Iron Red Storm Frost Sea Wolf Raven Ash Bright Broad Black Quiet Swift Hard"
    ),
    eb=L(
        "Eye Oar Beard Hand Sail Helm Tooth Cloak Song Axe Brow Foot Tongue Heart Shield Mane"
    ),
)
HALF = ns(
    a=L(
        "Ad Bel Bil Bram Cal Cob Dil Ed Fen Fil Gil Ham Hob Jas Kit Lil Lob Mag Mer Mil Mol Nel Nod Od Pip Pol Ros Tam Tod Wil Bun Dot Fern Hal Ivy Jory Lark Min Pell Rue"
    ),
    b=L("bo by dy mo nie pin rie ta to wick kin la pa"),
    fa=L(
        "Apple Bramble Burrow Butter Clover Copper Hay Honey Kettle Meadow Puddle Thistle Tumble Under Warm Wheat Barley Mossy Pepper Bracken Cobble Dapple Elder Goodly Hollow Lantern Merry Nettle Oat Plum Quill Rush Sorrel Tea"
    ),
    fb=L(
        "bottom foot hill bank brook dew wick bury leaf ford down gate field cake button pot well hedge garden"
    ),
)
GNOME = ns(
    a=L(
        "Bim Bod Dim Fen Fiz Gim Jeb Kib Lim Nim Pim Quib Tib Wig Zan Bix Dob Fip Glim Nob Orli Pell Rin Sni Tock Uli Wim Yib Zib Ali"
    ),
    b=["", "", "", "ble", "bo", "dle", "li", "na", "ni", "pi", "ra", "ti", "wi", "zi"],
    c=L("bik dle kin lin nock ple sy wick zle dy go mo net pin ri tle"),
    fa=L(
        "Cog Gear Spark Fizzle Tinker Copper Whistle Bright Quick Sprocket Puzzle Glimmer Pebble Thimble Button Clock Lantern Wobble Twist Sparkle"
    ),
    fb=L(
        "bottle spring wick spindle button whirl knob gadget pocket loop wheel cap toggle bell pin widget"
    ),
)
ORC = ns(
    a=L(
        "Ag Bag Dug Gash Grok Gul Hur Kag Krug Lug Mak Mog Nar Org Rok Shag Thrak Ug Urz Vak Yag Zog Bruk Drak Gor Hosh Kor Mor Rag Skar Tor Ur Vor"
    ),
    b=["", "", "a", "u", "o"],
    c=L("ak ash ug ul ok ar gash nak rug rim mash za gor dush"),
    fa=L(
        "Bone Blood Black Iron Red Skull Tusk Ash Stone Grim Rot Storm Ember Scar Broken Night Thunder Wolf"
    ),
    fb=L(
        "biter cleaver fang fist gut jaw maw ripper splitter tooth hide horn eye crusher back howl"
    ),
)
GOB = ns(
    a=L(
        "Bik Bog Dib Drik Fiz Gab Gik Grib Jik Kip Krik Mib Nix Pog Rik Sniv Snik Tak Vix Yip Zib Zik Bub Fip Gop Lix Nib Pip Rax Skiv Tib Wix"
    ),
    b=["", "", "ka", "kle", "le", "nik", "ny", "sik", "ter", "wig", "zle", "bit"],
    fa=L(
        "Rat Mud Rust Toad Grub Moss Bat Rag Soot Mold Slug Tin Pot Puddle Worm Mouse Beetle Cabbage Button Spoon"
    ),
    fb=L(
        "biter nose kicker licker picker snatcher stew tail toes ears grin sniffer chewer catcher nibbler poker"
    ),
)
REALM = ns(
    root=L(
        "Ald Bel Cael Dorv Esk Fal Gavr Hesp Ilth Kor Lor Mar Nor Orv Pell Quor Rav Sel Tal Ulm Vel Wyr Zar Ber Cor Drav Ever Gal Ist Kest Lyth Merr Ost Ruv Thal Vash"
    ),
    suf=L("ia ane ovia mark land ith ara orra esse ica en avar oth ince ion umbra"),
    form=[
        "The Kingdom of %",
        "The Free Cities of %",
        "The Principality of %",
        "The Holy See of %",
        "The Grand Duchy of %",
        "The Republic of %",
        "The % Isles",
        "The Empire of %",
        "The Free State of %",
    ],
)

# Settlements by size. Villages keep the plain land endings; towns
# add a market, a bridge or a river; cities draw on older, shorter roots.
VILLAGE = ns(
    suf=L(
        "ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton holt wood croft dale mere stow bourne lees"
    ),
    lead=L("Little Nether Upper Lower Over Long"),
    tail=L("Green End Cross Heath Common Bottom Hill"),
)
TOWNS = ns(
    suf=L(
        "ford wick ham ton bury bridge gate field worth stead minster mouth borough cester"
    ),
    lead=L("Market Kings Great East West North South Long Bishops Abbots"),
    tail=L("Bridge Cross Market Regis"),
)
CITY = ns(
    old=L(
        "Ald Ast Bel Cal Cor Dun Esk Har Ist Kel Lun Mar Nor Ost Rav Sar Tam Thur Vel Wex Bran Carr Dor Glas Hol Mer Ambr Corv Sard Tarr Ulm Yor Arv Bryn Cael Dov Elm Fenn Gar Hav Ivr Jor Kest Lind Mord Nev Orl Pen Rhos Sel Tav Wyn Ard Bell Caer Dras Eld Fal Heb Lund Myr Quen"
    ),
    end=L(
        "den don mere chester caster minster bury mouth haven gate wick ford rick wyn burgh stow holm thorpe wold ster ton"
    ),
    crown=L("Kings Queens Crown High Over Star Gold Silver"),
    seat=L("reach gate haven mere hold spire bridge crest moor"),
    old2=L("Old Great"),
)
TAVERN = ns(house=L("Alehouse Taproom Tavern Cellar Ale-Cellar"))
LODGE = ns(
    who=L(
        "Wayfarer Traveller Pilgrim Drover Carter Rider Shepherd Sailor Merchant Ferryman Packman Tinker Wanderer Herald Pedlar Bargeman Courier Mason Drummer Fiddler Ploughman Weaver"
    ),
    rest=L("Rest Repose Respite Welcome Lodging Retreat Hearth Pillow Comfort Haven"),
    house=L(
        "Post Toll Mill Ferry Coach Granary Dairy Forge Bell Chapter Wool Hay Malt Gate Bridge"
    ),
    # Already houses: these become inns, never "the Old Manse House".
    seat=L("Priory Grange Manse Abbey Rectory Vicarage"),
    road=[
        "Mile Gate",
        "Crossroads",
        "North Road",
        "Bridge End",
        "Ford",
        "Pass",
        "Saltway",
        "Drove Road",
        "Ridgeway",
        "High Road",
        "King's Road",
        "Ferry",
        "Hilltop",
        "Turnpike",
        "Old Bridge",
        "Fivefold Cross",
        "Low Road",
        "Coast Road",
    ],
    stop=[
        "Inn",
        "Waystation",
        "Posting House",
        "Coaching Inn",
        "Halt",
        "Hostelry",
        "Lodging House",
    ],
    keep=[
        "Coaching Inn",
        "Hostelry",
        "Lodging House",
        "Boarding House",
        "Guest House",
        "Inn",
        "Lodgings",
    ],
    place=L("Lodge Inn Arms"),
)

# Landscape by kind: each its own words, so a forest never yields
# Falls and a cave never Downs.
FOREST = ns(
    adj=L(
        "Whispering Tangled Old Deep Dark Green Grey Silent Hollow Mossy Wild Bramble Gloaming Withered Lantern Crow Wolf Hart Owl Fox Sleeping Shadowed Thorn Elder Bitter Cold Ancient Weeping Moth Hunter's Shepherd's Charcoal Red Golden"
    ),
    feat=L("Wood Woods Forest Greenwood"),
    named=L("Forest Forest Wood Wood Woods"),
)
MOUNTAIN = ns(
    adj=L(
        "Grey Iron Broken Frost Storm White Bitter Eagle Raven Old Cold Thunder Cloud Sentinel High Lonely Bald Red Black Hollow Windy Jagged Sleeping Weeping Crooked Blue Shepherd's Hermit's"
    ),
    feat=L(
        "Peak Peaks Fells Hills Tor Crags Pike Spire Ridge Heights Fell Mountains Teeth Spine Horn Needle Knoll Highlands Edge Brow Crag"
    ),
    who=[
        "Giant's",
        "Crone's",
        "King's",
        "Widow's",
        "Old Man's",
        "Hermit's",
        "Dragon's",
        "Bishop's",
        "Shepherd's",
        "Witch's",
        "Wyrm's",
        "Saint's",
    ],
    part=L(
        "Tooth Chair Crown Thumb Seat Back Knuckle Spine Brow Fist Anvil Table Grave"
    ),
    named=L("Fells Hills Pike Tor Fell Edge Crags"),
    mount=L(
        "Arren Brannoch Carrow Dunmore Fellan Gorran Harrow Ister Kellan Loddon Mardale Orrin Pellam Sorrow Thane Ulden Varrow Wendle Corrie Ashmore Bryndle Caddon Eskin Grimmond Haldor Kestrel Morven Ravel Skelling Vellan"
    ),
)
CAVE = ns(
    adj=L(
        "Echoing Weeping Glittering Black Blind Drowned Crystal Bone Hollow Whispering Dripping Sunless Shivering Forgotten Lightless Sleeping Grinning Bottomless Singing Cold Red Glow-worm Salt Silver"
    ),
    feat=L(
        "Caves Cavern Caverns Delve Deeps Pit Grotto Hole Halls Tunnels Warren Undercroft Depths Underhalls Chasm Dark Throat Gullet Mine Galleries"
    ),
    who=[
        "Wyrm's",
        "Goblin",
        "Troll's",
        "Bat",
        "Giant's",
        "Miner's",
        "Smuggler's",
        "Hermit's",
        "Bear's",
        "Witch's",
        "Dead Man's",
        "Kobold",
    ],
    part=L("Mouth Lair Den Hole Throat Gullet Hollow Halls"),
    named=L("Caves Hole Delve Pit Caverns Mine"),
)
WATER = ns(
    adj=L(
        "Silver Weeping Crow Still Bright Black Mirror Laughing Cold Sleeping Drowned Grey Green Whispering Glass Hollow Swan Heron Otter Lantern Moonlit Thundering Singing White Bitter Lady's Maiden's"
    ),
    river=TOWN.river.concat(
        L(
            "Ashbourne Brennet Cale Dunnet Elver Fallow Glynn Harle Ister Kell Leven Marle Nidd Otter Ribble Swale Teme Usk Wenn"
        )
    ),
    lake=L("Mere Pool Tarn Lake"),
    fall=L("Falls Falls Cascade"),
    # Bare in front of Lake or Tarn: "Heron Lake", never "The Heron Lake".
    bare=L(
        "Heron Swan Otter Crow Mirror Silver Glass Still Kingfisher Reed Willow Black Grey Long"
    ),
)
COAST = ns(
    adj=L(
        "Salt Grey Drowned Gull Seal Storm Sunken Bright Restless Shingle Kelp Wrack Weeping Black White Broken Lantern Whale Bitter Cold Crab Heron"
    ),
    who=[
        "Wreckers'",
        "Smugglers'",
        "Widow's",
        "Mermaid's",
        "Sailor's",
        "Pilot's",
        "Fisherman's",
        "Drowned Man's",
        "Giant's",
        "Lady's",
    ],
    feat=L(
        "Bay Cove Strand Shore Sands Point Head Reach Sound Shallows Reef Shoals Cliffs Rocks Firth Skerries Spit Bight Inlet"
    ),
    named=L("Bay Cove Point Head Sands Sound Strand"),
    # Bare in front: "Heron Bay", "Gull Point".
    bare=L(
        "Heron Gull Seal Crab Whale Kelp Shingle Salt Storm Lantern Tern Cormorant Otter Black White Grey Red"
    ),
    bare_feat=L("Bay Cove Point Head Sands Strand Rocks Reef Spit Sound"),
    sea=L("Sea Narrows Straits Deep Gulf"),
    sea_adj=L(
        "Grey Bright Restless Cold Bitter Sunless Shining Narrow Northern Southern Eastern Western Inner Outer Broken Glass Silver Drowned"
    ),
)
WILD = ns(
    adj=L(
        "Whispering Grey Broken Weeping Shivering Black Sunken Lantern Crow Winter Bitter Long Mist Red Gloam Lost Howling Sleeping Burnt Bone Amber Moth Quiet Pale Green White Wide Endless Windy Golden Drowned Heather Curlew"
    ),
    feat=L(
        "Fen Fens Marsh Mire Moor Moors Heath Downs Steppe Plain Plains Barrens Flats Levels Wold Wolds Bog Moss Waste Meadows Lea Carrs Saltings"
    ),
    named=L("Moor Fen Heath Downs Levels Marsh Mire Common Wold Flats"),
)

# Organisations, split three ways.
GUILD = ns(
    trade=L(
        "Lamplighters Ropemakers Bookbinders Cartographers Glassblowers Ferrymen Bellfounders Apothecaries Scriveners Chandlers Masons Vintners Weavers Tanners Clockmakers Locksmiths Gravediggers Tinkers Rat-catchers Stonecutters Smiths Coopers Fletchers Bowyers Wheelwrights Shipwrights Carpenters Joiners Thatchers Brewers Bakers Butchers Fishmongers Goldsmiths Silversmiths Jewellers Dyers Fullers Cordwainers Saddlers Glovers Cutlers Armourers Potters Tilers Plasterers Millers Carters Drovers Innkeepers Physicians Midwives Scribes Hatters Tailors Furriers Limners Minstrels Heralds Couriers Moneychangers Bargemen Pilots Lacemakers Perfumers Printers Engravers Brickmakers Saltboilers Wainwrights Shepherds Herbalists Alchemists"
    ),
    hall=L("Hall House Lodge"),
    honour=[
        "Honourable Fraternity",
        "Ancient Fellowship",
        "Free Brotherhood",
        "Worthy Sisterhood",
        "Mystery",
        "Honest Company",
        "United Society",
    ],
)
SOCIETY = ns(
    adj=L(
        "Silent Crimson Ashen Gilded Hidden Iron Silver Last Unbroken Grey Patient Sleepless Ninefold Seventh Veiled Golden Morning Wandering Copper Thorned Quiet Black Open Second Pale Waking Burning Hollow Twelvefold Nameless Sunless Unseen Faithful Watchful Weeping Undying"
    ),
    noun=L(
        "Hand Circle Lantern Rose Key Quill Compass Thorn Star Eye Coin Anchor Crown Chain Candle Mask Feather Sword Owl Wheel Tower Bridge Oak Sparrow Knot Lamp Veil Gate Mirror Serpent Hourglass Lily Raven Flame Seal Scale Thread Moth Door"
    ),
    group=L(
        "Circle Lodge Covenant Brotherhood Sisterhood Fellowship Society Watch Concord Syndicate Assembly Chapter Conclave Cabal Brethren Hand Court Choir Vigil"
    ),
    who=[
        "Knights",
        "Keepers",
        "Children",
        "Wardens",
        "Servants",
        "Brothers",
        "Sisters",
        "Watchers",
        "Daughters",
        "Friends",
        "Seekers",
        "Heirs",
    ],
)
COMPANY = ns(
    given=L(
        "Tilda Bram Agnes Hask Nan Osgood Wynn Ivo Gilly Maudie Teague Corrie Ned Jory Ellery Hesketh Dunstan Bryony Annis Corin Pell Kit Dot Hob Mab Wat Hal Sal Bess Tam Ada Edda Gerda Ulric Mother Hale Ruth Abel Cass Fen Lark Mags Orrin Pip Rosie Seth Til Win"
    ),
    shop=[
        "Bakehouse",
        "Smithy",
        "Forge",
        "Pie Shop",
        "Cookhouse",
        "Chophouse",
        "Eating House",
        "Apothecary",
        "Chandlery",
        "Workshop",
        "Mill",
        "Bakery",
        "Dairy",
        "Butchery",
        "Bookshop",
        "Curios",
        "Remedies",
        "Cobblery",
        "Tailoring",
        "Pottery",
        "Brewhouse",
        "Cheesery",
        "Saddlery",
        "Ropewalk",
        "Smokehouse",
        "Laundry",
        "Bathhouse",
        "Stables",
        "Herbary",
        "Tea Room",
    ],
    tag=L(
        "Copper Brass Iron Blue Red Green Golden Silver Crooked Bent Rusty Lucky Little Old Busy Honest Merry Black White Painted"
    ),
    thing=L(
        "Kettle Needle Anvil Door Lantern Spoon Ladle Bell Barrel Hammer Thimble Wheel Bucket Candle Bottle Loaf Horseshoe Key Pot Scale"
    ),
    kin=[
        "& Sons",
        "& Daughters",
        "& Kin",
        "Brothers",
        "Sisters",
        "& Family",
        "& Nephews",
        "& Heirs",
    ],
    works=L(
        "Ironworks Brewery Mill Tannery Ropeworks Glassworks Foundry Pottery Dyeworks Quarry Boatyard Distillery Sawmill Saltworks Brickworks Printworks Tileworks Smelting Wool-Mill Bellfoundry Cooperage"
    ),
    calling=L(
        "Ironmongers Brewers Vintners Chandlers Coopers Tanners Ropemakers Drapers Moneylenders Carriers Shipwrights Builders Millers Masons Glaziers Printers Bookbinders Apothecaries Clockmakers Cartwrights Smiths Saddlers Victuallers Haulers Merchants Factors Goldsmiths Bankers Undertakers Surveyors"
    ),
    big=[
        "Trading Company",
        "Shipping Company",
        "Mercantile Company",
        "Carrying Company",
        "Mining Company",
        "Bank",
        "Salt Company",
        "Timber Company",
        "Wool Company",
        "Spice Company",
        "Insurance Society",
        "Canal Company",
        "Packet Company",
        "Iron Company",
        "Grain Company",
        "Land Company",
    ],
    house=L("Shipping Trading Banking Mercantile Holdings Freight Exchange"),
    region=[
        "Eastreach",
        "Westmarch",
        "Northvale",
        "Southfold",
        "Saltmarsh",
        "Greyvale",
        "Highmoor",
        "Silverwater",
        "Three Rivers",
        "Coastward",
        "Midland",
        "Fenland",
        "Ironhills",
        "Seven Ports",
        "Inner Sea",
        "Riverlands",
        "Hollowmere",
        "Stormcoast",
        "Amberlands",
        "Westwater",
    ],
    royal=["Royal", "Chartered", "Honourable", "Free", "United", "Crown"],
    merc=L(
        "Grey Black Iron Red Gilded Lantern Broken Last Ninefold Wandering Ashen Silver Thorned"
    ),
)

# Ships by class.
BOAT = ns(
    owner=L(
        "Nan's Tam's Bess's Jory's Corrie's Hob's Gilly's Pell's Wat's Mags's Kit's Ned's Ruth's Abel's Fen's Sal's Dunny's Hesk's Ollie's Peg's Rab's Sim's Tib's Wenna's"
    ).concat(["Old Tam's", "Mother Hale's", "Big Sal's", "Grey Nan's"]),
    craft=L(
        "Shrimper Skiff Dory Punt Smack Wherry Coble Dinghy Jolly Lugger Cockle Ketch Barge Ferry Coracle Trawler Keel Crabber Oyster-boat Lighter"
    ),
    given=L(
        "Dorothy Kitty Annie Molly Betsy Polly Sally Lizzie Hattie Nellie Rosie Maggie Jenny Lottie Tilly Effie Daisy Peggy Ada Bonnie Clara Dolly Edie Flora Gracie Ivy Lula Mabel Nancy Ruby Sadie Winnie"
    ),
    second=L(
        "May Rose Ann Bell Jane Grace Lou Kate Belle Ellen Marie Joy Dawn Fay Lee Beth"
    ),
    small=L(
        "Wren Minnow Sprat Dabchick Tern Moorhen Linnet Puffin Robin Shrimp Winkle Perch Gudgeon Dipper Kittiwake Sandpiper Teal Coot Stickleback Mayfly Grebe Plover Whelk Limpet Smelt Dunlin Bunting Finch Swift Martin"
    ),
    homely=[
        "Good Hope",
        "Fair Wind",
        "Patient Heron",
        "Second Chance",
        "Quiet Morning",
        "Plain Sailing",
        "Kind Tide",
        "Lucky Dip",
        "Small Mercy",
        "Warm Hearth",
        "Homeward",
        "Mended Net",
        "Full Creel",
        "Early Riser",
        "Dawn Breeze",
        "Snug Harbour",
    ],
)
MERCHANT = ns(
    port=TOWN.pre,
    kind=L("Trader Merchant Packet Queen Lady Star Maid Rose"),
    hold=L("Trader Queen Lady Star Maid Packet Venture"),
    goods=L(
        "Bounty Venture Fortune Plenty Harvest Promise Enterprise Endeavour Prosperity Profit Abundance Providence Ledger Charter Commerce"
    ),
    adj=L(
        "Golden Silver Gilded Honest Laden Prosperous Fair Steady Swift Generous Thrifty Patient Lucky Rich"
    ),
    cargo=L(
        "Spice Salt Wool Amber Silk Tea Grain Copper Timber Wine Pepper Indigo Ivory Saffron"
    ),
    owner=[
        "Marrow's",
        "Kessel's",
        "Grey Nan's",
        "Captain Fell's",
        "Bryony's",
        "Hask's",
        "The Widow's",
        "Corin's",
        "Annis's",
        "Merrow's",
        "Vane's",
        "Ostbridge's",
    ],
    owned=L("Fortune Pride Promise Luck Daughter Hope Wager Venture Bounty Charm"),
)
WARSHIP = ns(
    virtue=L(
        "Resolute Vigilant Thunderer Indomitable Relentless Defiance Retribution Sovereign Avenger Implacable Intrepid Formidable Valiant Tempest Warden Sentinel Undaunted Unyielding Dauntless Vengeance Reprisal Fearless Steadfast Ardent Invincible Majestic Triumph Glory Conqueror Guardian"
    ),
    beast=L(
        "Wyvern Gryphon Kraken Leviathan Basilisk Manticore Hydra Wolfhound Harrier Goshawk Lion Bear Wolf Shark Falcon Dragon Boar"
    ),
    fierce=L(
        "Iron Black Red Grey Storm Thunder Burning Howling Roaring Crimson Bloody Ash Steel"
    ),
    fleet=["Kingfleet's", "Queen's", "Crown's", "Realm's", "Admiral's"],
    lone=L(
        "Wyvern Gryphon Kraken Leviathan Basilisk Manticore Hydra Wolfhound Harrier Goshawk Peregrine Lamprey"
    ),
    wrath=L("Fury Wrath Shield Sword Lance Hammer Vengeance Fist Spear Answer"),
    waters=L("Narrows Straits Marches Isles Deep Reach Sound Capes"),
)

# More peoples: Pathfinder 2e's kobolds, leshies, catfolk,
# ratfolk, kitsune and tengu; 5e's dragonborn and tieflings. Each its own
# invented sound; none of the rulebooks' example names (see PUBLISHED in filters.py).
KOBOLD = ns(
    a=L(
        "Ik Yip Zek Kri Tak Vex Snik Rax Mik Drik Kesk Yark Zib Grik Nix Tix Kav Rek Sik Pix Vik Zar Kip Yix Ark Tek Skri Ezk Ripp Vrik"
    ),
    b=["", "", "", "a", "o", "i", "ka", "ra", "zi", "ko", "ix", "ak"],
    fa=L(
        "Coal Spark Copper Ember Flint Rust Soot Ash Scale Pebble Tin Cinder Glimmer Shard Chalk Gravel Tallow Bright Quick Sharp"
    ),
    fb=L("tail claw scale snout digger trap fang eye tooth tongue horn crest"),
    warren=L(
        "Ember Copper Deep Crooked Glitter Smoke Hidden Low Rust Flint Bright Soot"
    ),
    den=L("Warren Clutch Delve Burrow Tunnels Nest"),
)
LESHY = ns(
    a=L(
        "Moss Fern Bramble Thistle Clover Acorn Burr Sorrel Briar Willow Reed Rush Bracken Tansy Yarrow Nettle Lichen Mallow Hazel Poppy Sedge Teasel Vetch Cress Spore Bloom Root Seed Pip Gourd Thorn Leaf Bud Fennel Sage Ivy Hops"
    ),
    b=L("ling let kin wick wisp rill bell dew tuft sprig curl knot sap tumble"),
    grove=L(
        "Hollow Quiet Mossy Silver Old Sunlit Misty Green Whispering Little Deep Tangled"
    ),
    place=L("Glade Grove Dell Thicket Copse Hedge Meadow Garden Bank"),
)
CAT = ns(
    a=L(
        "Mir Pur Sha Tal Kesh Rir Nya Sel Mau Rua Fey Lir Sor Tib Ash Zir Yar Hes Kir Ves Ama Lio Suri Tey Nim Ollo Pash Ree"
    ),
    b=L("ra ri ru sha ssa ren rin lo mi wen ka sa la ti ya ne"),
    fa=L(
        "Quick Soft Bright Long Silent Sun Moon Swift Keen Sharp Warm Night Dawn Tall Dust Amber Gold Shadow High Still"
    ),
    fb=L("Ear Step Paw Whisker Tail Eye Claw Stride Song Leap Pounce Watch Purr Coat"),
)
RAT = ns(
    a=L(
        "Skit Nib Pell Tik Riv Squib Mott Chit Wix Dax Pip Zel Kik Sniv Nim Tes Vik Quil Fen Gib Mik Nuz Ros Sib Tam Wim Yit Zap Drib Lok"
    ),
    b=["", "", "", "et", "ik", "a", "o", "le", "en", "ie", "ly"],
    fa=L(
        "Rag Tin Copper Button Crumb Cheese Wire Rivet Gear Ledger Coin Candle Scrap Nut Thimble Spool Brass Bottle Hatch Bolt"
    ),
    fb=L(
        "picker counter finder tinker nose whisker tail runner stack hoard sniff fix trade grab nibble"
    ),
)
KITSUNE = ns(
    a=L(
        "A Ha Ka Ki Ko Mi Na Ri Sa Shi Su Ta To Yu Yo Ai Chi Fu Hi Ma Mo No Ru Se Tsu Wa Ke O Ya"
    ),
    b=L("ki ko mi na ne ri ru sa shi ta ya yo zu e ka ho to me"),
    c=["", "", "", "ko", "mi", "ne", "ru", "ka", "ri"],
    fa=L(
        "Silver Amber Moon Ember Mist Plum Cinder Snow Copper Ash Willow Lantern Dusk Russet Pale Frost Gold Smoke"
    ),
    fb=L("tail brush whisker veil grin step bell"),
)
TENGU = ns(
    a=L(
        "Kra Kaw Ruk Tor Shi Ka Ko Ra Gek Ten Yat Kag Sab Ash Cor Vey Rav Kek Tsu Hak Riv Sok Kiri Sho Yak"
    ),
    b=L("o a u ek ik ri ro ka ku ta ki ra"),
    fa=L(
        "Sharp Black Storm Iron Wind Quick Cloud High Bright Ink Night Grey Rain Thunder Crooked"
    ),
    fb=L("beak wing feather talon eye cry gale quill plume"),
)
DRAGON = ns(
    a=L(
        "Ar Bal Dra Gher Kri Ned Pan Rho Sham Tor Vor Zor Ash Bri Dar Hes Kav Nal Sor Thav Yar Kor Rha Sul Vex Ix Ul Qor Jor Sev"
    ),
    b=L("ash ra dar esh ix ak nar vash thar zar inn ys ok ul ir ath os"),
    ca=L("Vor Thal Kesh Dur Zan Har Mor Sev Tor Rax Qor Bel Gra Ix Ul Sar Vel Drak"),
    cb=L("an ar ix or esh ur"),
    cc=L("thar dor vax mir das kal zir nok rath ion vash ul"),
)
TIEF = ns(
    a=L(
        "Ak Ar Bal Dam Ek Kal Lev Mal Mor Ner Orth Ral Zer Ash Cri Dez Iri Kas Mel Nem Ori Ros Sev Ves Zev Hal Inv Lyr Thar Vel"
    ),
    b=L("aris ia ion ys ax iel on eth ara ira os ius ena ith osh ael ix"),
    virtue=L(
        "Hope Torment Sorrow Ember Despair Grace Mercy Patience Silence Vigil Wander Ruin Glory Temperance Ardour Fortune Solace Rue Reverie Penance Gall Want Lament Promise Weary Ash"
    ),
)

# Noble houses: a name, a seat from the settlements, a short motto.
HOUSE = ns(
    noble=L(
        "Varr Ald Cor Dav Est Fal Gav Har Isk Kel Lor Mar Nor Orl Pell Rav Sev Tal Vane Wyr Bel Carr Dun Ever Gwyn Hal Ister Mor Ost Rhen Sar Thorn Ulm Vey"
    ),
    end=L("o en ard ell ane ery ett ion is ow ick ard"),
    verb=L(
        "Hold Endure Remember Rise Watch Stand Prevail Abide Kindle Serve Keep Return Answer Burn Wait Build"
    ),
    verbs=L(
        "Remembers Endures Rises Watches Holds Burns Waits Returns Answers Keeps Stands"
    ),
    noun=L(
        "Flame Oath Tide Stone Iron Salt Blood Crown Root Star Wing Storm Gate Sword Bread Ledger Hearth Lantern Oak River Sea Wolf Ash Frost Bell"
    ),
    adj=L(
        "Watchful Unbowed Faithful Steadfast Patient Unbroken Silent Bright True Ready Unyielding Constant Loyal Fearless Quiet Rooted"
    ),
    adv=L("Ever Always Still Yet Never"),
)
# Deities and saints.
DEITY = ns(
    a=L(
        "A Be Ca Da E I Ka La Ma Na O Pe Ra Sa Ta U Va Ze Al Mo Or Ilu Hes Thy Ae Yse Bra"
    ),
    b=L("sha ra la thos mir rion nel dra ven lis bar ma tus wen dor ria nos the"),
    thing=L(
        "Lantern Oath Tide Seed Storm Bread Key Hearth Harvest Grave Dawn Dusk Road Forge Loom Plough Wheel Ember Bell Mirror Coin Thread Gate Bough"
    ),
    doer=L(
        "Bearer Keeper Turner Sower Breaker Binder Mender Warden Giver Singer Walker Weaver Reaper Kindler Teller Opener"
    ),
    epithet=L("Lady Lord Mother Father Keeper Queen King Watcher Maiden Smith"),
    realm=[
        "Locks",
        "Crossroads",
        "Harvests",
        "Lost Things",
        "Hearths",
        "Tides",
        "Debts",
        "Thresholds",
        "Second Chances",
        "Wells",
        "Bridges",
        "Lanterns",
        "Orchards",
        "Small Mercies",
        "Long Roads",
        "Fair Weather",
        "Bees",
    ],
    of=[
        "Long Roads",
        "Crossroads",
        "Last Harvest",
        "Second Chances",
        "Small Mercies",
        "Open Door",
        "Quiet Hearth",
        "Turning Tide",
        "Lost Things",
        "Deep Wells",
        "Far Shore",
        "Burning Field",
        "Last Light",
        "First Frost",
        "Kept Promise",
        "Empty Cradle",
    ],
    adj=L(
        "Patient Kind Watchful Merciful Silent Bright Weeping Laughing Wandering Blind Faithful Lame Gentle Stern"
    ),
    saint=L(
        "Odile Brannoc Hesta Wenna Corin Ivo Petra Ysolde Edwy Gilda Elfled Osric Tamsin Aldo Bertil Cuna Dwyn Esme Fenna Gwil Hild Ione Jory Kenna Lull Maud Nenna Orrin Pell Rowan Sab Tobit Una Vesna Wyn"
    ),
    seat=L(
        "Ford Well Bridge Crossing Lantern Hill Gate Mill Shore Orchard Ferry Spring Marsh Beacon Hearth Road"
    ),
)
# Streets, districts and landmarks.
STREET = ns(
    trade=L(
        "Tanner Cooper Baker Butcher Fuller Dyer Weaver Chandler Mason Potter Smith Miller Carter Draper Glover Cutler Saddler Hatter Brewer Vintner Fletcher Bowyer Scrivener Tinker Ferryman Ropemaker Candlemaker Fishmonger Goldsmith Cobbler Barber Wheelwright"
    ),
    way=L("Row Lane Street Yard Alley Walk Court Steps Close Wynd Passage Hill"),
    gatew=L(
        "Salt Hay Corn Wool Fish Horse Cattle Iron Bell North South East West King's Queen's Old Water River Bridge Mill"
    ),
    gatek=L("gate market cross"),
    hall=L("Yard Hall Square Steps"),
    old=L("Old New"),
    building=[
        "Exchange",
        "Customs House",
        "Corn Hall",
        "Assizes",
        "Mint",
        "Granary",
        "Gaol",
        "Ropewalk",
        "Shambles",
        "Guildhall",
        "Tollhouse",
        "Wool Hall",
        "Almshouses",
        "Barbican",
        "Bridge",
        "Watchtower",
        "Clock Tower",
        "Bathhouse",
        "Theatre",
        "Fish Market",
        "Counting House",
    ],
    quarter=L(
        "Lantern Low High Old Tanners' Weavers' Saltwater River Bell Copper Harbour Chapel Market Crooked Ash Dock Temple Garden"
    ),
    ward=L("Quarter Ward Side End Reach Rise"),
)
# Temples and shrines.
TEMPLE = ns(
    adj=L(
        "Quiet Weeping Silver Lantern Sleeping Patient Open Hidden Morning Evening Drowned Golden Little Old Green Broken Faithful"
    ),
    place=L(
        "Ford Well Bridge Crossing Hill Gate Mill Shore Orchard Ferry Spring Grove Stone Oak Spring Hearth Road Marsh"
    ),
    house=L(
        "House Hall Sanctum Chapel Abbey Priory Shrine Temple Cloister Oratory Kirk Minster"
    ),
    lamp=L("Lantern Candle Bell Lamp Ember Bread Key Hearth Wheel Lily Star Moon Sun"),
)
# Books, scrolls and documents.
BOOK = ns(
    form=[
        "A Treatise on",
        "A Short Account of",
        "A True History of",
        "Notes on",
        "Observations upon",
        "A Concordance of",
        "A Brief Defence of",
        "Reflections on",
        "A Practical Guide to",
        "Lectures on",
        "A Refutation of",
        "An Inquiry into",
    ],
    topic=[
        "the Tides",
        "the Lesser Stars",
        "Bees and Their Keeping",
        "the Old Roads",
        "the Nature of Oaths",
        "Salt and Its Uses",
        "the Breeding of Hounds",
        "Bells and Their Founding",
        "the Uncounted Dead",
        "Weather Signs",
        "the Customs of the Fen",
        "Locks and Their Picking",
        "Small Gods",
        "the Moon's Quarters",
        "Wells and Water-Finding",
        "Herbs of the Hedgerow",
        "Ciphers",
        "Debts and Their Collection",
        "the Northern Tongue",
        "Lanterns",
        "the Making of Maps",
        "Shipwrecks",
        "the Rights of Ferrymen",
        "Sleep and Dreaming",
    ],
    of=L(
        "Varn Esk Calder Merrow Wexmoor Ostmere Hollin Brede Arle Kettlebridge Dunmere Saltwick Tamworth Ashcombe Harrowmere"
    ),
    keeper=[
        "Ledger",
        "Journal",
        "Almanac",
        "Bestiary",
        "Herbal",
        "Commonplace Book",
        "Logbook",
        "Casebook",
        "Daybook",
        "Psalter",
        "Register",
        "Testament",
        "Sermons",
        "Letters",
        "Confessions",
        "Recipes",
        "Last Will",
    ],
    placed=[
        "the Tides",
        "the Old Roads",
        "the Lesser Stars",
        "the Wells",
        "the Bells",
        "the Saints",
        "the Kings",
        "the Winds",
        "the Ferries",
        "the Mines",
        "the Lighthouses",
        "the Guilds",
        "the Hill Forts",
    ],
    who=[
        "Brother Cael",
        "Sister Wenna",
        "Old Maudie",
        "Captain Fell",
        "Mistress Hale",
        "Abbot Osric",
        "Doctor Ivo",
        "the Widow Pell",
        "Master Brannoc",
        "Lady Ysolde",
        "the Ferryman",
        "Father Aldo",
        "a Lamplighter",
        "the Hermit of the Fells",
        "Magister Corin",
    ],
    book=L(
        "Book Codex Scroll Grimoire Chronicle Canticle Roll Folio Tablets Testament"
    ),
    bookof=[
        "Hours",
        "Ashes",
        "Tides",
        "Small Mercies",
        "Lost Keys",
        "Bells",
        "Thresholds",
        "Quiet Hours",
        "Hollow Crowns",
        "Salt",
        "Seven Doors",
        "Unspoken Names",
        "the Drowned",
        "Hedge Magic",
        "Lesser Saints",
        "Bright Mornings",
    ],
    num=L("Three Five Seven Nine Twelve Forty"),
    many=L(
        "Sermons Letters Songs Riddles Prayers Recipes Lessons Essays Fables Laments"
    ),
)
# Magic items and named weapons.
ITEM = ns(
    a=L(
        "Morrow Dusk Ember Frost Grief Oath Storm Night Star Ash Thorn Wyrm Raven Dawn Sorrow Hollow Bright Gloam Doom Soul Wolf Mourn Cinder Rime Hush Last Grave Moon"
    ),
    b=L(
        "bite fang song brand thorn reaver cleaver whisper bane call edge fall ward breaker kiss tongue sting light"
    ),
    adj=L(
        "Ember Frost Silver Iron Weeping Singing Hollow Black Crimson Starlit Moonlit Burning Silent Broken Gilded Bone Glass Thorned Drowned Sunken Pale Last"
    ),
    weapon=L(
        "Blade Sword Axe Spear Bow Hammer Dagger Mace Lance Sickle Staff Knife Glaive Flail Sling"
    ),
    who=[
        "Widow's",
        "Hermit's",
        "Drowned King's",
        "Lamplighter's",
        "Ferryman's",
        "Witch's",
        "Saint's",
        "Giant's",
        "Mapmaker's",
        "Gravedigger's",
        "Pilgrim's",
        "Beggar's",
        "Thief's",
        "Queen's",
        "Shepherd's",
        "Bellfounder's",
    ],
    thing=L(
        "Lantern Lamp Crown Mirror Key Ring Cloak Boots Gloves Bell Compass Locket Thimble Spindle Quill Hourglass Candle Cup Coin Comb Needle Brooch Mask Pipe Map Shroud Harp Horn"
    ),
    owner=L(
        "Ysolde Brannoc Odile Corin Hesta Aldric Wenna Osric Petra Ivo Maud Tamsin"
    ),
)
# Horses and animals: mounts, pets and the ship's cat.
ANIMAL = ns(
    homely=L(
        "Biscuit Pudding Bramble Dumpling Clover Turnip Pepper Nutmeg Barley Muffin Crumpet Puddle Soot Smudge Tansy Pickle Nettle Button Treacle Moss Sixpence Parsnip Kipper Marmalade Bodkin Custard Toffee Thimble Gingernut Haggis Pebble Fudge"
    ),
    grand=L(
        "Duchess Bishop Major Captain Lady Baron Sergeant Countess Admiral Abbot Squire Prince Marquis Magistrate Duke Alderman Chancellor"
    ),
    plain=L(
        "Nell Tom Bess Jack Molly Ned Sal Kit Peg Rosie Hal Duke Dobbin Bonnie Bob Jess Polly Sam"
    ),
    tint=L("Grey Black Red Brown Dapple Little Old Big Lame Mad Lucky Fat Shy"),
    fa=L("Thunder Storm Swift Iron Silver Night Wind Star Frost Ash Flint Ember"),
    fb=L("hoof mane foot heart runner wind tail"),
    sir=L("Sir Lord Lady Mistress Master Dame Old"),
)
# Battles and historical events.
BATTLE = ns(
    act=L(
        "Siege Battle Sack Fall Relief Burning Rout Storming Defence Drowning Surrender Betrayal Flight Liberation"
    ),
    goods=L(
        "Salt Bread Wool Tithe Grain Lantern Bell Toll Timber Corn Candle Fish Ferry"
    ),
    unrest=L("Riots War Uprising Rising Strike Wars Revolt Troubles"),
    adj=L(
        "Long Red Hungry Black Grey Bitter Quiet Burning Drowned White Lean Mad Last"
    ),
    time=L("Winter Summer Year Spring Night Harvest Autumn Week Season"),
    war=L(
        "Two Crowns Three Sisters Broken Oath Bells Ledgers Pale Banners Seven Ports Ninth Bridge Black Sails Twin Thrones"
    ),
    after=L(
        "Accord Treaty Fire Flood Betrayal Massacre Plague Famine Crossing Retreat Peace Schism"
    ),
    num=L("Three Five Seven Nine Hundred Forty"),
)
# Festivals and holidays.
FEST = ns(
    mas=L(
        "Lantern Candle Barley Apple Frost Ember Bell Hearth Bread Lamb Ash Star Hay Plough"
    ),
    feast=L("First Last"),
    crop=L(
        "Barley Apples Hay Honey Snow Frost Light Fruits Wheat Hops Sheaves Plums Pears Oats Cider Milk"
    ),
    of=L(
        "Lambs Swallows Fools Bells Lanterns Keys Wells Kings Fishes Bees Ploughs Ashes Candles Stars Masks Ferrymen Lost Saints"
    ),
    night=L(
        "Drowning Bonfire Lantern Wassail Hollow Mischief Quiet Bell Mask Ember Wake Long Ghost Candle Mumming"
    ),
    when=L("Night Eve Day Morning Tide Week"),
    fair=L("Hiring Goose Horse Cheese Mop Onion Lantern Wool Apple Frost Hobby Cattle"),
    bless=L("Boats Bees Wells Ploughs Fields Hounds Nets Looms Hives Bells"),
)
