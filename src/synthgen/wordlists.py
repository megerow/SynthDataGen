"""Word lists for fictional entities. Everything here is invented or generic.

Names are assembled from syllables, so output looks plausible without copying real clients,
matters, or people. Accidental collisions with real names are possible in principle; the
leak check against the firm's denylist is the control for that.
"""

FIRST_NAMES = [
    "Alex", "Ari", "Bailey", "Blake", "Casey", "Cameron", "Dana", "Devon", "Drew", "Elliot",
    "Emery", "Finley", "Gray", "Harper", "Hayden", "Indigo", "Jamie", "Jordan", "Kai", "Kendall",
    "Lane", "Logan", "Morgan", "Noel", "Oakley", "Parker", "Quinn", "Reese", "Riley", "Robin",
    "Rowan", "Sage", "Sam", "Shay", "Skyler", "Sydney", "Tatum", "Taylor", "Teagan", "Wren",
    "Adrian", "Beatrix", "Cecil", "Delia", "Emil", "Fiona", "Gideon", "Helena", "Ivan", "Juno",
    "Kira", "Leon", "Marta", "Nikolai", "Odette", "Pavel", "Rosa", "Stellan", "Tessa", "Viktor",
    # Added for variety: real but uncommon, mostly gender-neutral given names. Only ever paired
    # with invented surnames, so no full name should match a real person.
    "Ainsley", "Alden", "Ames", "Arden", "Ardis", "Ashby", "Aspen", "Aubrey", "Avery", "Bay",
    "Beck", "Bellamy", "Bexley", "Briar", "Brooks", "Calloway", "Carey", "Cassidy", "Cedar",
    "Chase", "Clay", "Cleo", "Coby", "Corin", "Dakota", "Dale", "Denver", "Devin", "Dion",
    "Easton", "Eden", "Ellis", "Ember", "Emerson", "Everett", "Ezra", "Fallon", "Farrell",
    "Fenn", "Fern", "Flynn", "Frankie", "Gale", "Garnet", "Gentry", "Glenn", "Greer", "Hadley",
    "Halsey", "Hart", "Hollis", "Ila", "Imari", "Ivy", "Jade", "Jessamy",
    "Jules", "Justice", "Kelsey", "Kestrel", "Kit", "Lark", "Laurel", "Lennox", "Lior", "Lowen",
    "Lyric", "Marlow", "Merritt", "Micah", "Nova", "Oren", "Orion", "Paxton", "Perry",
    "Phoenix", "Presley", "Remy", "Ridley", "River", "Roan", "Rory", "Rumi", "Salem", "Sasha",
    "Shiloh", "Sloane", "Spencer", "Stevie", "Sutton", "Tate", "Tegan", "Tobin", "Tyne",
    "Vesper", "Wynn", "Yael", "Zephyr", "Zion", "Acacia", "Ainslee", "Alani", "Amari", "Anwen",
    "Arlo", "Atlas", "Aven", "Azariah", "Bellatrix", "Bennet", "Birdie", "Bram", "Braxton",
    "Brisa", "Bryn", "Cade", "Cai", "Caspian", "Cato", "Cypress", "Dallas",
    "Dara", "Darcy", "Delaney", "Dru", "Eames", "Eero", "Ellery", "Elio", "Elm", "Emrys",
    "Evander", "Fable", "Fairfax", "Fox", "Francis", "Gael", "Gem", "Hale", "Haven", "Hollin",
    "Honor", "Ignatius", "Jem", "Jericho", "Joss", "Journey", "Kade", "Kalen",
    "Keegan", "Kerry", "Kieran", "Kiran", "Landry", "Lazlo", "Linden", "Lucian", "Lux",
    "Marlowe", "Maddox", "Mercer", "Milo", "Monroe", "Navid", "Nico", "Nyx", "Onyx", "Ossian",
    "Palmer", "Pippin", "Posey", "Raleigh", "Ren", "Rhodes", "Rue", "Rylan", "Sailor",
    "Saville", "Sawyer", "Selby", "Seren", "Sidney", "Soren", "Stone", "Sunny", "Tamsin",
    "Thane", "Tiernan", "Toby", "Torin", "Tristan", "Ulla", "Uriel", "Vale", "Vance", "Vida",
    "Wade", "Wells", "Westin", "Wilder", "Winslow", "Wyatt", "Xan", "Yarrow", "Zane", "Zora",
    "Abbot", "Adair", "Ansel", "Arrow", "Ashton", "Aurelio", "Barlow", "Beau", "Bowie",
    "Cairo", "Canyon", "Carmel", "Castor", "Clementine", "Cosmo", "Crew", "Dane", "Dax",
    "Delphine", "Eliot", "Ennis", "Esme", "Fletcher", "Florian", "Griffin",
    "Hartley", "Hayes", "Heron", "Idris", "Iris", "Jasper", "Jett", "Kendrick", "Leif",
    "Lyle", "Magnus", "Marley", "Nell", "Noor", "Odell", "Orla", "Pace",
    "Piper", "Quill", "Rafferty", "Reeve", "Sable", "Sterling", "Tallis", "Thea", "Vaughn",
    "Wescott", "Willa", "Yuri", "Zelda",
]

