"""Checked-in pairings and pins for link_edition_pass (PFSRD2-Parser-9glj).

Every entry is a decision on PFSRD2-Parser-9glj or its children 9glj.1 and 9glj.2 (Devon's of
2026-12-29 or the PM's of 2026-12-31), except SUPERSEDED, the PM's on PFSRD2-Parser-h1mm. A
rename carries its printed source, a pin class its ticket where one exists. Remove a pin with its
ticket's fix.
pf2_edition_entry_load checks the renamed names and the aonids of NOT_PAIRED, BY_LINK_NAME,
GENERAL_TWINS and TWIN_OWNERS against the records. It and pf2_spell_load also run check_targets.
"""

# Types without alternate_link pair by name (case ignored) across editions. A rename maps the
# legacy name to the remastered one: (legacy, remastered, the print that says so).
RENAMED = {
    "Conditions": [
        (
            "flat-footed",
            "off-guard",
            "Devon's ruling on 9glj, 2026-12-29: the Flat-Footed/Off-Guard pair",
        ),
    ],
    "MonsterAbilities": [
        (
            "attack of opportunity",
            "reactive strike",
            "Rage of Elements (PZO2113) intro: Reactive Strike functions like Attack of"
            " Opportunity, but with a more descriptive name",
        ),
        (
            "negative healing",
            "void healing",
            "Rage of Elements (PZO2113) intro: void replaces negative; Monster Core p. 360",
        ),
        *(
            (name, "improved grab, improved knockdown, or improved push", "Monster Core p. 359")
            for name in ("improved grab", "improved knockdown", "improved push")
        ),
    ],
}

# Never paired: Troop Defenses is two different rules under one name, and Form Up and
# Troop Movement have no counterpart.
DIFFERENT_RULE = "different rule, keep"
NOT_PAIRED = {
    ("MonsterAbilities", 44): "Troop Defenses: Bestiary 3 p. 306 counts squares",
    ("MonsterAbilities", 86): "Troop Defenses: NPC Core p. 231 has four segments",
    ("MonsterAbilities", 43): "Form Up (Bestiary 3): no counterpart",
    ("MonsterAbilities", 85): "Troop Movement (NPC Core p. 231): no counterpart",
}

# A remastered record that folds several legacy ones: going back, the link's own name picks.
# Any other name on such a link stops the parse.
BY_LINK_NAME = {
    ("MonsterAbilities", 66): {"improved grab": 27, "improved knockdown": 28, "improved push": 29},
}

# AoN links the general action by name and hits the same-named action of one item or subsystem.
# Such a link goes to the general action of the record's edition, in every record but those in
# TWIN_OWNERS (PM on 9glj.2, 2026-12-31: every link was read in its sentence).
GENERAL_TWINS = {
    ("Actions", 1167): {"legacy": 89, "remastered": 2306},  # Strike of Lady's Chalice
    ("Actions", 1434): {"legacy": 48, "remastered": 2390},  # Feint of Kingmaker's armies
}
# The records that mean a twin: the twins' own pages, and Lady's Chalice (Equipment 1546)
TWIN_OWNERS = {("Actions", 1167), ("Actions", 1434), ("Equipment", 1546)}

