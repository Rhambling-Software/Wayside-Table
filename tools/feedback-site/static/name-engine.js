/* The names page's engine: the lists, the generators (STYLES) and the checks
   (ok) that every drawn name passes. Split out of names.html so the companies
   page (#1328) draws people's and places' names from the very same generators
   the owner rated, not a copy of them. Needs name-styles.js loaded first. */
(function () {
  /* ── The lists. Written for Wayside Table; none taken from any other generator. ── */
  var L = function (s) { return s.trim().split(/\s+/); };

  var HEARTH = {
    first: L("Ald Bern Brand Cen Cuth Dun Ed Eld Folk Gar God Grim Hal Hay Her Rod Lef Mund Ord Os Ran Sig Stan Tid Theod Wal Wig Wil Wulf Wyn Ash Bert Ken Fen Hun Lind Aeld Bryn Dag Eg Frid Tun Ulf"),
    second: L("ric win wald mund stan helm ward frith gar bert red wulf wyn ulf hard lac noth ston fled hild run burga wen mer"),
    place: L("Ash Barrow Birch Black Bram Brook Broad Bur Chal Clay Cold Crow Dun East Elder Fair Fern Fox Gal Gorse Green Hal Hare Haw Heath High Holl Kirk Lang Lark Ley Lin Marsh Mill Moss Nether Oak Orch Pen Quarry Ray Red Rook Rush Salt Sand Sedge Shep Sloe Stain Stoke Thorn Tod Wad Wain West Whit Willow Wold Wren Yar Yew Hob Kettle Nettle Pike Alder Bell Cress Drum Elm Flax Hazel Kel Mallow Pond Rowan Thistle Tansy Wych"),
    psuf: L("ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton more gate holt wood croft dale mere"),
    trade: L("Cooper Fletcher Thatcher Chandler Tanner Fuller Wainwright Sawyer Carter Mason Dyer Tiler Webber Salter Collier Reeve Hayward Bowyer Brewer Cutler Glover Lorimer Napier Pinder Skinner Turner Weaver Wheeler Wright Shepherd Miller Baxter Barker Hooper Kemp Leech Marshall Parker Porter Spicer")
  };
  var ELF = {
    a: L("Ae Ael Al Ali Am An Ar Ari Cae Cal Cel Cir Ela Eli Ely Era Fae Hal Ili Ilu Isa Ith Kae Lae Lia Lir Lua Lyr Mae Mir Nae Nim Nyl Ori Qua Rae Ria Sae Sel Sil Syl Tae Tha Thi Ula Vae Val Ver Yla Ysa Zae"),
    b: ["", "", "", "la", "li", "lo", "ra", "re", "ri", "na", "ne", "ni", "tha", "the", "va", "ve", "sa", "se", "ma", "me", "ya", "wa", "lu", "ry", "sha", "nae", "rie"],
    c: L("el iel ion wen wyn ra rae ith as oth ael ir ys anne ian eth is or ien aer une ise ara orn ial vyr sar thiel lis nor mir nae ree wyth essa ivar"),
    fa: L("Ama Cela Elo Faer Ila Lia Mira Nae Ori Sil Tha Vae Yl Aer Cae Esse Ilv Lor Myr Nyth Quel Rhi Sae Tir Ulv Vael Wyl Zir"),
    fb: L("dor thal vel wyn sae neth ryn lith mae quil sora thil vys aris lune drel fein mor ithe valen"),
      };
  var DWARF = {
    a: L("Bal Bar Bel Bor Bram Brun Dag Dal Dor Drav Dun Dur Fal Gar Gor Gral Grim Gud Hal Har Hjal Hor Kar Kel Kor Mag Mor Nal Nor Od Orm Rag Rur Thar Tor Ul Vog Yor Bru Ek Gol Hrom Stur Thrag Ad Bek Durn Gund Hel Kram Skal"),
    b: ["", "", "", "", "da", "ri", "go", "ba", "ra", "di"],
    c: L("in ik ur or grim dun rak li nar mek dum ek gar mir ri ol ain uk rin thur bek dal na ra hild dis ga ryn drun mund"),
    ka: L("Stone Iron Deep Anvil Coal Granite Copper Bronze Flint Slate Ember Ash Cinder Gold Silver Basalt Marble Quartz Tin Lead Steel Bright Grey Black Red Under Low High Cold Hearth Rune Shale Ore Salt Gem Garnet Jet Onyx Crag Ridge Vault Brass Chalk Clay Hollow Lantern Moss Mithe Pit Rock Root Seam Smoke Spark Tallow Thunder Torch Umber"),
    kb: L("forge beard hammer delve mantle fist vein helm shield hand brow shaft axe pick tongs bellows heart back stride song keeper wright breaker cutter digger mason born blood guard ward gate hall hold deep seam lode pike mark oath braid crown mug flagon tooth jaw knuckle maul rivet bolt chain kettle lamp")
  };
  var TOWN = {
    pre: HEARTH.place.concat(L("Ab Ac Ad Ax Bex Bran Brad Cam Cas Char Cran Dar Dray Ed Ems Ever Fal Fen Gil Glen Gold Ham Hart Hep Hol Ick Ivy Kin Knap Lam Lock Ludd Mar Mel Mor Nan Nor Ock Ot Pad Pel Pol Quen Rad Riv Sal Scar Sef Shil Shor Sib Tam Thur Tor Ul Up Wen Wex Wol Yel")),
    suf: L("ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton more gate holt wood croft dale mere bury chester mouth haven side wold fold lees bridge stow cross hythe ness bourne"),
    lead: L("Upper Lower Nether Great Little Old East West North South Long Kings Abbots Bishops Market"),
    river: L("Wend Arle Colne Darrow Esk Fenn Hale Isk Kenn Lodd Merrow Nene Orrin Pell Quill Rill Severn Tamm Ure Wyle Yarrow Brede Calder Dove Evenlode")
  };
  var INN = {
    adj: L("Golden Silver Copper Iron Crooked Laughing Sleeping Drowned Wandering Lucky Merry Weary Painted Gilded Rusty Lonely Bold Blind Bashful Hungry Thirsty Dancing Singing Whistling Grinning Howling Leaping Limping Jolly Red Green Blue Black White Grey Scarlet Amber Velvet Brass Oaken Hollow Broken Burning Frozen Sunken Hidden Wise Foolish Fat Lean Tall Little Old Young Wild Tame Proud Humble Honest Wicked Sly Hidden Muddy Salty Smoky Gentle Restless Patient Second Last Lost Rolling Stubborn Mended Twisted Wooden Shining Brazen Cheerful Grumbling Sober Tipsy Sleepy Nimble Clumsy Bright Quiet Noisy Silent Spotted Striped Feathered Horned Hooded Crowned Three-Legged One-Eyed Barefoot Bearded Bald"),
    noun: L("Stag Boar Hound Fox Badger Otter Hare Crow Raven Rook Owl Heron Swan Goose Duck Hen Pig Ox Bull Goat Ram Ewe Mare Pony Wyvern Griffin Dragon Mermaid Giant Ogre Gnome Pixie Knight Bishop Abbot Miller Tinker Piper Fiddler Drover Ferryman Sailor Pilgrim Beggar Lantern Kettle Anvil Barrel Tankard Flagon Ladle Spoon Plough Harrow Sickle Wheel Bell Candle Crown Mitre Shield Helm Anchor Compass Quill Thimble Needle Spindle Loom Ladder Bucket Bridge Gate Well Mill Oak Ash Elm Yew Thorn Rose Thistle Acorn Apple Pear Plum Barley Hops Cask Pipe Drum Horn Harp Moon Star Sun Comet Kraken Eel Pike Trout Salmon Badger Weasel Magpie Wren Lark Nightingale Bear Wolf Lion Unicorn Hart Hedgehog Toad Frog Snail Beetle Bee Moth Lamb Calf"),
    num: L("Two Three Four Five Six Seven Nine"),
    keep: L("Rest Hearth Table Lodging Respite Haven Retreat Den Cellar Taproom"),
    owner: ["Maudie", "Old Tam", "Widow Hoskins", "Brannock", "Fat Jory", "Ned", "Ellery", "Goodwife Pell", "Captain Rook", "Mother Hale", "Dunstan", "Ivo", "Marrow", "Gilly", "Bram", "Osgood", "Tilda", "Wynn", "Hesketh", "Agnes", "Corrie", "Lame Wat", "Big Sal", "Teague"]
  };

  var SUN = {
    a: L("Al Ama Bel Ca Cor Da Dor Ela Fa Ga Ila Isa Lu Ma Mar Na Ori Pa Ra Ri Sa Sera Ta Te Va Vi Za Ade Bea Ce Fio Gio Li Lo Mi Ne Po Ro Si To"),
    b: L("dri lio mira nzo rena sario sia tina varo vello lena nara cino dora rico seo bella dino fino lessa mero nita rina sandro tessa vina zio lia mona"),
    fa: L("Bel Cor Mon Ser Val Ros Fal Tor Cas Lor Mar Pal Ves Cal Dor Fen Lan Mer Ren San Tal Ver Ard Bran Cer Mir Ost Sol"),
    fb: L("vara sano tessa rino mira dola cante ventura riano lanza vello dina sola mara fiore nesca rossi tani vento"),
    house: L("ezzi etti ani ucci ino ari esi olli")
  };
  var NORTH = {
    a: L("As Bjor Dag Frey Grim Hal Ing Jor Kol Rag Sig Sol Stein Ulf Vig Yr Arn Brin Ed Fin Geir Hrafn Ket Odd Run Sven Tor Ast Bryn Gunn Hild Ragn Sif Thyr Ylv"),
    b: L("a ar dis gerd hild ir mund olf rik run stein ulf vald bjorn brand dan fast leif mar ra unn"),
    ea: L("Crow Long Salt Grey Iron Red Storm Frost Sea Wolf Raven Ash Bright Broad Black Quiet Swift Hard"),
    eb: L("Eye Oar Beard Hand Sail Helm Tooth Cloak Song Axe Brow Foot Tongue Heart Shield Mane")
  };
  var HALF = {
    a: L("Ad Bel Bil Bram Cal Cob Dil Ed Fen Fil Gil Ham Hob Jas Kit Lil Lob Mag Mer Mil Mol Nel Nod Od Pip Pol Ros Tam Tod Wil Bun Dot Fern Hal Ivy Jory Lark Min Pell Rue"),
    b: L("bo by dy mo nie pin rie ta to wick kin la pa"),
    fa: L("Apple Bramble Burrow Butter Clover Copper Hay Honey Kettle Meadow Puddle Thistle Tumble Under Warm Wheat Barley Mossy Pepper Bracken Cobble Dapple Elder Goodly Hollow Lantern Merry Nettle Oat Plum Quill Rush Sorrel Tea"),
    fb: L("bottom foot hill bank brook dew wick bury leaf ford down gate field cake button pot well hedge garden")
  };
  var GNOME = {
    a: L("Bim Bod Dim Fen Fiz Gim Jeb Kib Lim Nim Pim Quib Tib Wig Zan Bix Dob Fip Glim Nob Orli Pell Rin Sni Tock Uli Wim Yib Zib Ali"),
    b: ["", "", "", "ble", "bo", "dle", "li", "na", "ni", "pi", "ra", "ti", "wi", "zi"],
    c: L("bik dle kin lin nock ple sy wick zle dy go mo net pin ri tle"),
    fa: L("Cog Gear Spark Fizzle Tinker Copper Whistle Bright Quick Sprocket Puzzle Glimmer Pebble Thimble Button Clock Lantern Wobble Twist Sparkle"),
    fb: L("bottle spring wick spindle button whirl knob gadget pocket loop wheel cap toggle bell pin widget")
  };
  var ORC = {
    a: L("Ag Bag Dug Gash Grok Gul Hur Kag Krug Lug Mak Mog Nar Org Rok Shag Thrak Ug Urz Vak Yag Zog Bruk Drak Gor Hosh Kor Mor Rag Skar Tor Ur Vor"),
    b: ["", "", "a", "u", "o"],
    c: L("ak ash ug ul ok ar gash nak rug rim mash za gor dush"),
    fa: L("Bone Blood Black Iron Red Skull Tusk Ash Stone Grim Rot Storm Ember Scar Broken Night Thunder Wolf"),
    fb: L("biter cleaver fang fist gut jaw maw ripper splitter tooth hide horn eye crusher back howl")
  };
  var GOB = {
    a: L("Bik Bog Dib Drik Fiz Gab Gik Grib Jik Kip Krik Mib Nix Pog Rik Sniv Snik Tak Vix Yip Zib Zik Bub Fip Gop Lix Nib Pip Rax Skiv Tib Wix"),
    b: ["", "", "ka", "kle", "le", "nik", "ny", "sik", "ter", "wig", "zle", "bit"],
    fa: L("Rat Mud Rust Toad Grub Moss Bat Rag Soot Mold Slug Tin Pot Puddle Worm Mouse Beetle Cabbage Button Spoon"),
    fb: L("biter nose kicker licker picker snatcher stew tail toes ears grin sniffer chewer catcher nibbler poker")
  };
  var REALM = {
    root: L("Ald Bel Cael Dorv Esk Fal Gavr Hesp Ilth Kor Lor Mar Nor Orv Pell Quor Rav Sel Tal Ulm Vel Wyr Zar Ber Cor Drav Ever Gal Ist Kest Lyth Merr Ost Ruv Thal Vash"),
    suf: L("ia ane ovia mark land ith ara orra esse ica en avar oth ince ion umbra"),
    form: ["The Kingdom of %", "The Free Cities of %", "The Principality of %", "The Holy See of %", "The Grand Duchy of %", "The Republic of %", "The % Isles", "The Empire of %", "The Free State of %"]
  };

  /* Settlements by size (3 Nov). Villages keep the plain land endings; towns
     add a market, a bridge or a river; cities draw on older, shorter roots. */
  var VILLAGE = {
    suf: L("ley ford well wick ham by thorpe stead cote den hurst shaw combe worth ridge field brook low ton holt wood croft dale mere stow bourne lees"),
    lead: L("Little Nether Upper Lower Over Long"),
    tail: L("Green End Cross Heath Common Bottom Hill")
  };
  var TOWNS = {
    suf: L("ford wick ham ton bury bridge gate field worth stead minster mouth borough cester"),
    lead: L("Market Kings Great East West North South Long Bishops Abbots"),
    tail: L("Bridge Cross Market Regis")
  };
  var CITY = {
    old: L("Ald Ast Bel Cal Cor Dun Esk Har Ist Kel Lun Mar Nor Ost Rav Sar Tam Thur Vel Wex Bran Carr Dor Glas Hol Mer Ambr Corv Sard Tarr Ulm Yor Arv Bryn Cael Dov Elm Fenn Gar Hav Ivr Jor Kest Lind Mord Nev Orl Pen Rhos Sel Tav Wyn Ard Bell Caer Dras Eld Fal Heb Lund Myr Quen"),
    end: L("den don mere chester caster minster bury mouth haven gate wick ford rick wyn burgh stow holm thorpe wold ster ton"),
    crown: L("Kings Queens Crown High Over Star Gold Silver"),
    seat: L("reach gate haven mere hold spire bridge crest moor"),
    old2: L("Old Great")
  };
  var TAVERN = {
    house: L("Alehouse Taproom Tavern Cellar Ale-Cellar")
  };
  var LODGE = {
    who: L("Wayfarer Traveller Pilgrim Drover Carter Rider Shepherd Sailor Merchant Ferryman Packman Tinker Wanderer Herald Pedlar Bargeman Courier Mason Drummer Fiddler Ploughman Weaver"),
    rest: L("Rest Repose Respite Welcome Lodging Retreat Hearth Pillow Comfort Haven"),
    house: L("Post Toll Mill Ferry Coach Granary Dairy Forge Bell Chapter Wool Hay Malt Gate Bridge"),
    // Already houses: these become inns, never "the Old Manse House".
    seat: L("Priory Grange Manse Abbey Rectory Vicarage"),
    road: ["Mile Gate", "Crossroads", "North Road", "Bridge End", "Ford", "Pass", "Saltway", "Drove Road", "Ridgeway", "High Road", "King's Road", "Ferry", "Hilltop", "Turnpike", "Old Bridge", "Fivefold Cross", "Low Road", "Coast Road"],
    stop: ["Inn", "Waystation", "Posting House", "Coaching Inn", "Halt", "Hostelry", "Lodging House"],
    keep: ["Coaching Inn", "Hostelry", "Lodging House", "Boarding House", "Guest House", "Inn", "Lodgings"],
    place: L("Lodge Inn Arms")
  };

  /* Landscape by kind (3 Nov): each its own words, so a forest never yields
     Falls and a cave never Downs. */
  var FOREST = {
    adj: L("Whispering Tangled Old Deep Dark Green Grey Silent Hollow Mossy Wild Bramble Gloaming Withered Lantern Crow Wolf Hart Owl Fox Sleeping Shadowed Thorn Elder Bitter Cold Ancient Weeping Moth Hunter's Shepherd's Charcoal Red Golden"),
    feat: L("Wood Woods Forest Greenwood"),
    named: L("Forest Forest Wood Wood Woods")
  };
  var MOUNTAIN = {
    adj: L("Grey Iron Broken Frost Storm White Bitter Eagle Raven Old Cold Thunder Cloud Sentinel High Lonely Bald Red Black Hollow Windy Jagged Sleeping Weeping Crooked Blue Shepherd's Hermit's"),
    feat: L("Peak Peaks Fells Hills Tor Crags Pike Spire Ridge Heights Fell Mountains Teeth Spine Horn Needle Knoll Highlands Edge Brow Crag"),
    who: ["Giant's", "Crone's", "King's", "Widow's", "Old Man's", "Hermit's", "Dragon's", "Bishop's", "Shepherd's", "Witch's", "Wyrm's", "Saint's"],
    part: L("Tooth Chair Crown Thumb Seat Back Knuckle Spine Brow Fist Anvil Table Grave"),
    named: L("Fells Hills Pike Tor Fell Edge Crags"),
    mount: L("Arren Brannoch Carrow Dunmore Fellan Gorran Harrow Ister Kellan Loddon Mardale Orrin Pellam Sorrow Thane Ulden Varrow Wendle Corrie Ashmore Bryndle Caddon Eskin Grimmond Haldor Kestrel Morven Ravel Skelling Vellan")
  };
  var CAVE = {
    adj: L("Echoing Weeping Glittering Black Blind Drowned Crystal Bone Hollow Whispering Dripping Sunless Shivering Forgotten Lightless Sleeping Grinning Bottomless Singing Cold Red Glow-worm Salt Silver"),
    feat: L("Caves Cavern Caverns Delve Deeps Pit Grotto Hole Halls Tunnels Warren Undercroft Depths Underhalls Chasm Dark Throat Gullet Mine Galleries"),
    who: ["Wyrm's", "Goblin", "Troll's", "Bat", "Giant's", "Miner's", "Smuggler's", "Hermit's", "Bear's", "Witch's", "Dead Man's", "Kobold"],
    part: L("Mouth Lair Den Hole Throat Gullet Hollow Halls"),
    named: L("Caves Hole Delve Pit Caverns Mine")
  };
  var WATER = {
    adj: L("Silver Weeping Crow Still Bright Black Mirror Laughing Cold Sleeping Drowned Grey Green Whispering Glass Hollow Swan Heron Otter Lantern Moonlit Thundering Singing White Bitter Lady's Maiden's"),
    river: TOWN.river.concat(L("Ashbourne Brennet Cale Dunnet Elver Fallow Glynn Harle Ister Kell Leven Marle Nidd Otter Ribble Swale Teme Usk Wenn")),
    lake: L("Mere Pool Tarn Lake"),
    fall: L("Falls Falls Cascade"),
    // Bare in front of Lake or Tarn: "Heron Lake", never "The Heron Lake".
    bare: L("Heron Swan Otter Crow Mirror Silver Glass Still Kingfisher Reed Willow Black Grey Long")
  };
  var COAST = {
    adj: L("Salt Grey Drowned Gull Seal Storm Sunken Bright Restless Shingle Kelp Wrack Weeping Black White Broken Lantern Whale Bitter Cold Crab Heron"),
    who: ["Wreckers'", "Smugglers'", "Widow's", "Mermaid's", "Sailor's", "Pilot's", "Fisherman's", "Drowned Man's", "Giant's", "Lady's"],
    feat: L("Bay Cove Strand Shore Sands Point Head Reach Sound Shallows Reef Shoals Cliffs Rocks Firth Skerries Spit Bight Inlet"),
    named: L("Bay Cove Point Head Sands Sound Strand"),
    // Bare in front: "Heron Bay", "Gull Point".
    bare: L("Heron Gull Seal Crab Whale Kelp Shingle Salt Storm Lantern Tern Cormorant Otter Black White Grey Red"),
    bareFeat: L("Bay Cove Point Head Sands Strand Rocks Reef Spit Sound"),
    sea: L("Sea Narrows Straits Deep Gulf"),
    seaAdj: L("Grey Bright Restless Cold Bitter Sunless Shining Narrow Northern Southern Eastern Western Inner Outer Broken Glass Silver Drowned")
  };
  var WILD = {
    adj: L("Whispering Grey Broken Weeping Shivering Black Sunken Lantern Crow Winter Bitter Long Mist Red Gloam Lost Howling Sleeping Burnt Bone Amber Moth Quiet Pale Green White Wide Endless Windy Golden Drowned Heather Curlew"),
    feat: L("Fen Fens Marsh Mire Moor Moors Heath Downs Steppe Plain Plains Barrens Flats Levels Wold Wolds Bog Moss Waste Meadows Lea Carrs Saltings"),
    named: L("Moor Fen Heath Downs Levels Marsh Mire Common Wold Flats")
  };

  /* Organisations, split three ways (3 Nov). */
  var GUILD = {
    trade: L("Lamplighters Ropemakers Bookbinders Cartographers Glassblowers Ferrymen Bellfounders Apothecaries Scriveners Chandlers Masons Vintners Weavers Tanners Clockmakers Locksmiths Gravediggers Tinkers Rat-catchers Stonecutters Smiths Coopers Fletchers Bowyers Wheelwrights Shipwrights Carpenters Joiners Thatchers Brewers Bakers Butchers Fishmongers Goldsmiths Silversmiths Jewellers Dyers Fullers Cordwainers Saddlers Glovers Cutlers Armourers Potters Tilers Plasterers Millers Carters Drovers Innkeepers Physicians Midwives Scribes Hatters Tailors Furriers Limners Minstrels Heralds Couriers Moneychangers Bargemen Pilots Lacemakers Perfumers Printers Engravers Brickmakers Saltboilers Wainwrights Shepherds Herbalists Alchemists"),
    hall: L("Hall House Lodge"),
    honour: ["Honourable Fraternity", "Ancient Fellowship", "Free Brotherhood", "Worthy Sisterhood", "Mystery", "Honest Company", "United Society"]
  };
  var SOCIETY = {
    adj: L("Silent Crimson Ashen Gilded Hidden Iron Silver Last Unbroken Grey Patient Sleepless Ninefold Seventh Veiled Golden Morning Wandering Copper Thorned Quiet Black Open Second Pale Waking Burning Hollow Twelvefold Nameless Sunless Unseen Faithful Watchful Weeping Undying"),
    noun: L("Hand Circle Lantern Rose Key Quill Compass Thorn Star Eye Coin Anchor Crown Chain Candle Mask Feather Sword Owl Wheel Tower Bridge Oak Sparrow Knot Lamp Veil Gate Mirror Serpent Hourglass Lily Raven Flame Seal Scale Thread Moth Door"),
    body: L("Circle Lodge Covenant Brotherhood Sisterhood Fellowship Society Watch Concord Syndicate Assembly Chapter Conclave Cabal Brethren Hand Court Choir Vigil"),
    who: ["Knights", "Keepers", "Children", "Wardens", "Servants", "Brothers", "Sisters", "Watchers", "Daughters", "Friends", "Seekers", "Heirs"]
  };
  var COMPANY = {
    given: L("Tilda Bram Agnes Hask Nan Osgood Wynn Ivo Gilly Maudie Teague Corrie Ned Jory Ellery Hesketh Dunstan Bryony Annis Corin Pell Kit Dot Hob Mab Wat Hal Sal Bess Tam Ada Edda Gerda Ulric Mother Hale Ruth Abel Cass Fen Lark Mags Orrin Pip Rosie Seth Til Win"),
    shop: ["Bakehouse", "Smithy", "Forge", "Pie Shop", "Cookhouse", "Chophouse", "Eating House", "Apothecary", "Chandlery", "Workshop", "Mill", "Bakery", "Dairy", "Butchery", "Bookshop", "Curios", "Remedies", "Cobblery", "Tailoring", "Pottery", "Brewhouse", "Cheesery", "Saddlery", "Ropewalk", "Smokehouse", "Laundry", "Bathhouse", "Stables", "Herbary", "Tea Room"],
    tag: L("Copper Brass Iron Blue Red Green Golden Silver Crooked Bent Rusty Lucky Little Old Busy Honest Merry Black White Painted"),
    thing: L("Kettle Needle Anvil Door Lantern Spoon Ladle Bell Barrel Hammer Thimble Wheel Bucket Candle Bottle Loaf Horseshoe Key Pot Scale"),
    kin: ["& Sons", "& Daughters", "& Kin", "Brothers", "Sisters", "& Family", "& Nephews", "& Heirs"],
    works: L("Ironworks Brewery Mill Tannery Ropeworks Glassworks Foundry Pottery Dyeworks Quarry Boatyard Distillery Sawmill Saltworks Brickworks Printworks Tileworks Smelting Wool-Mill Bellfoundry Cooperage"),
    calling: L("Ironmongers Brewers Vintners Chandlers Coopers Tanners Ropemakers Drapers Moneylenders Carriers Shipwrights Builders Millers Masons Glaziers Printers Bookbinders Apothecaries Clockmakers Cartwrights Smiths Saddlers Victuallers Haulers Merchants Factors Goldsmiths Bankers Undertakers Surveyors"),
    big: ["Trading Company", "Shipping Company", "Mercantile Company", "Carrying Company", "Mining Company", "Bank", "Salt Company", "Timber Company", "Wool Company", "Spice Company", "Insurance Society", "Canal Company", "Packet Company", "Iron Company", "Grain Company", "Land Company"],
    house: L("Shipping Trading Banking Mercantile Holdings Freight Exchange"),
    region: ["Eastreach", "Westmarch", "Northvale", "Southfold", "Saltmarsh", "Greyvale", "Highmoor", "Silverwater", "Three Rivers", "Coastward", "Midland", "Fenland", "Ironhills", "Seven Ports", "Inner Sea", "Riverlands", "Hollowmere", "Stormcoast", "Amberlands", "Westwater"],
    royal: ["Royal", "Chartered", "Honourable", "Free", "United", "Crown"],
    merc: L("Grey Black Iron Red Gilded Lantern Broken Last Ninefold Wandering Ashen Silver Thorned")
  };

  /* Ships by class (3 Nov). */
  var BOAT = {
    owner: L("Nan's Tam's Bess's Jory's Corrie's Hob's Gilly's Pell's Wat's Mags's Kit's Ned's Ruth's Abel's Fen's Sal's Dunny's Hesk's Ollie's Peg's Rab's Sim's Tib's Wenna's").concat(["Old Tam's", "Mother Hale's", "Big Sal's", "Grey Nan's"]),
    craft: L("Shrimper Skiff Dory Punt Smack Wherry Coble Dinghy Jolly Lugger Cockle Ketch Barge Ferry Coracle Trawler Keel Crabber Oyster-boat Lighter"),
    given: L("Dorothy Kitty Annie Molly Betsy Polly Sally Lizzie Hattie Nellie Rosie Maggie Jenny Lottie Tilly Effie Daisy Peggy Ada Bonnie Clara Dolly Edie Flora Gracie Ivy Lula Mabel Nancy Ruby Sadie Winnie"),
    second: L("May Rose Ann Bell Jane Grace Lou Kate Belle Ellen Marie Joy Dawn Fay Lee Beth"),
    small: L("Wren Minnow Sprat Dabchick Tern Moorhen Linnet Puffin Robin Shrimp Winkle Perch Gudgeon Dipper Kittiwake Sandpiper Teal Coot Stickleback Mayfly Grebe Plover Whelk Limpet Smelt Dunlin Bunting Finch Swift Martin"),
    homely: ["Good Hope", "Fair Wind", "Patient Heron", "Second Chance", "Quiet Morning", "Plain Sailing", "Kind Tide", "Lucky Dip", "Small Mercy", "Warm Hearth", "Homeward", "Mended Net", "Full Creel", "Early Riser", "Dawn Breeze", "Snug Harbour"]
  };
  var MERCHANT = {
    port: TOWN.pre,
    kind: L("Trader Merchant Packet Queen Lady Star Maid Rose"),
    hold: L("Trader Queen Lady Star Maid Packet Venture"),
    goods: L("Bounty Venture Fortune Plenty Harvest Promise Enterprise Endeavour Prosperity Profit Abundance Providence Ledger Charter Commerce"),
    adj: L("Golden Silver Gilded Honest Laden Prosperous Fair Steady Swift Generous Thrifty Patient Lucky Rich"),
    cargo: L("Spice Salt Wool Amber Silk Tea Grain Copper Timber Wine Pepper Indigo Ivory Saffron"),
    owner: ["Marrow's", "Kessel's", "Grey Nan's", "Captain Fell's", "Bryony's", "Hask's", "The Widow's", "Corin's", "Annis's", "Merrow's", "Vane's", "Ostbridge's"],
    owned: L("Fortune Pride Promise Luck Daughter Hope Wager Venture Bounty Charm")
  };
  var WARSHIP = {
    virtue: L("Resolute Vigilant Thunderer Indomitable Relentless Defiance Retribution Sovereign Avenger Implacable Intrepid Formidable Valiant Tempest Warden Sentinel Undaunted Unyielding Dauntless Vengeance Reprisal Fearless Steadfast Ardent Invincible Majestic Triumph Glory Conqueror Guardian"),
    beast: L("Wyvern Gryphon Kraken Leviathan Basilisk Manticore Hydra Wolfhound Harrier Goshawk Lion Bear Wolf Shark Falcon Dragon Boar"),
    fierce: L("Iron Black Red Grey Storm Thunder Burning Howling Roaring Crimson Bloody Ash Steel"),
    fleet: ["Kingfleet's", "Queen's", "Crown's", "Realm's", "Admiral's"],
    lone: L("Wyvern Gryphon Kraken Leviathan Basilisk Manticore Hydra Wolfhound Harrier Goshawk Peregrine Lamprey"),
    wrath: L("Fury Wrath Shield Sword Lance Hammer Vengeance Fist Spear Answer"),
    waters: L("Narrows Straits Marches Isles Deep Reach Sound Capes")
  };

  /* More peoples (3 Nov, Q219): Pathfinder 2e's kobolds, leshies, catfolk,
     ratfolk, kitsune and tengu; 5e's dragonborn and tieflings. Each its own
     invented sound; none of the rulebooks' example names (see PUBLISHED). */
  var KOBOLD = {
    a: L("Ik Yip Zek Kri Tak Vex Snik Rax Mik Drik Kesk Yark Zib Grik Nix Tix Kav Rek Sik Pix Vik Zar Kip Yix Ark Tek Skri Ezk Ripp Vrik"),
    b: ["", "", "", "a", "o", "i", "ka", "ra", "zi", "ko", "ix", "ak"],
    fa: L("Coal Spark Copper Ember Flint Rust Soot Ash Scale Pebble Tin Cinder Glimmer Shard Chalk Gravel Tallow Bright Quick Sharp"),
    fb: L("tail claw scale snout digger trap fang eye tooth tongue horn crest"),
    warren: L("Ember Copper Deep Crooked Glitter Smoke Hidden Low Rust Flint Bright Soot"),
    den: L("Warren Clutch Delve Burrow Tunnels Nest")
  };
  var LESHY = {
    a: L("Moss Fern Bramble Thistle Clover Acorn Burr Sorrel Briar Willow Reed Rush Bracken Tansy Yarrow Nettle Lichen Mallow Hazel Poppy Sedge Teasel Vetch Cress Spore Bloom Root Seed Pip Gourd Thorn Leaf Bud Fennel Sage Ivy Hops"),
    b: L("ling let kin wick wisp rill bell dew tuft sprig curl knot sap tumble"),
    grove: L("Hollow Quiet Mossy Silver Old Sunlit Misty Green Whispering Little Deep Tangled"),
    place: L("Glade Grove Dell Thicket Copse Hedge Meadow Garden Bank")
  };
  var CAT = {
    a: L("Mir Pur Sha Tal Kesh Rir Nya Sel Mau Rua Fey Lir Sor Tib Ash Zir Yar Hes Kir Ves Ama Lio Suri Tey Nim Ollo Pash Ree"),
    b: L("ra ri ru sha ssa ren rin lo mi wen ka sa la ti ya ne"),
    fa: L("Quick Soft Bright Long Silent Sun Moon Swift Keen Sharp Warm Night Dawn Tall Dust Amber Gold Shadow High Still"),
    fb: L("Ear Step Paw Whisker Tail Eye Claw Stride Song Leap Pounce Watch Purr Coat")
  };
  var RAT = {
    a: L("Skit Nib Pell Tik Riv Squib Mott Chit Wix Dax Pip Zel Kik Sniv Nim Tes Vik Quil Fen Gib Mik Nuz Ros Sib Tam Wim Yit Zap Drib Lok"),
    b: ["", "", "", "et", "ik", "a", "o", "le", "en", "ie", "ly"],
    fa: L("Rag Tin Copper Button Crumb Cheese Wire Rivet Gear Ledger Coin Candle Scrap Nut Thimble Spool Brass Bottle Hatch Bolt"),
    fb: L("picker counter finder tinker nose whisker tail runner stack hoard sniff fix trade grab nibble")
  };
  var KITSUNE = {
    a: L("A Ha Ka Ki Ko Mi Na Ri Sa Shi Su Ta To Yu Yo Ai Chi Fu Hi Ma Mo No Ru Se Tsu Wa Ke O Ya"),
    b: L("ki ko mi na ne ri ru sa shi ta ya yo zu e ka ho to me"),
    c: ["", "", "", "ko", "mi", "ne", "ru", "ka", "ri"],
    fa: L("Silver Amber Moon Ember Mist Plum Cinder Snow Copper Ash Willow Lantern Dusk Russet Pale Frost Gold Smoke"),
    fb: L("tail brush whisker veil grin step bell")
  };
  var TENGU = {
    a: L("Kra Kaw Ruk Tor Shi Ka Ko Ra Gek Ten Yat Kag Sab Ash Cor Vey Rav Kek Tsu Hak Riv Sok Kiri Sho Yak"),
    b: L("o a u ek ik ri ro ka ku ta ki ra"),
    fa: L("Sharp Black Storm Iron Wind Quick Cloud High Bright Ink Night Grey Rain Thunder Crooked"),
    fb: L("beak wing feather talon eye cry gale quill plume")
  };
  var DRAGON = {
    a: L("Ar Bal Dra Gher Kri Ned Pan Rho Sham Tor Vor Zor Ash Bri Dar Hes Kav Nal Sor Thav Yar Kor Rha Sul Vex Ix Ul Qor Jor Sev"),
    b: L("ash ra dar esh ix ak nar vash thar zar inn ys ok ul ir ath os"),
    ca: L("Vor Thal Kesh Dur Zan Har Mor Sev Tor Rax Qor Bel Gra Ix Ul Sar Vel Drak"),
    cb: L("an ar ix or esh ur"),
    cc: L("thar dor vax mir das kal zir nok rath ion vash ul")
  };
  var TIEF = {
    a: L("Ak Ar Bal Dam Ek Kal Lev Mal Mor Ner Orth Ral Zer Ash Cri Dez Iri Kas Mel Nem Ori Ros Sev Ves Zev Hal Inv Lyr Thar Vel"),
    b: L("aris ia ion ys ax iel on eth ara ira os ius ena ith osh ael ix"),
    virtue: L("Hope Torment Sorrow Ember Despair Grace Mercy Patience Silence Vigil Wander Ruin Glory Temperance Ardour Fortune Solace Rue Reverie Penance Gall Want Lament Promise Weary Ash")
  };
  // The example names printed in the rulebooks, which a draw must never land on.
  var PUBLISHED = /^(akmenos|amnon|barakas|damakos|ekemon|iados|kairon|leucis|melech|mordai|morthos|pelaios|skamos|therai|akta|anakis|bryseis|criella|damaia|kallista|lerissa|makaria|nemeia|orianna|phelaia|rieta|arjhan|balasar|bharash|donaar|ghesh|heskan|kriv|medrash|mehen|nadarr|pandjed|patrin|rhogar|shamash|shedinn|tarhun|torinn|akra|biri|daar|farideh|harann|havilar|jheri|kava|korinn|mishann|nala|perra|raiann|sora|surina|thava|uadjit|kepeshkmolik|myastan|delmirev|nemmonis|norixius|kerrhylon|kimbatuul|turnuroth|yarjerit|clethtinthiallor|daardendrian|drachedandion|fenkenkabradon|ophinshtalajiir|prexijandilin|shestendeliath|verthisathurgiesh|linxakasendalor|meepo|deekin|nualia|amiri|harsk|kyra|lem|lini|merisiel|seoni|valeros|ezren|seelah|feiya|sajan)$/i;

  /* Noble houses (Q219): a name, a seat from the settlements, a short motto. */
  var HOUSE = {
    noble: L("Varr Ald Cor Dav Est Fal Gav Har Isk Kel Lor Mar Nor Orl Pell Rav Sev Tal Vane Wyr Bel Carr Dun Ever Gwyn Hal Ister Mor Ost Rhen Sar Thorn Ulm Vey"),
    end: L("o en ard ell ane ery ett ion is ow ick ard"),
    verb: L("Hold Endure Remember Rise Watch Stand Prevail Abide Kindle Serve Keep Return Answer Burn Wait Build"),
    verbs: L("Remembers Endures Rises Watches Holds Burns Waits Returns Answers Keeps Stands"),
    noun: L("Flame Oath Tide Stone Iron Salt Blood Crown Root Star Wing Storm Gate Sword Bread Ledger Hearth Lantern Oak River Sea Wolf Ash Frost Bell"),
    adj: L("Watchful Unbowed Faithful Steadfast Patient Unbroken Silent Bright True Ready Unyielding Constant Loyal Fearless Quiet Rooted"),
    adv: L("Ever Always Still Yet Never")
  };
  /* Deities and saints (Q219). */
  var DEITY = {
    a: L("A Be Ca Da E I Ka La Ma Na O Pe Ra Sa Ta U Va Ze Al Mo Or Ilu Hes Thy Ae Yse Bra"),
    b: L("sha ra la thos mir rion nel dra ven lis bar ma tus wen dor ria nos the"),
    thing: L("Lantern Oath Tide Seed Storm Bread Key Hearth Harvest Grave Dawn Dusk Road Forge Loom Plough Wheel Ember Bell Mirror Coin Thread Gate Bough"),
    doer: L("Bearer Keeper Turner Sower Breaker Binder Mender Warden Giver Singer Walker Weaver Reaper Kindler Teller Opener"),
    title: L("Lady Lord Mother Father Keeper Queen King Watcher Maiden Smith"),
    realm: ["Locks", "Crossroads", "Harvests", "Lost Things", "Hearths", "Tides", "Debts", "Thresholds", "Second Chances", "Wells", "Bridges", "Lanterns", "Orchards", "Small Mercies", "Long Roads", "Fair Weather", "Bees"],
    of: ["Long Roads", "Crossroads", "Last Harvest", "Second Chances", "Small Mercies", "Open Door", "Quiet Hearth", "Turning Tide", "Lost Things", "Deep Wells", "Far Shore", "Burning Field", "Last Light", "First Frost", "Kept Promise", "Empty Cradle"],
    adj: L("Patient Kind Watchful Merciful Silent Bright Weeping Laughing Wandering Blind Faithful Lame Gentle Stern"),
    saint: L("Odile Brannoc Hesta Wenna Corin Ivo Petra Ysolde Edwy Gilda Elfled Osric Tamsin Aldo Bertil Cuna Dwyn Esme Fenna Gwil Hild Ione Jory Kenna Lull Maud Nenna Orrin Pell Rowan Sab Tobit Una Vesna Wyn"),
    seat: L("Ford Well Bridge Crossing Lantern Hill Gate Mill Shore Orchard Ferry Spring Marsh Beacon Hearth Road")
  };
  /* Streets, districts and landmarks (Q219). */
  var STREET = {
    trade: L("Tanner Cooper Baker Butcher Fuller Dyer Weaver Chandler Mason Potter Smith Miller Carter Draper Glover Cutler Saddler Hatter Brewer Vintner Fletcher Bowyer Scrivener Tinker Ferryman Ropemaker Candlemaker Fishmonger Goldsmith Cobbler Barber Wheelwright"),
    way: L("Row Lane Street Yard Alley Walk Court Steps Close Wynd Passage Hill"),
    gatew: L("Salt Hay Corn Wool Fish Horse Cattle Iron Bell North South East West King's Queen's Old Water River Bridge Mill"),
    gatek: L("gate market cross"),
    hall: L("Yard Hall Square Steps"),
    old: L("Old New"),
    building: ["Exchange", "Customs House", "Corn Hall", "Assizes", "Mint", "Granary", "Gaol", "Ropewalk", "Shambles", "Guildhall", "Tollhouse", "Wool Hall", "Almshouses", "Barbican", "Bridge", "Watchtower", "Clock Tower", "Bathhouse", "Theatre", "Fish Market", "Counting House"],
    quarter: L("Lantern Low High Old Tanners' Weavers' Saltwater River Bell Copper Harbour Chapel Market Crooked Ash Dock Temple Garden"),
    ward: L("Quarter Ward Side End Reach Rise")
  };
  /* Temples and shrines (Q219). */
  var TEMPLE = {
    adj: L("Quiet Weeping Silver Lantern Sleeping Patient Open Hidden Morning Evening Drowned Golden Little Old Green Broken Faithful"),
    place: L("Ford Well Bridge Crossing Hill Gate Mill Shore Orchard Ferry Spring Grove Stone Oak Spring Hearth Road Marsh"),
    house: L("House Hall Sanctum Chapel Abbey Priory Shrine Temple Cloister Oratory Kirk Minster"),
    lamp: L("Lantern Candle Bell Lamp Ember Bread Key Hearth Wheel Lily Star Moon Sun")
  };
  /* Books, scrolls and documents (Q219). */
  var BOOK = {
    form: ["A Treatise on", "A Short Account of", "A True History of", "Notes on", "Observations upon", "A Concordance of", "A Brief Defence of", "Reflections on", "A Practical Guide to", "Lectures on", "A Refutation of", "An Inquiry into"],
    topic: ["the Tides", "the Lesser Stars", "Bees and Their Keeping", "the Old Roads", "the Nature of Oaths", "Salt and Its Uses", "the Breeding of Hounds", "Bells and Their Founding", "the Uncounted Dead", "Weather Signs", "the Customs of the Fen", "Locks and Their Picking", "Small Gods", "the Moon's Quarters", "Wells and Water-Finding", "Herbs of the Hedgerow", "Ciphers", "Debts and Their Collection", "the Northern Tongue", "Lanterns", "the Making of Maps", "Shipwrecks", "the Rights of Ferrymen", "Sleep and Dreaming"],
    of: L("Varn Esk Calder Merrow Wexmoor Ostmere Hollin Brede Arle Kettlebridge Dunmere Saltwick Tamworth Ashcombe Harrowmere"),
    keeper: ["Ledger", "Journal", "Almanac", "Bestiary", "Herbal", "Commonplace Book", "Logbook", "Casebook", "Daybook", "Psalter", "Register", "Testament", "Sermons", "Letters", "Confessions", "Recipes", "Last Will"],
    placed: ["the Tides", "the Old Roads", "the Lesser Stars", "the Wells", "the Bells", "the Saints", "the Kings", "the Winds", "the Ferries", "the Mines", "the Lighthouses", "the Guilds", "the Hill Forts"],
    who: ["Brother Cael", "Sister Wenna", "Old Maudie", "Captain Fell", "Mistress Hale", "Abbot Osric", "Doctor Ivo", "the Widow Pell", "Master Brannoc", "Lady Ysolde", "the Ferryman", "Father Aldo", "a Lamplighter", "the Hermit of the Fells", "Magister Corin"],
    book: L("Book Codex Scroll Grimoire Chronicle Canticle Roll Folio Tablets Testament"),
    bookof: ["Hours", "Ashes", "Tides", "Small Mercies", "Lost Keys", "Bells", "Thresholds", "Quiet Hours", "Hollow Crowns", "Salt", "Seven Doors", "Unspoken Names", "the Drowned", "Hedge Magic", "Lesser Saints", "Bright Mornings"],
    num: L("Three Five Seven Nine Twelve Forty"),
    many: L("Sermons Letters Songs Riddles Prayers Recipes Lessons Essays Fables Laments")
  };
  /* Magic items and named weapons (Q219). */
  var ITEM = {
    a: L("Morrow Dusk Ember Frost Grief Oath Storm Night Star Ash Thorn Wyrm Raven Dawn Sorrow Hollow Bright Gloam Doom Soul Wolf Mourn Cinder Rime Hush Last Grave Moon"),
    b: L("bite fang song brand thorn reaver cleaver whisper bane call edge fall ward breaker kiss tongue sting light"),
    adj: L("Ember Frost Silver Iron Weeping Singing Hollow Black Crimson Starlit Moonlit Burning Silent Broken Gilded Bone Glass Thorned Drowned Sunken Pale Last"),
    weapon: L("Blade Sword Axe Spear Bow Hammer Dagger Mace Lance Sickle Staff Knife Glaive Flail Sling"),
    who: ["Widow's", "Hermit's", "Drowned King's", "Lamplighter's", "Ferryman's", "Witch's", "Saint's", "Giant's", "Mapmaker's", "Gravedigger's", "Pilgrim's", "Beggar's", "Thief's", "Queen's", "Shepherd's", "Bellfounder's"],
    thing: L("Lantern Lamp Crown Mirror Key Ring Cloak Boots Gloves Bell Compass Locket Thimble Spindle Quill Hourglass Candle Cup Coin Comb Needle Brooch Mask Pipe Map Shroud Harp Horn"),
    owner: L("Ysolde Brannoc Odile Corin Hesta Aldric Wenna Osric Petra Ivo Maud Tamsin")
  };
  /* Horses and animals (Q219): mounts, pets and the ship's cat. */
  var ANIMAL = {
    homely: L("Biscuit Pudding Bramble Dumpling Clover Turnip Pepper Nutmeg Barley Muffin Crumpet Puddle Soot Smudge Tansy Pickle Nettle Button Treacle Moss Sixpence Parsnip Kipper Marmalade Bodkin Custard Toffee Thimble Gingernut Haggis Pebble Fudge"),
    grand: L("Duchess Bishop Major Captain Lady Baron Sergeant Countess Admiral Abbot Squire Prince Marquis Magistrate Duke Alderman Chancellor"),
    plain: L("Nell Tom Bess Jack Molly Ned Sal Kit Peg Rosie Hal Duke Dobbin Bonnie Bob Jess Polly Sam"),
    tint: L("Grey Black Red Brown Dapple Little Old Big Lame Mad Lucky Fat Shy"),
    fa: L("Thunder Storm Swift Iron Silver Night Wind Star Frost Ash Flint Ember"),
    fb: L("hoof mane foot heart runner wind tail"),
    sir: L("Sir Lord Lady Mistress Master Dame Old")
  };
  /* Battles and historical events (Q219). */
  var BATTLE = {
    act: L("Siege Battle Sack Fall Relief Burning Rout Storming Defence Drowning Surrender Betrayal Flight Liberation"),
    goods: L("Salt Bread Wool Tithe Grain Lantern Bell Toll Timber Corn Candle Fish Ferry"),
    unrest: L("Riots War Uprising Rising Strike Wars Revolt Troubles"),
    adj: L("Long Red Hungry Black Grey Bitter Quiet Burning Drowned White Lean Mad Last"),
    time: L("Winter Summer Year Spring Night Harvest Autumn Week Season"),
    war: L("Two Crowns Three Sisters Broken Oath Bells Ledgers Pale Banners Seven Ports Ninth Bridge Black Sails Twin Thrones"),
    after: L("Accord Treaty Fire Flood Betrayal Massacre Plague Famine Crossing Retreat Peace Schism"),
    num: L("Three Five Seven Nine Hundred Forty")
  };
  /* Festivals and holidays (Q219). */
  var FEST = {
    mas: L("Lantern Candle Barley Apple Frost Ember Bell Hearth Bread Lamb Ash Star Hay Plough"),
    feast: L("First Last"),
    crop: L("Barley Apples Hay Honey Snow Frost Light Fruits Wheat Hops Sheaves Plums Pears Oats Cider Milk"),
    of: L("Lambs Swallows Fools Bells Lanterns Keys Wells Kings Fishes Bees Ploughs Ashes Candles Stars Masks Ferrymen Lost Saints"),
    night: L("Drowning Bonfire Lantern Wassail Hollow Mischief Quiet Bell Mask Ember Wake Long Ghost Candle Mumming"),
    when: L("Night Eve Day Morning Tide Week"),
    fair: L("Hiring Goose Horse Cheese Mop Onion Lantern Wool Apple Frost Hobby Cattle"),
    bless: L("Boats Bees Wells Ploughs Fields Hounds Nets Looms Hives Bells")
  };

  /* ── Pieces into names ── */
  function pick(a) { return a[Math.floor(Math.random() * a.length)]; }
  function cap(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  var IRREGULAR = { Hops: "Hops", Ox: "Oxen", Calf: "Calves", Wolf: "Wolves", Goose: "Geese", Mouse: "Mice" };
  function plural(n) { if (IRREGULAR[n]) return IRREGULAR[n]; return /(s|sh|ch|x)$/.test(n) ? n + "es" : /[^aeiou]y$/.test(n) ? n.slice(0, -1) + "ies" : /(Ox)$/.test(n) ? n + "en" : n + "s"; }
  function tidy(s) {
    return s.replace(/([aeiou])\1\1+/gi, "$1$1").replace(/([^aeiou])\1\1/gi, "$1$1").replace(/rr(?=[^aeiou])/g, "r");
  }

  /* A made word must flow (see flows below); a surname from the Hearthland lists. */
  function word(a, b) {
    var w = b == null ? a : a + b;
    if (b != null) {
      var x = a.toLowerCase();
      // No doubled letter at the join (Barrowwell) and no echo across it (Leylees).
      if (x.slice(-1) === b.charAt(0) || (b.length > 2 && x.indexOf(b.slice(0, 2)) !== -1)) return null;
    }
    w = w.replace(/([aeiou])\1\1+/gi, "$1$1").replace(/([^aeiou])\1\1/gi, "$1$1");
    return flows(w) ? w : null;
  }
  function possessive(t) { return /men$/.test(t) ? t + "'s" : /s$/.test(t) ? t + "'" : t + "'s"; }
  function surname() { return Math.random() < 0.25 ? pick(HEARTH.trade) : word(pick(HEARTH.place), pick(HEARTH.psuf)); }
  function surnameCount() { return HEARTH.trade.length + HEARTH.place.length * HEARTH.psuf.length; }

  function deityName() { return word(pick(DEITY.a), pick(DEITY.b)); }
  function deityCount() { return DEITY.a.length * DEITY.b.length; }

  /* Elvish has to be soft and sayable (3 Nov ratings: "Caeraor", "Ulanenae"):
     no three vowels running, no doubled vowel, at most one vowel pair (qu is a
     consonant here), no awkward pair (ao, oa, eo, oe, uo), and three syllables
     at most. */
  /* A made place name that passes the joins (and an optional test), retried a
     few times so a failed join doesn't quietly tilt a style's pattern mix. */
  var PLAIN_RIVER = /^(otter|fallow|dove|quill|rill|wend|pell)$/i;
  function riverName() { for (var i = 0; i < 8; i++) { var r = pick(WATER.river); if (!PLAIN_RIVER.test(r)) return r; } return "Arle"; }

  function placeWord(test) {
    for (var i = 0; i < 8; i++) {
      var p = word(pick(TOWN.pre), pick(TOWN.suf));
      if (p && (!test || test(p))) return p;
    }
    return null;
  }

  function elfSays(w, max) {
    var x = w.toLowerCase().replace(/qu/g, "q");
    if (w.length > max || /[aeiouy]{3}/.test(x) || /([aeiouy])\1/.test(x)) return false;
    if ((x.match(/[aeiouy]{2}/g) || []).length > 1 || /(ao|oa|eo|oe|uo)/.test(x)) return false;
    return (x.match(/[aeiouy]+/g) || []).length <= 3;
  }

  var STYLES = [
    {
      id: "hearth", kind: "person",
      blurb: "Plain-spoken, old-English-flavoured country folk. Given names join two old name elements (Ald + ric, Wil + fled); family names are a place or a trade.",
      size: function () { return HEARTH.first.length * HEARTH.second.length * (HEARTH.place.length * HEARTH.psuf.length + HEARTH.trade.length); },
      make: function () {
        var a = pick(HEARTH.first), b = pick(HEARTH.second);
        if (a.toLowerCase().slice(-3) === b.slice(0, 3)) return null;
        var given = tidy(a + b);
        var family = Math.random() < 0.22 ? pick(HEARTH.trade) : word(pick(HEARTH.place), pick(HEARTH.psuf));
        return family ? given + " " + family : null;
      }
    },
    {
      id: "elf", kind: "person",
      blurb: "Long, soft and vowel-led, made of invented syllables. Family names are an invented house name.",
      size: function () { return ELF.a.length * ELF.b.length * ELF.c.length * ELF.fa.length * ELF.fb.length; },
      make: function () {
        var given = tidy(pick(ELF.a) + pick(ELF.b) + pick(ELF.c));
        var family = tidy(pick(ELF.fa) + pick(ELF.fb));
        return elfSays(given, 11) && elfSays(family, 11) ? given + " " + family : null;
      }
    },
    {
      id: "dwarf", kind: "person",
      blurb: "Short, hard and consonant-heavy given names; clan names are two plain words from the forge and the deep.",
      size: function () { return DWARF.a.length * DWARF.b.length * DWARF.c.length * DWARF.ka.length * DWARF.kb.length; },
      make: function () {
        var given = tidy(pick(DWARF.a) + pick(DWARF.b) + pick(DWARF.c));
        var x = pick(DWARF.ka), y = pick(DWARF.kb);
        if (x.toLowerCase() === y) return null;
        return given + " " + x + y;
      }
    },
    {
      id: "sun", kind: "person",
      blurb: "Warm, open southern names, ending on a vowel more often than not (Casiro, Liamira). Family names are a home town, or a house name ending -ezzi, -etti, -ani.",
      size: function () { return SUN.a.length * SUN.b.length * (SUN.fa.length * SUN.fb.length + SUN.fa.length * SUN.house.length); },
      make: function () {
        var given = tidy(pick(SUN.a) + pick(SUN.b));
        if (given.length > 9) return null;
        var family = Math.random() < 0.3 ? tidy(pick(SUN.fa) + pick(SUN.house)) : "da " + tidy(pick(SUN.fa) + pick(SUN.fb));
        return given + " " + family;
      }
    },
    {
      id: "north", kind: "person",
      blurb: "Cold-coast seafarers, Norse-flavoured but invented: given names of two old pieces (Sig + run, Kol + brand); family names are a father's or mother's name with -sson or -sdottir, or a byname like Crow-Eye.",
      size: function () { var g = NORTH.a.length * NORTH.b.length; return g * (g * 2 + NORTH.ea.length * NORTH.eb.length); },
      make: function () {
        var given = tidy(pick(NORTH.a) + pick(NORTH.b));
        if (given.length > 9 || /[aeiou]{2}/i.test(given)) return null;
        if (Math.random() < 0.3) return given + " " + pick(NORTH.ea) + "-" + pick(NORTH.eb);
        var parent = tidy(pick(NORTH.a) + pick(NORTH.b));
        if (parent === given || parent.length > 8 || /[aeiou]{2}/i.test(parent)) return null;
        return given + " " + parent + (Math.random() < 0.5 ? "sson" : "sdottir");
      }
    },
    {
      id: "halfling", kind: "person",
      blurb: "Short, friendly given names you could shout across a garden (Pippa, Cobby); family names are two homely words run together (Butterbank, Thistlewick).",
      size: function () { return HALF.a.length * HALF.b.length * HALF.fa.length * HALF.fb.length; },
      make: function () {
        var given = tidy(pick(HALF.a) + pick(HALF.b));
        var family = pick(HALF.fa) + pick(HALF.fb);
        return given + " " + family;
      }
    },
    {
      id: "gnome", kind: "person",
      blurb: "Bright, bouncy, many-syllabled given names (Fizzlewick, Nimbalin); family names are a tinkerer's two words (Cogspindle, Whistlebottle).",
      size: function () { return GNOME.a.length * GNOME.b.length * GNOME.c.length * GNOME.fa.length * GNOME.fb.length; },
      make: function () {
        var given = tidy(pick(GNOME.a) + pick(GNOME.b) + pick(GNOME.c));
        if (given.length > 8) return null;
        var x = pick(GNOME.fa), y = pick(GNOME.fb);
        return given + " " + x + y;
      }
    },
    {
      id: "orc", kind: "person",
      blurb: "Short and hard, but sayable: one or two heavy syllables (Grokash, Mogul). The second name is a deed or a mark, two plain words run together (Skullsplitter, Ironjaw).",
      size: function () { return ORC.a.length * ORC.b.length * ORC.c.length * ORC.fa.length * ORC.fb.length; },
      make: function () {
        var given = tidy(pick(ORC.a) + pick(ORC.b) + pick(ORC.c));
        // Hard names: no two vowels together (Makaok, Voruug).
        if (given.length > 8 || /[aeiou]{2}/i.test(given)) return null;
        return given + " " + pick(ORC.fa) + pick(ORC.fb);
      }
    },
    {
      id: "goblin", kind: "person",
      blurb: "Quick, sneaky, a little silly: a clipped name (Snikle, Vixter) and a byname for what they're known for (Ratbiter, Spoonsnatcher).",
      size: function () { return GOB.a.length * GOB.b.length * GOB.fa.length * GOB.fb.length; },
      make: function () {
        var given = tidy(pick(GOB.a) + pick(GOB.b));
        return given + " " + pick(GOB.fa) + pick(GOB.fb);
      }
    },
    {
      id: "realm", kind: "place",
      blurb: "Invented country names (Velmark, Ilthara), mostly as the name alone, sometimes with what kind of place it is (the Kingdom of, the Free Cities of, the Holy See of), and rarely a New one that replaced an older realm.",
      size: function () { return REALM.root.length * REALM.suf.length * (3 + REALM.form.length); },
      make: function () {
        var name = tidy(pick(REALM.root) + pick(REALM.suf));
        if (/[aeiouy]{3}/i.test(name) || !flows(name) || /^(maria|marion|loren|selen|noria|marian|gavrland)$/i.test(name)) return null;
        var r = Math.random();
        if (r < 0.72) return name;
        if (r < 0.96) return pick(REALM.form).replace("%", name);
        return Math.random() < 0.5 ? "New " + name : "The New Kingdom of " + name;
      }
    },
    {
      id: "village", kind: "place",
      blurb: "Hamlets and villages: a plain first part and a land ending (Ashford, Nettlecombe), sometimes Little or Nether in front, or a Green or an End after.",
      size: function () { return TOWN.pre.length * VILLAGE.suf.length * (1 + VILLAGE.lead.length + VILLAGE.tail.length); },
      make: function () {
        var base = word(pick(TOWN.pre), pick(VILLAGE.suf));
        if (!base) return null;
        var r = Math.random();
        if (r < 0.16) return pick(VILLAGE.lead) + " " + base;
        if (r < 0.32) return base + " " + pick(VILLAGE.tail);
        return base;
      }
    },
    {
      id: "towns", kind: "place",
      blurb: "Market towns: a town ending (Wexbury, Hartbridge), or the market, the king or the river in the name (Market Harrow, Kings Lockford, Ambridge-on-Esk).",
      size: function () { return TOWN.pre.length * TOWNS.suf.length * (1 + TOWNS.lead.length + TOWNS.tail.length + TOWN.river.length); },
      make: function () {
        var base = word(pick(TOWN.pre), pick(Math.random() < 0.6 ? TOWNS.suf : TOWN.suf));
        if (!base) return null;
        var r = Math.random();
        if (r < 0.22) return pick(TOWNS.lead) + " " + base;
        // A town already at a river's mouth or bridge isn't also "on" it.
        if (r < 0.36) return /(mouth|bridge|ford)$/.test(base) ? null : base + "-on-" + pick(TOWN.river);
        if (r < 0.46) return base + " " + pick(TOWNS.tail);
        return base;
      }
    },
    {
      id: "city", kind: "place",
      blurb: "Cities: older, shorter roots with a grand ending (Ostminster, Calcaster, Lunden), a port on its river (Port Calder), or a crown-and-seat name (Kingsreach, Highgate).",
      size: function () { return CITY.old.length * CITY.end.length + TOWN.river.length + CITY.crown.length * CITY.seat.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.6) return word(pick(CITY.old), pick(CITY.end));
        if (r < 0.75) return "Port " + pick(TOWN.river);
        if (r < 0.92) return word(pick(CITY.crown), pick(CITY.seat));
        var w = word(pick(CITY.old), pick(CITY.end));
        return w && pick(CITY.old2) + " " + w;
      }
    },
    {
      id: "tavern", kind: "place",
      blurb: "Signboard names for a drink and a song: an adjective and a thing (the Laughing Badger), two things, a number of things, or a keeper's alehouse.",
      size: function () { var n = INN.noun.length; return INN.adj.length * n + n * n + INN.num.length * n + INN.owner.length * TAVERN.house.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.45) return "The " + pick(INN.adj) + " " + pick(INN.noun);
        if (r < 0.72) { var a = pick(INN.noun), b = pick(INN.noun); return a === b ? null : "The " + a + " and " + b; }
        if (r < 0.87) return "The " + pick(INN.num) + " " + plural(pick(INN.noun));
        return pick(INN.owner) + "'s " + pick(TAVERN.house);
      }
    },
    {
      id: "lodging", kind: "place",
      blurb: "Somewhere to sleep: a traveller's rest (the Wayfarer's Rest), an old house turned inn (the Old Post House), a lodge by its place (Kettlecombe Lodge), a keeper's coaching inn, or a stop on the road (the Mile Gate Waystation).",
      size: function () { return LODGE.who.length * LODGE.rest.length + LODGE.house.length * 2 + TOWN.pre.length * TOWN.suf.length * LODGE.place.length + INN.owner.length * LODGE.keep.length + LODGE.road.length * LODGE.stop.length + INN.adj.length * INN.noun.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.22) return "The " + pick(LODGE.who) + "'s " + pick(LODGE.rest);
        if (r < 0.38) return Math.random() < 0.75 ? "The Old " + pick(LODGE.house) + (Math.random() < 0.6 ? " House" : " Inn") : "The Old " + pick(LODGE.seat) + " Inn";
        if (r < 0.54) { var p = word(pick(TOWN.pre), pick(TOWN.suf)); return p && p + " " + pick(LODGE.place); }
        if (r < 0.7) return pick(INN.owner) + "'s " + pick(LODGE.keep);
        if (r < 0.88) return "The " + pick(LODGE.road) + " " + pick(LODGE.stop);
        return "The " + pick(INN.adj) + " " + pick(INN.noun) + " Inn";
      }
    },
    {
      id: "forest", kind: "place",
      blurb: "Woods and forests, mostly by the place they belong to (Salwick Forest, Pikeham Wood), sometimes the Wood of a river or an old name (the Wood of Arle), and now and then one known by what it's like (the Whispering Woods).",
      size: function () { return FOREST.adj.length * FOREST.feat.length + TOWN.pre.length * TOWN.suf.length * 3 + WATER.river.length * 2; },
      make: function () {
        var r = Math.random();
        if (r < 0.11) return "The " + pick(FOREST.adj) + " " + pick(FOREST.feat);
        if (r < 0.18) return (Math.random() < 0.6 ? "The Wood of " : "The Forest of ") + riverName();
        // Not "Ashwood Wood", and not a modern-sounding "Eastside Forest".
        var p = placeWord(function (w) { return !/(wood|holt|hurst|shaw|side)$/.test(w); });
        return p && p + " " + pick(FOREST.named);
      }
    },
    {
      id: "mountain", kind: "place",
      blurb: "Peaks, fells and hills: the Broken Teeth, the Iron Spire, a place's fells (Harrowmere Fells), Mount and a name, or a story in the rock (the Giant's Chair).",
      size: function () { return MOUNTAIN.adj.length * MOUNTAIN.feat.length + TOWN.pre.length * TOWN.suf.length * MOUNTAIN.named.length + MOUNTAIN.mount.length + MOUNTAIN.who.length * MOUNTAIN.part.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.2) return "The " + pick(MOUNTAIN.adj) + " " + pick(MOUNTAIN.feat);
        if (r < 0.62) { var p = placeWord(function (w) { return !/side$/.test(w); }); return p && p + " " + pick(MOUNTAIN.named); }
        if (r < 0.88) return "Mount " + pick(MOUNTAIN.mount);
        return "The " + pick(MOUNTAIN.who) + " " + pick(MOUNTAIN.part);
      }
    },
    {
      id: "cave", kind: "place",
      blurb: "Caves and the deep: the Echoing Deeps, the Glittering Grotto, a place's hole (Harrowley Hole), or what lives there (the Wyrm's Mouth, Goblin Hole).",
      size: function () { return CAVE.adj.length * CAVE.feat.length + TOWN.pre.length * TOWN.suf.length * CAVE.named.length + CAVE.who.length * CAVE.part.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.2) return "The " + pick(CAVE.adj) + " " + pick(CAVE.feat);
        if (r < 0.7) { var p = placeWord(); return p && p + " " + pick(CAVE.named); }
        var who = pick(CAVE.who);
        return (/'s$/.test(who) ? "The " : "") + who + " " + pick(CAVE.part);
      }
    },
    {
      id: "water", kind: "place",
      blurb: "Rivers, lakes and falls: the River Wend, Lake Merrow or Loch Calder, a place's mere or tarn (Ashcombe Mere), Heron Lake, a river's falls (Esk Falls), or the Weeping Falls.",
      size: function () { return WATER.river.length * 5 + TOWN.pre.length * TOWN.suf.length * WATER.lake.length + WATER.bare.length * 2 + WATER.adj.length * 2; },
      make: function () {
        var r = Math.random();
        if (r < 0.1) return "The River " + pick(WATER.river);
        if (r < 0.24) return "River " + pick(WATER.river);
        if (r < 0.37) return "Lake " + riverName();
        if (r < 0.43) return "Loch " + riverName();
        if (r < 0.63) { var p = placeWord(function (w) { return !/(mere|well|brook|mouth|pool|side)$/.test(w); }); return p && p + " " + pick(WATER.lake); }
        if (r < 0.76) return pick(WATER.bare) + " " + (Math.random() < 0.75 ? "Lake" : "Tarn");
        if (r < 0.9) return riverName() + " Falls";
        return "The " + pick(WATER.adj) + " " + pick(WATER.fall);
      }
    },
    {
      id: "coast", kind: "place",
      blurb: "Coasts and seas: the Shingle Strand, Wreckers' Cove, a place's bay or point (Ashcombe Bay), Cape and a name, or a whole sea (the Grey Narrows).",
      size: function () { return COAST.adj.length * COAST.feat.length + COAST.who.length * COAST.feat.length + TOWN.pre.length * TOWN.suf.length * COAST.named.length + COAST.bare.length * COAST.bareFeat.length + WATER.river.length + COAST.seaAdj.length * COAST.sea.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.11) return "The " + pick(COAST.adj) + " " + pick(COAST.feat);
        if (r < 0.27) return pick(COAST.who) + " " + pick(COAST.feat);
        if (r < 0.52) { var p = placeWord(); return p && p + " " + pick(COAST.named); }
        if (r < 0.77) return pick(COAST.bare) + " " + pick(COAST.bareFeat);
        if (r < 0.9) return "Cape " + riverName();
        return "The " + pick(COAST.seaAdj) + " " + pick(COAST.sea);
      }
    },
    {
      id: "wild", kind: "place",
      blurb: "Marshes, moors and plains: the Curlew Fens, the Endless Steppe, a place's moor or levels (Harrowley Moor, Saltwick Levels).",
      size: function () { return WILD.adj.length * WILD.feat.length + TOWN.pre.length * TOWN.suf.length * WILD.named.length; },
      make: function () {
        if (Math.random() < 0.24) return "The " + pick(WILD.adj) + " " + pick(WILD.feat);
        var n = pick(WILD.named);
        var p = placeWord(function (w) { return !new RegExp(n.toLowerCase().replace(/s$/, "") + "s?$").test(w); });
        return p && p + " " + n;
      }
    },
    {
      id: "guild", kind: "group",
      blurb: "Trade guilds: the Guild of Lamplighters, the Glassblowers' Guild, the Worshipful Company of Coopers, a town's own (the Wexford Chandlers' Guild), or a guild's hall.",
      size: function () { var t = GUILD.trade.length; return t * (4 + GUILD.hall.length + GUILD.honour.length) + t * TOWN.pre.length * TOWN.suf.length; },
      make: function () {
        var t = pick(GUILD.trade), r = Math.random();
        if (r < 0.24) return "The Guild of " + t;
        if (r < 0.48) return "The " + possessive(t) + " Guild";
        if (r < 0.62) return "The Worshipful Company of " + t;
        if (r < 0.72) return "The " + pick(GUILD.honour) + " of " + t;
        if (r < 0.82) return "The " + possessive(t) + " " + pick(GUILD.hall);
        var p = word(pick(TOWN.pre), pick(TOWN.suf));
        return p && "The " + p + " " + possessive(t) + " Guild";
      }
    },
    {
      id: "company", kind: "group",
      blurb: "Businesses, from a corner shop to a trading house: Tilda's Bakehouse, the Copper Kettle Smithy, Hask & Daughters, Thornley Ironworks, Ostbridge & Vane, Moneylenders, the Saltmarsh Trading Company, House Merrow Shipping, and the odd free company of sellswords.",
      size: function () {
        var s = surnameCount();
        return COMPANY.given.length * COMPANY.shop.length + COMPANY.tag.length * COMPANY.thing.length * COMPANY.shop.length
          + s * COMPANY.kin.length * (1 + COMPANY.works.length) + s * s * (1 + COMPANY.calling.length) + s * COMPANY.works.length
          + COMPANY.region.length * COMPANY.big.length * (1 + COMPANY.royal.length) + s * COMPANY.house.length + COMPANY.merc.length * SOCIETY.noun.length;
      },
      make: function () {
        var r = Math.random();
        // Small: a shop with its keeper's or its sign's name.
        if (r < 0.14) return pick(COMPANY.given) + "'s " + pick(COMPANY.shop);
        if (r < 0.24) return "The " + pick(COMPANY.tag) + " " + pick(COMPANY.thing) + " " + pick(COMPANY.shop);
        // Family firms.
        if (r < 0.38) {
          var f = surname(); if (!f) return null;
          var k = pick(COMPANY.kin);
          return f + " " + k + (Math.random() < 0.35 && /Brothers|Sisters/.test(k) ? " " + pick(COMPANY.works) : "");
        }
        // Medium: partners, works, a town's own.
        if (r < 0.52) {
          var a = surname(), b = surname(); if (!a || !b || a === b) return null;
          return a + " & " + b + (Math.random() < 0.5 ? ", " + pick(COMPANY.calling) : "");
        }
        if (r < 0.64) { var s = surname(); return s && s + " " + pick(COMPANY.works); }
        if (r < 0.72) { var p = word(pick(TOWN.pre), pick(TOWN.suf)); return p && "The " + p + " " + pick(["Brewing Company", "Carting Company", "Milling Company", "Building Company", "Ropewalk", "Bank", "Carriers"]); }
        // Large: trading houses and chartered companies.
        if (r < 0.84) return "The " + pick(COMPANY.region) + " " + pick(COMPANY.big);
        if (r < 0.9) { var h = surname(); return h && "House " + h + " " + pick(COMPANY.house); }
        if (r < 0.95) return "The " + pick(COMPANY.royal) + " " + pick(COMPANY.region) + " Company";
        if (r < 0.975) { var x = surname(), y = surname(); return x && y && x !== y ? x + ", " + y + " & Co." : null; }
        // A few sellswords.
        return Math.random() < 0.5
          ? "The Free Company of the " + pick(COMPANY.merc) + " " + pick(SOCIETY.noun)
          : "The " + pick(COMPANY.merc) + " " + pick(SOCIETY.noun) + " Company";
      }
    },
    {
      id: "order", kind: "group",
      blurb: "Orders, brotherhoods and secret societies: the Order of the Silent Key, the Veiled Circle, the Keepers of the Hourglass, the Brotherhood of the Ashen Rose.",
      size: function () { var a = SOCIETY.adj.length, n = SOCIETY.noun.length; return a * n * 3 + a * SOCIETY.body.length + SOCIETY.who.length * n * (1 + a); },
      make: function () {
        var r = Math.random();
        if (r < 0.24) return "The Order of the " + pick(SOCIETY.adj) + " " + pick(SOCIETY.noun);
        if (r < 0.46) return "The " + pick(SOCIETY.adj) + " " + pick(SOCIETY.body);
        if (r < 0.62) return "The " + pick(SOCIETY.who) + " of the " + (Math.random() < 0.5 ? pick(SOCIETY.adj) + " " : "") + pick(SOCIETY.noun);
        if (r < 0.76) return "The " + pick(["Brotherhood", "Sisterhood", "Society", "Fellowship", "Covenant"]) + " of the " + pick(SOCIETY.adj) + " " + pick(SOCIETY.noun);
        return "The " + pick(SOCIETY.adj) + " " + pick(SOCIETY.noun);
      }
    },
    {
      id: "boat", kind: "thing",
      blurb: "Fishing boats, river boats and ferries, named by the folk who work them: Nan's Shrimper, Dorothy May, Little Wren, Good Hope.",
      size: function () { return BOAT.owner.length * BOAT.craft.length + BOAT.given.length * BOAT.second.length + BOAT.small.length * 2 + BOAT.homely.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.25) return pick(BOAT.owner) + " " + pick(BOAT.craft);
        if (r < 0.52) { var g = pick(BOAT.given), s = pick(BOAT.second); return g + " " + s; }
        if (r < 0.7) return "Little " + pick(BOAT.small);
        if (r < 0.82) return pick(BOAT.small);
        return pick(BOAT.homely);
      }
    },
    {
      id: "merchant", kind: "thing",
      blurb: "Merchantmen proud of their port, their cargo or their owner: the Calder Lady, Pride of Wexford, the Golden Bounty, the Saffron Trader, Kessel's Venture.",
      size: function () { var p = MERCHANT.port.length * TOWN.suf.length; return p * MERCHANT.kind.length + p + MERCHANT.adj.length * MERCHANT.goods.length + MERCHANT.cargo.length * MERCHANT.hold.length + MERCHANT.owner.length * MERCHANT.owned.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.24) { var p = word(pick(MERCHANT.port), pick(TOWN.suf)); return p && "The " + p + " " + pick(MERCHANT.kind); }
        if (r < 0.36) { var q = word(pick(MERCHANT.port), pick(TOWN.suf)); return q && "Pride of " + q; }
        if (r < 0.6) return "The " + pick(MERCHANT.adj) + " " + pick(MERCHANT.goods);
        if (r < 0.8) return "The " + pick(MERCHANT.cargo) + " " + pick(MERCHANT.hold);
        return pick(MERCHANT.owner) + " " + pick(MERCHANT.owned);
      }
    },
    {
      id: "warship", kind: "thing",
      blurb: "Ships of war: a word to live up to (Resolute, Thunderer), something with teeth (the Iron Wyvern), the fleet's own (the Kingfleet's Vigilant), a realm's fury, or a sovereign of the narrows.",
      size: function () { var v = WARSHIP.virtue.length; return v + WARSHIP.lone.length + WARSHIP.beast.length * WARSHIP.fierce.length + WARSHIP.fleet.length * v + REALM.root.length * REALM.suf.length * WARSHIP.wrath.length + WARSHIP.waters.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.32) return pick(WARSHIP.virtue);
        if (r < 0.52) return "The " + pick(WARSHIP.fierce) + " " + pick(WARSHIP.beast);
        if (r < 0.62) return pick(WARSHIP.lone);
        if (r < 0.78) return "The " + pick(WARSHIP.fleet) + " " + pick(WARSHIP.virtue);
        if (r < 0.92) { var n = word(pick(REALM.root), pick(REALM.suf)); return !n || /[aeiouy]{3}/i.test(n) ? null : n + "'s " + pick(WARSHIP.wrath); }
        return "Sovereign of the " + pick(WARSHIP.waters);
      }
    },
    {
      id: "kobold", kind: "person",
      blurb: "Quick, clicking kobold names, a syllable or two (Kesk, Yipka), with a name earned in the tunnels (Sparktail, Flintsnout) or their warren (of the Ember Warren).",
      size: function () { return KOBOLD.a.length * KOBOLD.b.length * (KOBOLD.fa.length * KOBOLD.fb.length + KOBOLD.warren.length * KOBOLD.den.length); },
      make: function () {
        var g = word(pick(KOBOLD.a), pick(KOBOLD.b) || null);
        if (!g) return null;
        return Math.random() < 0.2 ? g + " of the " + pick(KOBOLD.warren) + " " + pick(KOBOLD.den) : g + " " + pick(KOBOLD.fa) + pick(KOBOLD.fb);
      }
    },
    {
      id: "leshy", kind: "person",
      blurb: "Leshies are named for what they grew from: a plant and a soft ending (Thistlewisp, Mossling, Briarbell), sometimes with the grove they woke in.",
      size: function () { return LESHY.a.length * LESHY.b.length * (1 + LESHY.grove.length * LESHY.place.length); },
      make: function () {
        var g = word(pick(LESHY.a), pick(LESHY.b));
        if (!g) return null;
        return Math.random() < 0.3 ? g + " of the " + pick(LESHY.grove) + " " + pick(LESHY.place) : g;
      }
    },
    {
      id: "catfolk", kind: "person",
      blurb: "Soft, purring catfolk names (Mirra, Kessa, Talwen) with a hunting name earned young (Soft-Step, Quick-Ear, Moon-Whisker).",
      size: function () { return CAT.a.length * CAT.b.length * CAT.fa.length * CAT.fb.length; },
      make: function () {
        var g = word(pick(CAT.a), pick(CAT.b));
        if (!g) return null;
        var a = pick(CAT.fa), b = pick(CAT.fb);
        return g + " " + a + "-" + b;
      }
    },
    {
      id: "ratfolk", kind: "person",
      blurb: "Quick, clever ratfolk names (Skittle, Nibby, Tesik) with a family name from the trade or the hoard (Buttoncounter, Rivetfinder, Crumbsniff).",
      size: function () { return RAT.a.length * RAT.b.length * RAT.fa.length * RAT.fb.length; },
      make: function () {
        var b = pick(RAT.b);
        var g = b ? word(pick(RAT.a), b) : pick(RAT.a);
        return g && g + " " + pick(RAT.fa) + pick(RAT.fb);
      }
    },
    {
      id: "kitsune", kind: "person",
      blurb: "Light, open kitsune names of two or three syllables (Kanami, Yoruko, Sahime), with a fox-name for the tail they show (Ambertail, Mistwhisker).",
      size: function () { return KITSUNE.a.length * KITSUNE.b.length * KITSUNE.c.length * KITSUNE.fa.length * KITSUNE.fb.length; },
      make: function () {
        var g = pick(KITSUNE.a) + pick(KITSUNE.b) + pick(KITSUNE.c);
        // No doubled letter and no syllable said twice (Ririru).
        if (g.length > 8 || /(.)\1/.test(g.toLowerCase()) || /(..).?\1/.test(g.toLowerCase())) return null;
        return g + " " + pick(KITSUNE.fa) + pick(KITSUNE.fb);
      }
    },
    {
      id: "tengu", kind: "person",
      blurb: "Clipped, cawing tengu names (Kraku, Ruki, Tenro) with a name for the wing or the beak (Inkfeather, Stormbeak, Rainquill).",
      size: function () { return TENGU.a.length * TENGU.b.length * TENGU.fa.length * TENGU.fb.length; },
      make: function () {
        var g = word(pick(TENGU.a), pick(TENGU.b));
        return g && g + " " + pick(TENGU.fa) + pick(TENGU.fb);
      }
    },
    {
      id: "dragonborn", kind: "person",
      blurb: "Hard, ringing dragonborn given names (Torash, Vexar, Sulinn) and a long clan name before them or after (Voranthar, Kesharmir).",
      size: function () { return DRAGON.a.length * DRAGON.b.length * DRAGON.ca.length * DRAGON.cb.length * DRAGON.cc.length; },
      make: function () {
        var g = word(pick(DRAGON.a), pick(DRAGON.b));
        var c1 = word(pick(DRAGON.ca), pick(DRAGON.cb));
        var c = c1 && word(c1, pick(DRAGON.cc));
        // The clan must not echo the given name (Qorak Qorarul).
        if (!g || !c || c.length > 11 || g.slice(0, 3) === c.slice(0, 3)) return null;
        return g + " " + c;
      }
    },
    {
      id: "tiefling", kind: "person",
      blurb: "Tieflings take an old infernal-sounding name (Malaris, Zevion, Kasira) or a word they mean to live by, or down (Sorrow, Vigil, Temperance), with the family name of wherever they were raised.",
      size: function () { return (TIEF.a.length * TIEF.b.length + TIEF.virtue.length) * surnameCount(); },
      make: function () {
        var g = Math.random() < 0.35 ? pick(TIEF.virtue) : word(pick(TIEF.a), pick(TIEF.b));
        // Joins that land on a plain word (Mel+on, Zer+os, Mor+on).
        if (g && /^(melon|moron|zeros|demon|venom|lemon|salon|baron|nylon|kalon|ration|lesion|morass|malice|delia|damon)$/i.test(g)) return null;
        var f = surname();
        return g && f && g + " " + f;
      }
    },
    {
      id: "street", kind: "place",
      blurb: "A city's streets, districts and landmarks: Tanner's Row, the Saltgate, Bellfounders' Yard, the Old Exchange, the Lantern Quarter, Fairley Street.",
      size: function () { return STREET.trade.length * STREET.way.length + STREET.gatew.length * STREET.gatek.length + GUILD.trade.length * STREET.hall.length + STREET.old.length * STREET.building.length + STREET.quarter.length * STREET.ward.length + surnameCount() * STREET.way.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.26) return pick(STREET.trade) + "'s " + pick(STREET.way);
        if (r < 0.4) { var w = word(pick(STREET.gatew).replace("'s", "s"), pick(STREET.gatek)); return w && "The " + w; }
        if (r < 0.52) return possessive(pick(GUILD.trade)) + " " + pick(STREET.hall);
        if (r < 0.66) return "The " + pick(STREET.old) + " " + pick(STREET.building);
        if (r < 0.8) return "The " + pick(STREET.quarter) + " " + pick(STREET.ward);
        var s = surname(); return s && s + " " + pick(["Street", "Lane", "Row", "Square", "Walk"]);
      }
    },
    {
      id: "temple", kind: "place",
      blurb: "Temples and shrines: the Shrine of the Quiet Ford, St Odile's, the Lantern House, the Temple of Asha, the Chapel of the Silver Bell.",
      size: function () { return TEMPLE.adj.length * TEMPLE.place.length * 2 + DEITY.saint.length * 2 + TEMPLE.lamp.length * TEMPLE.house.length + deityCount() + TEMPLE.adj.length * TEMPLE.lamp.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.22) return "The Shrine of the " + pick(TEMPLE.adj) + " " + pick(TEMPLE.place);
        if (r < 0.36) return "St " + pick(DEITY.saint) + "'s" + (Math.random() < 0.4 ? " " + pick(["Chapel", "Well", "Abbey", "Church", "Priory"]) : "");
        if (r < 0.52) return "The " + pick(TEMPLE.lamp) + " " + pick(TEMPLE.house);
        if (r < 0.68) { var d = deityName(); return d && "The Temple of " + d; }
        if (r < 0.84) return "The Chapel of the " + pick(TEMPLE.adj) + " " + pick(TEMPLE.lamp);
        var p = word(pick(TOWN.pre), pick(TOWN.suf)); return p && p + " " + pick(["Abbey", "Priory", "Minster", "Kirk"]);
      }
    },
    {
      id: "house", kind: "group",
      blurb: "Noble houses: a family name, its seat and its motto, as it would be cried at a feast (House Varro of Kettlebridge — We Hold).",
      size: function () { return (HOUSE.noble.length * HOUSE.end.length + surnameCount()) * TOWN.pre.length * TOWN.suf.length * 8; },
      make: function () {
        var n = Math.random() < 0.6 ? word(pick(HOUSE.noble), pick(HOUSE.end)) : surname();
        var seat = word(pick(TOWN.pre), pick(TOWN.suf));
        if (!n || !seat) return null;
        var m, r = Math.random();
        if (r < 0.18) m = "We " + pick(HOUSE.verb);
        else if (r < 0.32) m = pick(HOUSE.adv) + " " + pick(HOUSE.adj);
        else if (r < 0.48) { var a = pick(HOUSE.noun), b = pick(HOUSE.noun); if (a === b) return null; m = "By " + a + " and " + b; }
        else if (r < 0.62) m = "The " + pick(HOUSE.noun) + " " + pick(HOUSE.verbs);
        else if (r < 0.74) m = pick(HOUSE.adj) + " in " + pick(["Storm", "Frost", "Fire", "Flood", "Winter", "Darkness", "Need", "Silence", "Grief", "Battle", "Exile", "Plenty"]);
        else if (r < 0.86) m = "First to the " + pick(["Wall", "Gate", "Breach", "Field", "Bridge", "Fire"]);
        else m = pick(["Nothing Unpaid", "What Is Ours", "Root and Branch", "Not Yet", "Still Here", "None Forgotten", "Mind the Tide", "Hold the Line", "Ask No Quarter", "Bread Before Gold"]);
        return "House " + n + " of " + seat + " — " + m;
      }
    },
    {
      id: "deity", kind: "person",
      blurb: "Gods with the name they're called on by (Asha the Lantern-Bearer, the Lady of Locks, Ilura of the Long Roads), and saints of a place or a virtue (Saint Odile of the Ford).",
      size: function () { return deityCount() * (DEITY.thing.length * DEITY.doer.length + DEITY.of.length + DEITY.adj.length) + DEITY.title.length * DEITY.realm.length + DEITY.saint.length * (DEITY.seat.length + DEITY.adj.length); },
      make: function () {
        var r = Math.random();
        if (r < 0.34) { var d = deityName(); return d && d + " the " + pick(DEITY.thing) + "-" + pick(DEITY.doer); }
        if (r < 0.48) return "The " + pick(DEITY.title) + " of " + pick(DEITY.realm);
        if (r < 0.62) { var e = deityName(); return e && e + " of the " + pick(DEITY.of); }
        if (r < 0.7) { var f = deityName(); return f && f + " the " + pick(DEITY.adj); }
        if (r < 0.9) return "Saint " + pick(DEITY.saint) + " of the " + pick(DEITY.seat);
        return "Saint " + pick(DEITY.saint) + " the " + pick(DEITY.adj);
      }
    },
    {
      id: "animal", kind: "thing",
      blurb: "Horses, hounds, pets and the ship's cat: Old Biscuit, Duchess, Grey Nell, Sir Pudding, and now and then a Thunderhoof.",
      size: function () { return ANIMAL.homely.length * (2 + ANIMAL.sir.length) + ANIMAL.grand.length + ANIMAL.plain.length * ANIMAL.tint.length + ANIMAL.fa.length * ANIMAL.fb.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.28) return pick(ANIMAL.homely);
        if (r < 0.42) return "Old " + pick(ANIMAL.homely);
        if (r < 0.58) return pick(ANIMAL.grand);
        if (r < 0.76) return pick(ANIMAL.tint) + " " + pick(ANIMAL.plain);
        if (r < 0.9) return pick(ANIMAL.sir) + " " + pick(ANIMAL.homely);
        return word(pick(ANIMAL.fa), pick(ANIMAL.fb));
      }
    },
    {
      id: "book", kind: "thing",
      blurb: "Books, scrolls and documents: A Treatise on the Tides of Varn, the Ledger of Brother Cael, the Book of Small Mercies, Nine Sermons on Salt.",
      size: function () { return BOOK.form.length * (BOOK.topic.length + BOOK.placed.length * BOOK.of.length) + BOOK.keeper.length * BOOK.who.length + BOOK.book.length * BOOK.bookof.length + BOOK.num.length * BOOK.many.length * BOOK.topic.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.22) return pick(BOOK.form) + " " + pick(BOOK.topic);
        if (r < 0.34) return pick(BOOK.form) + " " + pick(BOOK.placed) + " of " + pick(BOOK.of);
        if (r < 0.58) return "The " + pick(BOOK.keeper) + " of " + pick(BOOK.who);
        if (r < 0.78) return "The " + pick(BOOK.book) + " of " + pick(BOOK.bookof);
        return pick(BOOK.num) + " " + pick(BOOK.many) + " on " + pick(BOOK.topic);
      }
    },
    {
      id: "item", kind: "thing",
      blurb: "Magic items and named weapons: Morrowbite, the Ember Blade; the Widow's Lantern; Ysolde's Mirror; the Weeping Spear.",
      size: function () { return ITEM.a.length * ITEM.b.length * (1 + ITEM.adj.length * ITEM.weapon.length) + ITEM.who.length * ITEM.thing.length + ITEM.owner.length * ITEM.thing.length + ITEM.adj.length * ITEM.weapon.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.34) { var n = word(pick(ITEM.a), pick(ITEM.b)); if (!n) return null; return Math.random() < 0.55 ? n + ", the " + pick(ITEM.adj) + " " + pick(ITEM.weapon) : n; }
        if (r < 0.6) return "The " + pick(ITEM.who) + " " + pick(ITEM.thing);
        if (r < 0.78) return pick(ITEM.owner) + "'s " + pick(ITEM.thing);
        return "The " + pick(ITEM.adj) + " " + pick(ITEM.weapon);
      }
    },
    {
      id: "battle", kind: "thing",
      blurb: "Battles and history: the Siege of Harrowmere, the Salt Riots, the Long Winter, the War of the Two Crowns, the Kettlebridge Accord.",
      size: function () { var p = TOWN.pre.length * TOWN.suf.length; return BATTLE.act.length * p + BATTLE.goods.length * BATTLE.unrest.length + BATTLE.adj.length * BATTLE.time.length + BATTLE.war.length + p * BATTLE.after.length + BATTLE.num.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.3) { var p = word(pick(TOWN.pre), pick(TOWN.suf)); return p && "The " + pick(BATTLE.act) + " of " + p; }
        if (r < 0.46) return "The " + pick(BATTLE.goods) + " " + pick(BATTLE.unrest);
        if (r < 0.62) return "The " + pick(BATTLE.adj) + " " + pick(BATTLE.time);
        if (r < 0.74) return "The War of the " + pick(["Two Crowns", "Three Sisters", "Broken Oath", "Bells", "Ledgers", "Pale Banners", "Seven Ports", "Ninth Bridge", "Black Sails", "Twin Thrones", "Salt Roads", "Lanterns"]);
        if (r < 0.92) { var q = word(pick(TOWN.pre), pick(TOWN.suf)); return q && "The " + q + " " + pick(BATTLE.after); }
        return "The " + pick(BATTLE.num) + " Days' War";
      }
    },
    {
      id: "festival", kind: "thing",
      blurb: "Festivals and holidays: Lanternmas, the Feast of First Barley, Drowning Night, the Goose Fair, St Odile's Day, the Blessing of the Boats.",
      size: function () { return FEST.mas.length + FEST.feast.length * FEST.crop.length + FEST.of.length + FEST.night.length * FEST.when.length + FEST.fair.length + DEITY.saint.length + FEST.bless.length; },
      make: function () {
        var r = Math.random();
        if (r < 0.18) return word(pick(FEST.mas), "mas");
        if (r < 0.27) return "The Feast of " + pick(FEST.feast) + " " + pick(FEST.crop);
        if (r < 0.36) return "The Feast of the " + pick(FEST.of);
        if (r < 0.58) return pick(FEST.night) + " " + pick(FEST.when);
        if (r < 0.72) return "The " + pick(FEST.fair) + " Fair";
        if (r < 0.86) return "St " + pick(DEITY.saint) + "'s " + pick(["Day", "Eve", "Night", "Fair"]);
        return "The Blessing of the " + pick(FEST.bless);
      }
    }
  ];

  // Labels and order come from name-styles.js, shared with the readout:
  // people first (the humans together), then places, groups and ships.
  var ORDER = window.QB_NAME_STYLES.map(function (s) { return s.id; });
  var LABEL = {};
  window.QB_NAME_STYLES.concat(window.QB_NAME_RETIRED).forEach(function (s) { LABEL[s.id] = s.label; });
  STYLES.forEach(function (s) { s.label = LABEL[s.id]; });
  STYLES.sort(function (x, y) { return ORDER.indexOf(x.id) - ORDER.indexOf(y.id); });

  /* Never offer a famous character's name, or anything rude across a join. */
  var FAMOUS = /^(frodo|bilbo|samwise|meriadoc|pippin|peregrin|gandalf|aragorn|boromir|faramir|eowyn|legolas|elrond|galadriel|arwen|elendil|feanor|luthien|thranduil|celeborn|earendil|glorfindel|haldir|finrod|idril|tauriel|elwing|nimrodel|amroth|celebrian|gimli|thorin|balin|dwalin|bofur|bombur|gloin|oin|dain|drizzt|elminster|tasslehoff|raistlin)\b/i;
  // Each word on its own: inside a word, anything; as a whole word or a word's start, the short ones.
  var RUDE_IN = /(fuck|shit|cunt|piss|twat|wank|slut|whore|nazi|retard|bitch|bastard|sperm)/i;
  var RUDE_WORD = /^(cock|dick|tits?|anal|arse|ass|crap|damn|fag|nig|nigg\w*|kike|spic|chink|coon|homo|rape|semen|cum|poo|turd|knob|prick|slag)$/i;
  var RUDE_START = /^(arse|anal|fag|nigg|kike|cunt|wank)/i;
  /* Said aloud at the table, a name has to flow. Within a word, two hard stops
     side by side (the d|g of "Godgyth") or four consonants running trip the
     tongue; three running are fine only when they hold a pair we say as one
     sound (th, sh, ch, ng, ck, st) or are an easy run like ndr or mbl. */
  function flows(word) {
    var w = word.toLowerCase();
    if (/[bdgkpt][bdgkpt]|hh/.test(w.replace(/ck/g, "k"))) return false;
    var runs = w.match(/[^aeiouy\s'-]{3,}/g) || [];
    return runs.every(function (r) {
      if (r.length > 3) return false;
      return /th|sh|ch|ng|ck|st/.test(r) || /^(ndr|ldr|ntr|mbr|mbl|ndl|rdr|lfr|rtr|nkl)$/.test(r);
    });
  }
  /* Famous inns, ships and places from books and published settings. */
  var FAMOUS_PLACE = /\b(prancing pony|green dragon|leaky cauldron|three broomsticks|yawning portal|golden perch|ivy bush|mended drum|broken drum|elfsong|hog'?s head|black pearl|flying dutchman|rivendell|mordor|gondor|rohan|shire|neverwinter|waterdeep|baldur|candlekeep|absalom|golarion|sandpoint|varisia|castle black|winterfell|king'?s landing|hogwarts|diagon|dragonreach|whiterun|riften|solitude|ankh|unseen university|bree|mirkwood|isengard|moria|erebor|dale|lonely mountain)\b/i;
  function ok(name, style) {
    if (!name || FAMOUS.test(name) || FAMOUS_PLACE.test(name) || /tinkerbell|baggins|gamgee|brandybuck/i.test(name)) return false;
    if (style && style.kind === "person" && !name.split(/[\s-]+/).every(flows)) return false;
    if (style && style.kind === "person" && name.split(/[\s-]+/).some(function (w) { return PUBLISHED.test(w); })) return false;
    return name.split(/[\s'-]+/).every(function (w) { return !RUDE_IN.test(w) && !RUDE_WORD.test(w) && !RUDE_START.test(w); });
  }



  window.QB_NAME_ENGINE = {
    styles: STYLES, ok: ok, pick: pick, word: word, tidy: tidy, possessive: possessive,
    riverName: riverName, placeWord: placeWord, surname: surname, lists: { WATER: WATER, TOWN: TOWN, COAST: COAST, MOUNTAIN: MOUNTAIN }
  };
})();