SURNAME_PREFIXES = [
    "Bren", "Cal", "Dor", "Fen", "Gar", "Hal", "Jor", "Kel", "Lor", "Mar", "Nor", "Pel",
    "Quin", "Ras", "Sel", "Tor", "Val", "Wen", "Yar", "Zan", "Ald", "Bex", "Cor", "Dun",
    "Ash", "Bar", "Bell", "Brad", "Burn", "Cam", "Dar", "Ell", "Fair", "Gil", "Har", "Hen",
    "Kil", "Lan", "Lin", "Mer", "Mil", "Nel", "Oak", "Pen", "Rad", "Rock", "Sher", "Stan",
    "Thorn", "Wal", "Whit", "Win", "Wood", "Yor", "Ber", "Dray", "Eld", "Grey", "Holl", "Ken",
    "Lyn", "Mor", "Pres", "Rey", "Tam", "Wex", "Fal", "Hawk", "Ives", "Jas", "Lam",
]
SURNAME_SUFFIXES = [
    "ford", "wick", "den", "mont", "ley", "son", "ham", "ridge", "stead", "vale", "worth",
    "man", "field", "croft", "by", "ston",
    "land", "wood", "well", "bury", "ton", "ing", "more", "gate", "brook", "bourne", "wall",
    "hurst", "thorpe", "dale", "combe", "mere", "low", "shaw", "wyn", "ard", "ell", "ner",
]

COMPANY_PREFIXES = [
    "Alvor", "Brelm", "Corvan", "Dexil", "Elbra", "Fandor", "Galven", "Hexor", "Ilvane",
    "Jorvik", "Kestra", "Lumor", "Marvel", "Nexor", "Orvane", "Pyrex", "Quorin", "Ravex",
    "Selvan", "Tarvos", "Ulmer", "Vantor", "Wexel", "Xandor", "Yvonex", "Zorvane",
]
COMPANY_KINDS = [
    "Holdings", "Partners", "Industries", "Group", "Systems", "Labs", "Capital", "Logistics",
    "Energy", "Foods", "Media", "Networks", "Materials", "Robotics", "Biologics", "Freight",
]
COMPANY_SUFFIXES = ["LLC", "Inc.", "Ltd.", "Corp.", "LLP", "GmbH", "S.A.", "PLC"]

CITY_PREFIXES = [
    "Port", "North", "South", "East", "West", "Mount", "Lake", "Fort", "New", "Old", "Saint",
]
CITY_ROOTS = [
    "Alvane", "Brelmont", "Corvale", "Dunmere", "Elbright", "Fenwood", "Garvale", "Halbrook",
    "Ilmere", "Jorwick", "Kelmouth", "Lormont", "Marlow", "Norbury", "Pelham", "Quenby",
    "Rasmere", "Selwick", "Torvale", "Valmont", "Wenford", "Yarmouth", "Zandale",
]