# AoN pages without a record: a newer printing of the same rule took their place. A link to one goes
# to the record of the page's own name and edition, or if there is none, to the newest printing the
# page names (PM on PFSRD2-Parser-h1mm, 2026-12-31). From there it follows the edition like any
# other link. All of it is read from the old pages, not guessed from the name. A comment gives the
# newest printing where the page's own edition won.
SUPERSEDED = {
    ("Equipment", 133): 3357,  # Philosopher's Stone
    ("Equipment", 408): 3431,  # Alchemist Goggles
    ("Equipment", 483): 2343,  # Hunter's Arrowhead
    ("Equipment", 500): 1094,  # Final Blade
    ("Equipment", 557): 2009,  # Nightmare Salt
    ("Equipment", 651): 2019,  # Violet Venom
    ("Equipment", 773): 1969,  # Vaccine
    ("Equipment", 846): 2411,  # Astrolabe; superseded by 4027
    ("Equipment", 939): 2016,  # Stupor Poison
    ("Equipment", 1527): 2312,  # Sure-Step Crampons
    ("Equipment", 1541): 3470,  # Peachwood
    ("Equipment", 1543): 3472,  # Peachwood Weapon
    ("Equipment", 2875): 3286,  # Acid Flask
    ("Equipment", 2876): 3287,  # Alchemist's Fire
    ("Equipment", 2878): 3295,  # Glue Bomb
    ("Equipment", 2879): 3296,  # Antidote
    ("Equipment", 2880): 3297,  # Antiplague
    ("Equipment", 2884): 3302,  # Cheetah's Elixir
    ("Equipment", 2885): 3305,  # Darkvision Elixir
    ("Equipment", 2887): 3308,  # Elixir of Life
    ("Equipment", 2888): 3310,  # Mistform Elixir
    ("Equipment", 2891): 3322,  # Arsenic
    ("Equipment", 2892): 3324,  # Black Adder Venom
    ("Equipment", 2894): 3326,  # Blightburn Resin
    ("Equipment", 2898): 3334,  # Giant Centipede Venom
    ("Equipment", 2899): 3335,  # Giant Scorpion Venom
    ("Equipment", 2902): 3340,  # Lethargy Poison
    ("Equipment", 2906): 3346,  # Spider Venom
    ("Equipment", 2909): 3350,  # Wyvern Poison
    ("Equipment", 2911): 3356,  # Matchstick
    ("Equipment", 2913): 3360,  # Smoke Ball
    ("Feats", 480): 4850,  # Master of Many Styles
    ("Feats", 1272): 8068,  # Kobold Breath
    ("Feats", 1280): 8073,  # Dracomancer
    ("Spells", 553): 705,  # Object Reading; superseded by 2012
    ("Spells", 841): 1107,  # Sage's Curse
    ("Spells", 843): 1258,  # Fearful Feast; superseded by 2376
    ("Spells", 1052): 1309,  # Combustion
    ("Spells", 1053): 1306,  # Crushing Ground
    ("Spells", 1054): 1305,  # Powerful Inhalation
    ("Spells", 1055): 1311,  # Pulverizing Cascade
    ("Spells", 1056): 1310,  # Rising Surf
    ("Spells", 1057): 1307,  # Stone Lance
    ("Spells", 1058): 1304,  # Updraft
    ("Spells", 1059): 1308,  # Wildfire
    ("Weapons", 88): 256,  # Aldori Dueling Sword; superseded by 535
    ("Weapons", 91): 273,  # Bladed Scarf
    ("Weapons", 92): 433,  # Bola
    ("Weapons", 93): 284,  # Fighting Fan
    ("Weapons", 94): 476,  # Khopesh
    ("Weapons", 95): 294,  # Machete; superseded by 516
    ("Weapons", 96): 477,  # Mambele
    ("Weapons", 97): 296,  # Meteor Hammer
    ("Weapons", 98): 297,  # Naginata
    ("Weapons", 101): 304,  # Tekko-kagi
    ("Weapons", 102): 306,  # Urumi
    ("Weapons", 103): 525,  # War Razor
    ("Weapons", 119): 446,  # Shears
    ("Weapons", 120): 158,  # Rhoka Sword; superseded by 543
    ("Weapons", 121): 169,  # Gaff; superseded by 530
    ("Weapons", 123): 433,  # Bola
    ("Weapons", 160): 539,  # Repeating Hand Crossbow
    ("Weapons", 162): 275,  # Butterfly Sword
    ("Weapons", 163): 287,  # Hook Sword
    ("Weapons", 167): 283,  # Feng Huo Lun
    ("Weapons", 173): 447,  # Backpack Ballista
    ("Weapons", 178): 450,  # Repeating Heavy Crossbow
    ("Weapons", 193): 523,  # Hand Cannon
    ("Weapons", 265): 299,  # Panabas
    ("Weapons", 274): 468,  # Breaching Pike
    ("Weapons", 286): 517,  # Frying Pan
    ("Weapons", 290): 476,  # Khopesh
    ("Weapons", 295): 477,  # Mambele
    ("Weapons", 307): 525,  # War Razor
    ("Weapons", 331): 433,  # Bola
    ("Weapons", 444): 493,  # Tetsubo
    ("Weapons", 449): 539,  # Repeating Hand Crossbow
}

# Link targets with no record of their own. The link keeps its target, and link_edition_pass
# returns it with its class; any other target missing from the store stops the parse.
ACTIVATION = "item activation page"  # PFSRD2-Parser-h563: most are wrong links on AoN
NO_PAGE = "no page"
MISSING_TARGETS = {
    ("Actions", 138): ACTIVATION,  # Climbs
    ("Actions", 501): ACTIVATION,  # Interacts
    ("Actions", 639): ACTIVATION,  # manipulate
    ("Actions", 683): ACTIVATION,  # Concentrate/concentrate
    ("Actions", 686): ACTIVATION,  # concentrate
    ("Actions", 705): ACTIVATION,  # Interacts
    ("Actions", 1140): ACTIVATION,  # clumsy 2/drained 1
    ("Actions", 1362): ACTIVATION,  # deadly d8
    ("Actions", 2175): ACTIVATION,  # hidden
    ("Actions", 2229): ACTIVATION,  # manipulate
    ("Actions", 2336): ACTIVATION,  # difficult terrain
    ("Actions", 2441): ACTIVATION,  # travel Speed
    ("Actions", 2667): ACTIVATION,  # Interact
    ("Actions", 2683): ACTIVATION,  # envision
    ("Actions", 2718): ACTIVATION,  # Cast a Spell
    ("Actions", 2724): ACTIVATION,  # Command
    ("Actions", 2765): ACTIVATION,  # Sneaking/basic
    ("Actions", 2863): ACTIVATION,  # Cast/Cast this Spell/casting any spell
    ("Actions", 2864): ACTIVATION,  # Athletic
    ("Actions", 2885): ACTIVATION,  # Interacting
    ("Actions", 3259): ACTIVATION,  # Interact/Interacts
    ("Actions", 3271): ACTIVATION,  # Cast a Spell
    ("Actions", 3284): ACTIVATION,  # Drain Life
    ("Actions", 3471): ACTIVATION,  # Cast a Spell/Casts a Spell
    ("Actions", 2986): NO_PAGE,  # Manifest your Realm
    ("Actions", 2988): NO_PAGE,  # Enter Seat of Power
    ("Actions", 2993): NO_PAGE,  # Ultimatum of Liberation
    ("Equipment", 3611): NO_PAGE,  # Cythbikian staff
    ("Equipment", 3706): NO_PAGE,  # greater stalk goggles
}


def check_targets(keys):
    """Stop a load whose records, by (game-obj, aonid), include a pinned or superseded aonid, or
    lack the one a superseded aonid goes to (checked for the types in this load)."""
    loaded = {obj for obj, _ in keys}
    for obj, aonid in (*MISSING_TARGETS, *SUPERSEDED):
        assert (obj, aonid) not in keys, f"{obj} {aonid} is loaded: remove it from edition_pairs.py"
    for (obj, old), aonid in SUPERSEDED.items():
        assert obj not in loaded or (obj, aonid) in keys, f"{obj} {aonid} (for {old}): no record"
