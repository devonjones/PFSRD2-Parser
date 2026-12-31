"""Checked-in pairings and pins for link_edition_pass (PFSRD2-Parser-9glj).

Every entry is a decision on PFSRD2-Parser-9glj or its children 9glj.1 and 9glj.2 (Devon's of
2026-12-29 or the PM's of 2026-12-31), except the pinned Spells 1052 to 1059, which the PM decided
on PFSRD2-Parser-2dxo (2026-12-31). A rename carries its printed source, a pin class its ticket
where one exists. Remove a pin with its ticket's fix.
pf2_edition_entry_load checks the renamed names and the aonids of NOT_PAIRED, BY_LINK_NAME,
GENERAL_TWINS and TWIN_OWNERS against the records, and that no pinned target has a record;
pf2_spell_load does the last for pinned spells.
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

# Link targets with no record of their own. The link keeps its target, and link_edition_pass
# returns it with its class; any other target missing from the store stops the parse.
ACTIVATION = "item activation page"  # PFSRD2-Parser-h563: most are wrong links on AoN
SUPERSEDED = "superseded by a reprint"  # PFSRD2-Parser-h1mm
GRADE = "grade without its own record"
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
    ("Equipment", 408): GRADE,  # greater alchemist goggles
    ("Equipment", 500): GRADE,  # final blades
    ("Equipment", 557): GRADE,  # nightmare salt poison
    ("Equipment", 2876): GRADE,  # greater alchemist's fire
    ("Equipment", 2884): GRADE,  # greater cheetah's elixir
    ("Equipment", 2888): GRADE,  # greater mistform elixir
    ("Weapons", 167): GRADE,  # wind and fire wheels
    ("Weapons", 331): GRADE,  # bolas
    ("Weapons", 449): GRADE,  # repeating hand crossbows
    ("Actions", 2986): NO_PAGE,  # Manifest your Realm
    ("Actions", 2988): NO_PAGE,  # Enter Seat of Power
    ("Actions", 2993): NO_PAGE,  # Ultimatum of Liberation
    ("Equipment", 3611): NO_PAGE,  # Cythbikian staff
    ("Equipment", 3706): NO_PAGE,  # greater stalk goggles
    ("Equipment", 133): SUPERSEDED,  # philosopher's stone/philosopher’s stone
    ("Equipment", 483): SUPERSEDED,  # hunter's arrowhead
    ("Equipment", 651): SUPERSEDED,  # violet venom
    ("Equipment", 773): SUPERSEDED,  # vaccines
    ("Equipment", 846): SUPERSEDED,  # astrolabe/standard astrolabe
    ("Equipment", 939): SUPERSEDED,  # stupor poison
    ("Equipment", 1527): SUPERSEDED,  # sure-step crampons
    ("Equipment", 1541): SUPERSEDED,  # peachwood
    ("Equipment", 1543): SUPERSEDED,  # peachwood weapon
    ("Equipment", 2875): SUPERSEDED,  # acid flask/greater acid flask
    ("Equipment", 2878): SUPERSEDED,  # glue bomb
    ("Equipment", 2879): SUPERSEDED,  # Antidote/lesser antidote
    ("Equipment", 2880): SUPERSEDED,  # antiplague/lesser antiplague
    ("Equipment", 2885): SUPERSEDED,  # darkvision elixir
    ("Equipment", 2887): SUPERSEDED,  # elixir of life
    ("Equipment", 2891): SUPERSEDED,  # Arsenic
    ("Equipment", 2892): SUPERSEDED,  # black adder venom
    ("Equipment", 2894): SUPERSEDED,  # blightburn resin
    ("Equipment", 2898): SUPERSEDED,  # giant centipede venom
    ("Equipment", 2899): SUPERSEDED,  # giant scorpion venom
    ("Equipment", 2902): SUPERSEDED,  # lethargy poison
    ("Equipment", 2906): SUPERSEDED,  # spider venom
    ("Equipment", 2909): SUPERSEDED,  # wyvern poison
    ("Equipment", 2911): SUPERSEDED,  # matchstick
    ("Equipment", 2913): SUPERSEDED,  # smoke ball
    ("Feats", 480): SUPERSEDED,  # Master of Many Styles
    ("Feats", 1272): SUPERSEDED,  # Kobold Breath
    ("Feats", 1280): SUPERSEDED,  # Dracomancer
    ("Spells", 553): SUPERSEDED,  # object reading
    ("Spells", 841): SUPERSEDED,  # savant's curse
    ("Spells", 843): SUPERSEDED,  # Fearful Feast
    ("Spells", 1052): SUPERSEDED,  # combustion
    ("Spells", 1053): SUPERSEDED,  # crushing ground
    ("Spells", 1054): SUPERSEDED,  # powerful inhalation
    ("Spells", 1055): SUPERSEDED,  # pulverizing cascade
    ("Spells", 1056): SUPERSEDED,  # rising surf
    ("Spells", 1057): SUPERSEDED,  # stone lance
    ("Spells", 1058): SUPERSEDED,  # updraft
    ("Spells", 1059): SUPERSEDED,  # wildfire
    ("Weapons", 88): SUPERSEDED,  # Aldori dueling sword
    ("Weapons", 91): SUPERSEDED,  # bladed scarf
    ("Weapons", 92): SUPERSEDED,  # bola
    ("Weapons", 93): SUPERSEDED,  # Fighting Fan/fighting fan
    ("Weapons", 94): SUPERSEDED,  # khopesh
    ("Weapons", 95): SUPERSEDED,  # machete
    ("Weapons", 96): SUPERSEDED,  # mambele
    ("Weapons", 97): SUPERSEDED,  # Meteor Hammer/meteor hammer
    ("Weapons", 98): SUPERSEDED,  # naginata
    ("Weapons", 101): SUPERSEDED,  # Tekko-kagi/tekko-kagi
    ("Weapons", 102): SUPERSEDED,  # urumi
    ("Weapons", 103): SUPERSEDED,  # war razor
    ("Weapons", 119): SUPERSEDED,  # shears
    ("Weapons", 120): SUPERSEDED,  # Rhoka Sword/rhoka sword
    ("Weapons", 121): SUPERSEDED,  # gaff/gaffs
    ("Weapons", 123): SUPERSEDED,  # Bola/bola/bolas
    ("Weapons", 160): SUPERSEDED,  # repeating hand crossbow
    ("Weapons", 162): SUPERSEDED,  # butterfly sword/butterfly swords
    ("Weapons", 163): SUPERSEDED,  # hook sword/hook swords
    ("Weapons", 173): SUPERSEDED,  # backpack ballista
    ("Weapons", 178): SUPERSEDED,  # repeating heavy crossbow
    ("Weapons", 193): SUPERSEDED,  # Hand Cannon/clan pistol/hand cannon
    ("Weapons", 265): SUPERSEDED,  # panabas
    ("Weapons", 274): SUPERSEDED,  # breaching pike
    ("Weapons", 286): SUPERSEDED,  # frying pan
    ("Weapons", 290): SUPERSEDED,  # khopesh
    ("Weapons", 295): SUPERSEDED,  # mambele
    ("Weapons", 307): SUPERSEDED,  # war razor
    ("Weapons", 444): SUPERSEDED,  # tetsubo
}