COUNTRY_CODES = ["US", "GB", "DE", "FR", "NL", "CA", "AU", "SG", "CH", "IE", "ES", "IT", "SE", "JP"]

PRACTICE_AREAS = [
    "Corporate", "Litigation", "Intellectual Property", "Employment", "Real Estate", "Tax",
    "Antitrust", "Privacy and Data", "Finance", "Regulatory", "Restructuring", "Environmental",
    "Healthcare", "Technology Transactions", "Securities", "Trusts and Estates",
]

MATTER_ACTIONS = [
    ("Acquisition of", "{co}"), ("Merger of", "{co} and {co2}"), ("Financing for", "{co}"),
    ("Licensing Agreement with", "{co}"), ("Trademark Dispute:", "{co} v. {co2}"),
    ("Patent Portfolio Review for", "{co}"), ("Employment Advisory for", "{co}"),
    ("Regulatory Inquiry into", "{co}"), ("Lease Negotiation for", "{co}"),
    ("Commercial Dispute:", "{co} v. {co2}"), ("Restructuring of", "{co}"),
    ("Data Privacy Assessment for", "{co}"), ("Tax Planning for", "{co}"),
    ("Joint Venture between", "{co} and {co2}"), ("Supply Agreement with", "{co}"),
]

# Task codes in the style of the public litigation/activity code sets (L = phase, A = activity).
PHASE_CODES = ["L110", "L120", "L130", "L140", "L190", "L210", "L220", "L230", "L240",
               "L250", "L310", "L320", "L330", "L340", "L350", "L390", "L410", "L430"]
ACTIVITY_CODES = ["A101", "A102", "A103", "A104", "A105", "A106", "A107", "A108", "A109",
                  "A110", "A111", "A112"]

AREA_CODES = ["212", "310", "415", "512", "617", "646", "720", "206"]

