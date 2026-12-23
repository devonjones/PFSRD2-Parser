"""Actions printed in both editions. AoN links no Actions page to its other edition.

Paired by exact name between the core books: Core Rulebook, Advanced Player's Guide and
Gamemastery Guide against Player Core, Player Core 2 and GM Core. Renamed actions are
paired by hand. bin/pf2_action_load fails if a pair's names or editions disagree.
"""

REMASTERED_ACTIONS = {
    1: 2254,  # Call on Ancient Blood
    2: 2801,  # Quick Alchemy
    3: 2802,  # Rage
    5: 2807,  # Retributive Strike
    6: 2810,  # Glimpse of Redemption
    7: 2808,  # Liberating Step
    9: 2817,  # Flurry of Blows
    10: 2257,  # Hunt Prey
    11: 2258,  # Debilitating Strike
    12: 2259,  # Master Strike
    13: 2260,  # Drain Bonded Item
    14: 2273,  # Badger Rage
    15: 2275,  # Bear Hug
    16: 2276,  # Flyby Attack
    17: 2278,  # Cat Pounce
    18: 2280,  # Darting Attack
    19: 2281,  # Gallop
    20: 2285,  # Constrict
    22: 2363,  # Decipher Writing
    23: 2364,  # Earn Income
    24: 2365,  # Identify Magic
    25: 2366,  # Learn a Spell
    26: 2367,  # Recall Knowledge
    27: 2368,  # Subsist
    28: 2369,  # Balance
    29: 2370,  # Tumble Through
    30: 2371,  # Maneuver in Flight
    31: 2372,  # Squeeze
    32: 2373,  # Borrow an Arcane Spell
    33: 2374,  # Climb
    34: 2375,  # Force Open
    35: 2376,  # Grapple
    36: 2377,  # High Jump
    37: 2378,  # Long Jump
    38: 2380,  # Shove
    39: 2381,  # Swim
    40: 2382,  # Trip
    41: 2383,  # Disarm
    42: 2384,  # Repair
    43: 2385,  # Craft
    44: 2386,  # Identify Alchemy
    45: 2387,  # Create a Diversion
    46: 2388,  # Impersonate
    47: 2389,  # Lie
    48: 2390,  # Feint
    49: 2391,  # Gather Information
    50: 2392,  # Make an Impression
    51: 2393,  # Request
    52: 2394,  # Coerce
    53: 2395,  # Demoralize
    54: 2396,  # Administer First Aid
    55: 2397,  # Treat Disease
    56: 2398,  # Treat Poison
    57: 2399,  # Treat Wounds
    58: 2400,  # Command an Animal
    59: 2401,  # Perform
    60: 2402,  # Create Forgery
    61: 2403,  # Conceal an Object
    62: 2404,  # Hide
    63: 2405,  # Sneak
    64: 2406,  # Sense Direction
    65: 2407,  # Cover Tracks
    66: 2408,  # Track
    67: 2409,  # Palm an Object
    68: 2410,  # Steal
    69: 2411,  # Disable a Device
    70: 2412,  # Pick a Lock
    71: 2621,  # Refocus
    72: 2734,  # Cast a Spell
    74: 2311,  # Dismiss
    75: 2292,  # Aid
    76: 2293,  # Crawl
    77: 2294,  # Delay
    78: 2295,  # Drop Prone
    79: 2296,  # Escape
    80: 2297,  # Interact
    81: 2298,  # Leap
    82: 2299,  # Ready
    83: 2300,  # Release
    84: 2301,  # Seek
    85: 2302,  # Sense Motive
    86: 2303,  # Stand
    87: 2304,  # Step
    88: 2305,  # Stride
    89: 2306,  # Strike
    90: 2307,  # Take Cover
    91: 2308,  # Arrest a Fall
    92: 2309,  # Avert Gaze
    93: 2310,  # Burrow
    94: 2312,  # Fly
    95: 2313,  # Grab an Edge
    96: 2314,  # Mount
    97: 2315,  # Point Out
    98: 2316,  # Raise a Shield
    289: 2799,  # Invest an Item
    342: 2665,  # Support
    471: 3475,  # Bullying Press
    472: 3476,  # Deceptive Sidestep
    473: 3477,  # Sense Weakness
    474: 3478,  # Dueling Counter
    475: 3479,  # Change Tradition Focus
    480: 2725,  # Influence
    481: 2726,  # Discover
    482: 3516,  # Board
    484: 3518,  # Run Over
    485: 3519,  # Stop
    486: 3520,  # Take Control
    511: 2622,  # Avoid Notice
    512: 2623,  # Defend
    513: 2624,  # Detect Magic
    514: 2625,  # Follow the Expert
    515: 2626,  # Hustle
    516: 2627,  # Investigate
    517: 2628,  # Repeat a Spell
    518: 2629,  # Scout
    519: 2630,  # Search
    520: 2632,  # Affix a Talisman
    521: 2633,  # Long-Term Rest
    522: 2634,  # Retraining
    541: 2255,  # Jinx
    544: 2811,  # Pursue a Lead
    545: 2812,  # Clue In
    546: 2813,  # Devise a Stratagem
    547: 2814,  # Quick Tincture
    548: 2815,  # Expeditious Inspection
    549: 2816,  # Pointed Question
    550: 2818,  # Confident Finisher
    551: 2819,  # Opportune Riposte
    552: 2809,  # Iron Command
    553: 2804,  # Selfish Shield
    554: 2806,  # Destructive Vengeance
    555: 2271,  # Frightening Display
    556: 2272,  # Throw Rock
    557: 2274,  # Wing Thrash
    558: 2277,  # Boar Charge
    559: 2279,  # Death Roll
    561: 2283,  # Grab and Sting
    562: 2284,  # Shred
    601: 2900,  # Call Companion
}

RENAMED_ACTIONS = {
    8: 2256,  # Attack of Opportunity: Reactive Strike
    21: 2286,  # Knockdown: Takedown
    73: 2317,  # Sustain a Spell: Sustain
    99: 2317,  # Sustain an Activation: Sustain
    483: 3517,  # Drive: Drive (Varies)
    560: 2282,  # Breath Weapon: Fire Breath
}


def _other_editions():
    """aonid -> the aonids of the same action in the other edition, both ways."""
    others = {}
    for legacy, remastered in [*REMASTERED_ACTIONS.items(), *RENAMED_ACTIONS.items()]:
        others.setdefault(legacy, []).append(remastered)
        others.setdefault(remastered, []).append(legacy)
    return others


OTHER_EDITIONS = _other_editions()