# Gendered given names, used when a given_name column is tied to a gender column. Real but
# uncommon names (the same bounded exception as FIRST_NAMES), only ever paired with invented
# surnames. No name is in both lists.
FEMALE_NAMES = [
    "Adela", "Agatha", "Alba", "Aldora", "Alma", "Amabel", "Anika", "Annora", "Ardith",
    "Aretha", "Ariadne", "Aurelia", "Beryl", "Blythe", "Bronwen", "Calla", "Calista", "Cora",
    "Cordelia", "Daphne", "Dilys", "Edith", "Eira", "Elspeth", "Enid", "Eulalia", "Fenella",
    "Fleur", "Freya", "Genevieve", "Greta", "Gwen", "Hazel", "Hester", "Imogen", "Isolde",
    "Jocasta", "Junia", "Kesia", "Lavinia", "Leona", "Lorna", "Lydia", "Mabel", "Marigold",
    "Maren", "Marguerite", "Matilda", "Mirabel", "Nadia", "Nerys", "Octavia", "Olwen",
    "Ottoline", "Philippa", "Rhea", "Rosalind", "Rowena", "Sabine", "Saskia", "Selma",
    "Sibyl", "Signe", "Sunniva", "Tabitha", "Thalia", "Ursula", "Verity", "Vivian", "Winifred",
    "Xanthe", "Ysolde", "Zinnia", "Adelaide", "Agnes", "Aileen", "Alette", "Althea", "Amara",
    "Anneliese", "Antonia", "Aphra", "Arabella", "Astrid", "Auberta", "Bernadette", "Bettina",
    "Brynn", "Camellia", "Carys", "Cecily", "Celeste", "Clarimond", "Colette", "Constance",
    "Cosima", "Dagny", "Delphina", "Dorothea", "Edana", "Eglantine", "Eleri", "Elodie",
    "Elowen", "Emmeline", "Eudora", "Fabia", "Faye", "Felicity", "Fiorella", "Flavia",
    "Florence", "Francesca", "Gemma", "Giselle", "Gwendolen", "Gwyneth", "Henrietta", "Hilde",
    "Honora", "Hypatia", "Ingrid", "Iolanthe", "Isadora", "Isobel", "Janika", "Jessamine",
    "Josephine", "Kaia", "Katya", "Leocadia", "Leonie", "Linnea", "Liesel", "Lucinda",
    "Lysandra", "Magdalena", "Maisie", "Marcella", "Mariel", "Melisande", "Mercedes",
    "Minerva", "Mirren", "Morwenna", "Nerissa", "Nuala", "Odessa", "Ondine", "Ophelia",
    "Oriel", "Pandora", "Perdita", "Petronella", "Primrose", "Rosamund", "Rosalie", "Ruth",
    "Sabrina", "Seraphina", "Sidonie", "Sorcha", "Tamara", "Theodora", "Tilda", "Una",
    "Valda", "Vera", "Viola", "Wilhelmina", "Yvette", "Zelie",
]
MALE_NAMES = [
    "Alaric", "Alistair", "Ambrose", "Anselm", "Barnaby", "Benedict", "Bertram", "Caius",
    "Cedric", "Clement", "Cormac", "Crispin", "Cuthbert", "Dermot", "Dorian", "Duncan",
    "Edmund", "Egbert", "Elias", "Emlyn", "Eustace", "Fabian", "Felix", "Fergus", "Godfrey",
    "Gregor", "Hadrian", "Hamish", "Horatio", "Hugo", "Jarvis", "Lachlan", "Leopold",
    "Lorcan", "Lucius", "Maxwell", "Percival", "Quentin", "Ronan", "Rupert", "Silas",
    "Tobias", "Ulric", "Valentin", "Wilfred", "Abelard", "Adalbert", "Aeneas", "Alphonse",
    "Anders", "Angus", "Archibald", "Augustin", "Baldwin", "Bastian", "Bertie", "Bjorn",
    "Brendan", "Cadogan", "Casimir", "Cornelius", "Cyprian", "Dashiell", "Desmond",
    "Dietrich", "Donovan", "Drystan", "Eamon", "Edric", "Emeric", "Erasmus",
    "Ferdinand", "Florin", "Frederick", "Gareth", "Gaspar", "Gawain", "Gerard", "Gilbert",
    "Gunnar", "Gustav", "Hallam", "Harold", "Hartwin", "Hector", "Humphrey",
    "Ivo", "Jago", "Joachim", "Jorund", "Kaspar", "Lambert", "Lars", "Laurence",
    "Lazarus", "Linus", "Lionel", "Ludovic", "Lukas", "Magnar", "Marius", "Maurice",
    "Merlin", "Meyrick", "Miles", "Montague", "Nathaniel", "Neville", "Nils",
    "Octavian", "Olaf", "Oswald", "Otis", "Pascal", "Peregrine", "Piers", "Quincy",
    "Radcliffe", "Rainer", "Reynold", "Rhys", "Roderick", "Roland", "Rollo", "Rufus",
    "Sebastian", "Severin", "Sigmund", "Sylvester", "Tancred", "Thaddeus",
    "Theo", "Torsten", "Tybalt", "Ulysses", "Valerian", "Vaughan", "Vincent", "Waldo",
    "Walter", "Warrick", "Wendell", "Wolfgang", "Xavier", "Yannick", "Zacharias", "Zeno",
    "Aldous", "Ansgar", "Calder", "Clifton", "Conrad", "Dunstan", "Ewan",
    "Fitzroy", "Garrick", "Harlan", "Ingram", "Jerome", "Kenelm", "Leander", "Mortimer",
    "Osric", "Prosper", "Raphael", "Sinclair", "Tiberius", "Wystan",
]
