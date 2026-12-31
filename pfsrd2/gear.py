"""Resolve a creature's gear entries to the items they name (PFSRD2-Parser-ow0r).

A pass over a finished pfsrd2-data tree, like pf2_entry_ids --stamp. It leaves an
entry's printed name, links and modifiers exactly as they are, and sets beside them:

  game_id     the base item's game-id, in the creature's edition (below)
  entry_type  the type of that record, beside every game_id (runes, ammunition and
              attached pieces too)
  qty         an integer, 1 unless a count is printed
  variant     the exact name in the item's stat_block.variants
  runes       [{game_id, grade?}], grade the LEVEL of the rune's variant (+1 weapon potency = 2)
  spell       {game_id, entry_type, rank}: the spell on a scroll or wand, game_id the
              spell's; the entry's own game_id is the scroll or wand (Scroll, Magic Scroll,
              Magic Wand) and its variant that rank's; the rank is printed or the spell's
              lowest (PM, ow0r 2026-12-30)
  material    {game_id, grade?}: the precious material, as its record for that kind of item
              (Cold Iron Weapon), grade "low", "standard" or "high" only where printed; never
              on a shield: a precious-material shield is a record of its own, its form and
              grade a variant (521-Architect 2026-12-30)
  choices     {key: word}: a choice the item's rules leave open, as print makes it ("ring of
              fire resistance": {damage_type: "fire"}); also on runes and attached pieces (xr15)
  ammunition  [{name, qty, game_id? | pending?}], one per kind, from a modifier like "20 arrows";
              pending "ammunition" when it names ammunition we have no record for yet
  pending     "material" or "link": pfsrd2 expects to describe the whole entry
              later ("material": no record for that material on that kind of item, or a stand-in
              whose X does not print its material or grade; "link": a corpus
              entry, or an AoN entry with an item link, that is not read, with the reason
              in the report, such as a link to an old AoN id with no exact match or a
              material link that names another material; PFSRD2-Parser-jnvc reviews
              them). The schema also allows "rune" and "spell", which are never written:
              every rune and spell is read or the entry is unresolved.
  differs     ["stand_in" | "broken" | "shoddy" | "large" | "temporary"]: how the printed
              item differs from its record ("stand_in": printed as working "as" it)
  attached    [{name, game_id? | pending?, ...}]: a piece fixed to the item ("shield with
              shield spikes"), with its own runes; neither when it is never an item

Every game_id (the item, runes, material, ammunition, attached pieces) names the record in
the creature's own edition: the linked record's one counterpart by alternate_link, renamed
ones too, which must link back and be of the same type; with none, the linked record stays.
A variant is read on the counterpart, never copied: the one at the linked variant's level,
and where several share it, the one whose name adds the same words (form, grade) to its
record's name. Not exactly one: the entry keeps the linked record with its own variant. A
rune's grade must be a level the counterpart has, and a material's grade a variant of it. A
counterpart with variants where the linked record had none gets no variant (521-Architect
and PM, ow0r 2026-12-31).

An entry is in one of three states: game_id (fully described), pending (consumers wait),
or neither (never an item; shown as printed). Never both. Nothing is guessed: anything a
rule here does not account for leaves the entry unresolved, with a reason for the report.
Contract: the 2026-12-25 comments on PFSRD2-Parser-ow0r.
"""

import collections
import html
import os
import re

from bs4 import BeautifulSoup

from pfsrd2.entry_ids import read_records
from pfsrd2.sql.spells import alternate_keys, counterparts
from universal.files import char_replace

FIELDS = (
    "game_id",
    "entry_type",
    "qty",
    "variant",
    "choices",
    "runes",
    "material",
    "spell",
    "ammunition",
    "differs",
    "attached",
    "pending",
)
ITEM_DIRS = {"Equipment": "equipment", "Weapons": "weapons", "Armor": "armor", "Shields": "shields"}
# The modifier word for ammunition the weapon's own record names (weapon_modes[].ammunition).
GENERIC_AMMO = {
    "arrow",
    "arrows",
    "bolt",
    "bolts",
    "bullet",
    "bullets",
    "round",
    "rounds",
    "dart",
    "darts",
}
AMMO_WORDS = {  # anything else, by checked-in name: word -> ammunition record name
    "sling bullets": "Sling Bullets",
    "blowgun darts": "Blowgun Darts",
    "explosive ammunition": "Explosive Ammunition",
    "freezing ammunition": "Freezing Ammunition",
}
POTENCY = {"weapon": "Weapon Potency", "armor": "Armor Potency"}
BUNDLES = {"Magic Weapon": "weapon", "Magic Armor": "armor"}
# A precious material's grade, printed just before it: material.grade (521-Architect, ow0r).
MATERIAL_GRADES = {"low-grade": "low", "standard-grade": "standard", "high-grade": "high"}
# The host records a material is read against: "Cold Iron Weapon", "Silver Armor". A shield
# is never given a material: each precious-material shield is a record of its own.
MATERIAL_HOSTS = {"weapon": "Weapon", "armor": "Armor"}
# A dragon's colour printed before "dragonhide" only describes it ("white dragonhide
# breastplate"); the immunity it gives is in print (PM, ow0r 2026-12-30).
DRAGON_COLOURS = {"black", "blue", "green", "red", "white"}
DRAGON_COLOURS |= {"brass", "bronze", "copper", "gold", "silver"}
# Printed text -> record name, where print and the record name differ. A checked-in
# list read by the PM; anything not here, and not some record's exact name, is not
# guessed (PFSRD2-Parser-ow0r, 2026-12-28).
ALIASES = {
    "orc neck-splitter": "Orc Necksplitter",  # Wrent Dicaspiron's cleaver, as-X list
    "harp": "Musical Instrument",
    "lute": "Musical Instrument",
    "flute": "Musical Instrument",
    "tambourine": "Musical Instrument",
    "panpipes": "Musical Instrument",
    "wineskin": "Waterskin",
    "robes": "Clothing",
    "studded leather": "Studded Leather Armor",
    "potion of healing": "Healing Potion",
    "spellbook": "Spellbook (Blank)",
    "spell book": "Spellbook (Blank)",
    "formula book": "Formula Book (Blank)",
    "chainmail": "Chain Mail",
    "half-plate": "Half Plate",
    "short sword": "Shortsword",
    "battleaxe": "Battle Axe",
    "full plate armor": "Full Plate",
    "clothes": "Clothing",
    "writing kit": "Writing Set",
    "fishing rod": "Fishing Tackle",
    "throwing knives": "Throwing Knife",
    "crossbow bolt": "Bolts",
    "artisan tools": ("Artisan's Tools", "Artisan's Toolkit"),
    "instrument": "Musical Instrument",  # "handheld instrument": the grade is Handheld
    "small harp": "Musical Instrument",
    "morin khurr": "Musical Instrument",
    "aulos": "Musical Instrument",
    "chainmail armor": "Chain Mail",
    "glove of storing": "Gloves of Storing",
    "dragon-mouth pistol": "Dragon Mouth Pistol",
    # Renamed in the remaster: the record of the creature's edition (PM, jnvc G4/group 4).
    "alchemist's tools": ("Alchemist's Tools", "Alchemist's Toolkit"),
    "artisan's tools": ("Artisan's Tools", "Artisan's Toolkit"),
    "thieves' tools": ("Thieves' Tools", "Thieves' Toolkit"),
    "healer's tools": ("Healer's Tools", "Healer's Toolkit"),
    "alchemist's toolkit": ("Alchemist's Tools", "Alchemist's Toolkit"),
    "artisan's toolkit": ("Artisan's Tools", "Artisan's Toolkit"),
    "thieves' toolkit": ("Thieves' Tools", "Thieves' Toolkit"),
    "healer's toolkit": ("Healer's Tools", "Healer's Toolkit"),
}
# Exact printed names (after a count) -> the text the rules read instead. Each one is a PM
# reading of that print (PFSRD2-Parser-jnvc, 2026-12-29), checked against the book where
# we have it: words that only describe it, a legacy wording, or a grade printed loosely.
REWRITES = {
    "cytillesh oil pc2": "cytillesh oil",  # a source cite left in the corpus name
    "lethargy poison pc2": "lethargy poison",
    "greater demon mask in the form of a dinosaur-skull helm": "greater demon mask",
    "wooden religious symbol of gozreh defaced with demonic runes": "wooden religious symbol of gozreh",
    "wooden symbol of gozreh": "wooden religious symbol of gozreh",
    "bone symbol of lamashtu": "religious symbol of lamashtu",  # no such grade (G1)
    # bone is description on a symbol, not a material (G1; PM, ow0r 2026-12-30)
    "bone religious symbol": "religious symbol",
    "bone religious symbol of zevgavizeb": "religious symbol of zevgavizeb",
    "gold religious symbol of lamashtu": "religious symbol of lamashtu",
    "rusted iron holy symbol of erastil": "religious symbol of erastil",
    "wind and fire wheels": "feng huo lun",
    # Mantis Keeper (PZO14002): "a special verdant weapon" grown from a seed; the scythe is
    # the item, "verdant" its description (PM, jnvc 2026-12-29)
    "+2 greater striking greater corrosive greater thundering verdant scythe": (
        "+2 greater striking greater corrosive greater thundering scythe"
    ),
    "hoe": "long tool",
    "shovel": "long tool",
    "sack with 5 rocks": "sack",  # its contents are not items
    "sack with 10 firebombs": "sack",
    "chain mail with palace insignia": "chain mail",
    "full plate with livery": "full plate",
    "+1 leather armor with mivanian insignia": "+1 leather armor",
    "leather armor bearing mivanian insignia": "leather armor",
    "clothing and crown made of thorny vines and weeds": "clothing",
    "servant's uniform": "clothing",
    "judge's robes": "clothing",
    "gray robes": "clothing",
    "hide clothing": "clothing",
    "fashionable fine clothes": "fine clothes",
    "ritual notes and journals held within a glove of storing": "glove of storing",
    "potion of minor healing": "minor healing potion",
    "potion of true seeing": "truesight potion",
    "map of skywatch": "map",
    "assorted maps": "map",
    "spellbook containing their prepared spells": "spellbook",
    "trident with 50 feet of line": "trident",
    "writing set with extra ink and paper": "extra ink and paper writing set",
    "animal treats": "treats",
    "ceremonial skull mask": "mask",
    "leaf mask": "mask",
    "crab cage": "cage",
    "intake skeleton key": "skeleton key",
    "standard potion of flying": "potion of flying",
    "standard skeleton key": "skeleton key",
    "standby average manacles": "average manacles",
    "steel-colored bird feather token": "bird feather token",
    "pint of oil": "oil",
    "pack of playing cards": "playing cards",
    "sealbone dagger": "dagger",
    "trail rations": "rations",  # "(2 days)" is no count: qty 1 (G3)
    "heavy wooden shield": "wooden shield",
    "modified spiked chains": "spiked chains",
    "+3 major striking fell tengu gale blades": "+3 major striking tengu gale blades",
    "+2 greater striking spiked greatclub": "+2 greater striking greatclub",
    "light barding": "light; small or medium barding",  # on a trained bat
    "stony hag eye": "stoney hag eye",
    "lesser maestro instrument": "lesser maestro's instrument",
    "lesser maestro's lute": "lesser maestro's instrument",
    "virtuoso trumpet": "virtuoso handheld musical instrument",
    "silver virtuoso flute": "virtuoso handheld musical instrument",
    "virtuoso musical instrument": "virtuoso handheld musical instrument",  # (lyre)
    "virtuoso harp": "musical instrument",  # print calls only small harps handheld
    "engineer's toolkit": "repair toolkit",
    # group 4: the tools that exist, by edition
    "expert alchemist's tools": "alchemist's tools",
    "alchemical tools": "alchemist's tools",
    # group 7: trade tools are artisan's tools, sterling where printed
    "carpenter's tools": "artisan's tools",
    "sculptor's tools": "artisan's tools",
    "woodworker's artisan tools": "artisan's tools",
    "sterling carpenter's artisan tools": "sterling artisan's tools",
    "sterling blacksmith tools": "sterling artisan's tools",
    "gardening tools": "tool",
    "infiltrator's thieves tools": "infiltrator thieves' tools",
    # group 9: integrated weapons are the weapon
    "integrated dragon-mouth pistol": "dragon-mouth pistol",
    "integrated +1 striking mace multipistol": "+1 striking mace multipistol",
    # group 10: the poison can be removed; the item is the cocktail or fizz
    "moderate fury cocktail laced with azarpal poison": "moderate fury cocktail",  # "skeptical": choices
    "moderate poison fizz laced with azarpal poison": "moderate poison fizz",
    # group 11
    "100 feet of erinys-hair rope": "2 rope",  # Rope is 50 feet
    "+2 greater resilient aristocrat's clothing": "+2 greater resilient clothing",
}
# A modifier saying what the item works as: "functions as a pick". Print names the stand-in,
# so no rewrite of the item's own name applies, and no alias of it answers ahead of X; one
# answers only when X does not read (PM, jnvc 2026-12-29).
AS_X = re.compile(r"^(?:(?:functions?|counts?|treat(?:ed)?) as|same stats as|as)\b", re.I)
# An entry printed as working "as" another item. Its own record comes first, by its exact
# printed name or OWN_RECORDS; otherwise it is X with differs [stand_in] (PM, jnvc 2026-12-29).
OWN_RECORDS = {  # (printed name, creature edition or None) -> (game-obj, aonid, qty or None)
    ("griffon cane", None): ("Weapons", 228, None),
    ("cane", "legacy"): ("Equipment", 1343, None),  # Teacher: Basic Cane
    ("harrow cards", None): ("Equipment", 824, 1),  # Harrow Deck; "53" is the card count
    ("juggling club", None): ("Weapons", 111, None),
}
STAND_INS = {  # printed name -> X, where print names X elsewhere (PM, jnvc 2026-12-29)
    "monarch's glaive": "glaive",  # the runes are the monarch's only
    "+1 wooden stake pick": "+1 light pick",  # PZO15214: "functions as a light pick"
    # or where a printed word is description, not material: Raptor Guard (PZO90155) "+1
    # resilient bone armor (as hide armor)"; the Bone record is Treasure Vault's (PM, jnvc
    # 2026-12-30)
    "+1 resilient bone armor": "+1 resilient hide armor",
}
# Words print adds to X that the record does not carry: the caveat stays in the printed name.
CAVEATS = re.compile(r" (?:with reach|without the orc trait)$")
# A printed value: "worth 10 gp", "worth a total of 50 gp", "worth 3 gp each"; "worth 12"
# is a value split at a comma, with no coin (G1, PM jnvc 2026-12-30).
WORTH = re.compile(r"worth (?:a total of )?(\d[\d,]*)(?: ([cgsp]p)\b)?(?: each)?")
# A leading word that says how the item printed differs from its record.
DIFFERS_WORDS = {"broken": "broken", "shoddy": "shoddy", "large": "large", "infused": "temporary"}
# "A with B": B is a piece fixed to A only when it is one of these (PM, jnvc 2026-12-29);
# poison only on ammunition.
ATTACHABLE = re.compile(r"(?:shield boss|shield spikes|bayonet|aeon stone|talisman|poison)$")
ATTACHED = re.compile(r"(.+?) with (?:an? )?(.+?)(?: affixed)?")
# A printed grade word a record may not have: dropped, and then the item has no variant
# rather than its base one (G2: "sterling thieves' toolkit").
LOOSE_GRADES = {"sterling", "standard"}  # "standard astrolabe" on the remastered record
# Names looked up in the other edition when the creature's edition has no record (G5: a
# legacy creature with an item only the remaster has a record for).
OTHER_EDITION = {
    "war razor",
    "skinsaw mask",
    "khakkhara",
    "stone body mutagen",
    "energy mutagen",
}
# Rune hosts for one printed entry only, not for the record (PM, jnvc group 11).
ENTRY_HOSTS = {
    "+1 striking rod of wonder": "weapon",  # print: it can take fundamental runes
    "+2 greater resilient clothing": "armor",  # Nai Yan Fei's aristocrat's clothing
    "+1 explorer's clothes": "armor",  # Danva's mayor's uniform, treated as them (as-X list)
}
# Aliases only after runes: "+1 hide" is Hide Armor, a bare "hide" may not be.
ALIASES_AFTER_RUNES = {"hide": "Hide Armor"}
# Words after a record's exact name that only say what it is ("jade cat talisman",
# "nightmare salt poison"), allowed when nothing is printed before the name.
KIND_SUFFIXES = {"talisman", "poison"}
# Printed words that only describe an item's look and change nothing it is: dropped.
# Not rules terms (broken, shoddy), sizes, or materials with a record of their own.
DESCRIPTION_WORDS = ("somewhat disheveled", "battered", "crude", "defiled", "tarnished")
DESCRIPTION_WORDS += (
    "wooden",
    "pewter",
    "obsidian",
    "rusted",
    "rusty",
)  # no Materials record of that name
# What a set of manacles is printed with.
WITH_KEYS = {"Manacles": {"with keys", "with key", "and keys", "and key"}}
# Printed text that names something carried that is not the item its link points at
# ("keys to manacles"): never an item, so left unmarked instead of pending "link".
NOT_ITEMS = {
    # AoN links "Net" in "Nethys" (Equipment 2738); print: a bonded item, no record (PM, jnvc
    # 2026-12-30)
    "ring with nethys mask sigil",
    "keys to manacles",
    "key to chest",
    "keys to prisoner cages",
    "keys to each dormitory door and slave manacles",
    "secure storage key",
    # never an item (PM, PFSRD2-Parser-jnvc 2026-12-29): no record, a plot key, coins,
    # a heading, items shared out between creatures, or a choice
    "+1 striking mancatcher",
    "+3 greater striking erhu bow",
    "4 regional meals laced with azarpal poison",
    "88 gp",
    "additional items",
    "apartment key",
    "assorted rags and textiles",
    "bagman's sack",
    "batons doused in flammable oil",
    "belt pouch",
    "bonesaw",
    "bronze aspis consortium badge",
    "bronze key",
    "coin purse containing 1 sp",
    "cornucopia",
    "countless religious symbol",
    "countless religious symbols",
    "cytillesh toolkit",
    "eagle garrison badge",
    "elixir of restored youth",
    "fine leather boots",
    "fishing knife",
    "flask",
    "hookah",
    "horse skull helmet",
    "infernal contract",
    "journal",
    "key",
    "key ring",
    "key ring containing keys to all locks in lionlodge",
    "key to cursebreaker's lock",
    "key to the temple of all gods",
    "magic sack",
    "metal wire",
    "one delinquent carries a crowbar and another carries a brush and pot of red paint",
    "one spy carries a greater cognitive mutagen and the other carries a vial of slumber wine",
    "piggy clod",
    "scroll case",
    "silver flask",
    "small pouch of fine sand",
    "small pouch of sand",
    "soapbox",
    "strongbox key",
    "syringe filled with unstable mutagen",
    "taljjae's masks",
    "vault key",
    "+1 clan pistol or +1 jezail",
    "3 common runes of 5th level or lower etched upon their scales",
    "3 common runes of 9th level or lower etched upon their scales",
    "expanded alchemist's tools",
    "infused reagents",  # no such item; the lab and the tools differ (group 4)
    "silver scissors",
    "backpack with components for a striking snare",
    "clockwork wand",
}
# Materials printed before an item with no price in our PF2 sources: the entry stays
# pending "link" as "unpriced material", not "remainder" (PM ruling, PFSRD2-Parser-ow0r).
UNPRICED_MATERIALS = {"voidglass"}
# Records printed with "of <deity>" after them, with or without a deity link.
DEITY_CHOICE = {"Religious Symbol", "Religious Text"}
HOSTS = {"Handwraps of Mighty Blows": "weapon"}  # an Equipment record that takes weapon runes
# Energy-Resistant is printed with the energy chosen: "greater fire resistant".
ENERGY_RESISTANT = re.compile(r"\b(acid|cold|electricity|lightning|fire|sonic)[- ]resistant\b")
# A choice the item's rules leave open, printed in its name (PFSRD2-Parser-xr15): the
# name is read without it, and the word is the entry's choices under its record's key.
ITEM_CHOICES = [
    re.compile(r"(.*\b(?:ring|charm|potion)s? of) (acid|cold|electricity|fire|sonic) (resistance)"),
    re.compile(r"(.*?) ?\b(acid|cold|electricity|fire) (energy mutagen)"),
    re.compile(r"(.*?) ?\b(?!(?:lesser|moderate|greater|infused)\b)([a-z]+) (fury cocktail.*)"),
]
# "moderate potion of resistance" with a modifier "fire": the energy is its choice
CHOICE_MODIFIER = re.compile(r".*\b(?:rings? of energy|charms? of|potions? of) resistance")
CHOICE_MODIFIER_WORDS = {"acid", "cold", "electricity", "fire", "sonic"}
# The word the item's own rules use for a printed one ("lightning-resistant")
CHOICE_WORDS = {"lightning": "electricity"}
# How a record's text offers each option: an additive is one of its labelled list items
# ("* **Skeptical** A splash of bitters"); an energy is named in its rules.
CHOICE_OPTIONS = {"additive": r"^\* \*\*{}\*\*", "damage_type": r"\b{}\b"}
# "cold iron" is a material, not the energy
ENERGY_WORD = re.compile(r"\b(?:acid|cold(?! iron\b)|electricity|lightning|fire|sonic)\b")
# The one choices key each record takes (521-Architect via PM, xr15). The schema's
# list is closed: a key not there fails validation; one an item needs is 521-Architect's.
CHOICE_KEYS = {
    "Energy-Resistant": "damage_type",
    "Ring of Energy Resistance": "damage_type",
    "Charm of Resistance": "damage_type",
    "Potion of Resistance": "damage_type",
    "Energy Mutagen": "damage_type",
    "Fury Cocktail": "additive",
}
# "scroll of fly", "scrolls of heal" (a count is read off first), "wand of 2nd-level magic missile"
SPELL_ITEM = re.compile(r"(scroll|wand)s? of (?:(\d+)(?:st|nd|rd|th)[- ](?:level|rank) )?(.+)")
# a rank in a modifier: "2nd", "7th level", "5th-rank", "5th-level spell", "heightened to 4th level"
SPELL_RANK = re.compile(
    r"(?:heightened to )?(\d+)(?:st|nd|rd|th)(?:[- ](?:level|rank)(?: spell)?)?"
)
# a modifier that looks like a rank in a form SPELL_RANK doesn't read: never the lowest rank
RANK_WORDS = re.compile(r"\b\d+(?:st|nd|rd|th)\b|\b(?:level|rank|heightened)\b")
# The record that holds a spell, by the creature's edition, when the entry links none.
HOLDERS = {
    ("scroll", "legacy"): "Scroll",
    ("scroll", "remastered"): "Magic Scroll",
    ("wand", "legacy"): "Magic Wand",
    ("wand", "remastered"): "Magic Wand",
}
SPELL_DIRS = {"Spells": "spells", "Rituals": "rituals"}
Spell = collections.namedtuple("Spell", "game_obj aonid game_id name edition rank kind")


class Item:
    def __init__(self, path, record):
        sb = record["stat_block"]
        self.path = path
        self.game_obj = record["game-obj"]
        self.entry_type = ITEM_DIRS[self.game_obj]
        self.aonid = record["aonid"]
        self.game_id = record["game-id"]
        self.name = record["name"]
        self.edition = record["edition"]
        self.category = sb.get("item_category")
        self.material = self.category == "Materials" or str(sb.get("item_subcategory")).startswith(
            "Precious Material"
        )  # "Cold Iron Weapon (Low-Grade)" is the material too
        self.level = sb.get("level")
        self.text = sb.get("text") or ""  # a printed choice must be one of its words (xr15)
        self.price = (sb.get("price") or {}).get("text")
        self.variants = [(v["name"], v.get("level")) for v in sb.get("variants") or []]
        self.spell_ranks = {v["name"]: v.get("spell_rank") for v in sb.get("variants") or []}
        # a shield grade's Hardness, HP and BT, which print gives in the modifiers (G4)
        self.durability = {
            v["name"]: tuple(
                v["material_use"].get(k) for k in ("hardness", "hit_points", "break_threshold")
            )
            for v in sb.get("variants") or []
            if v.get("material_use")
        }
        rune = sb.get("rune")
        self.rune_host = rune.get("host") if rune else None
        modes = (sb.get("offense") or {}).get("weapon_modes") or []
        self.ammo = sorted(
            {
                (link["game-obj"], link["aonid"])
                for mode in modes
                for link in (mode.get("ammunition") or {}).get("links") or []
            }
        )
        # Legacy records often print no ammunition, but a ranged weapon still takes it.
        self.ranged = any(mode.get("subtype") == "ranged" for mode in modes)
        # A specific magic weapon prints only its base weapon (Oathbow: composite longbow),
        # whose modes it takes. One with several (twining staff) takes none, so a count
        # printed on it is noted in the report, not read as ammunition.
        base = ((sb.get("offense") or {}).get("base_weapon") or {}).get("links") or []
        self.base_weapon = (base[0]["game-obj"], base[0]["aonid"]) if len(base) == 1 else None

    @property
    def host(self):
        """Which fundamental runes the item takes: weapon, armor, shield (no potency rune)
        or None."""
        if self.game_obj == "Weapons":
            return "weapon"
        if self.game_obj == "Armor":
            return "armor"
        if self.game_obj == "Shields" or self.category == "Shields":
            return "shield"
        if self.category in ("Weapons", "Staves"):  # specific magic weapons, staves
            return "weapon"
        if self.category == "Armor":
            return "armor"
        return HOSTS.get(self.name)

    def grades(self):
        """{printed grade phrase: variant name}: "Striking (Greater)" -> "greater"."""
        out = {}
        base = self.name.lower()
        for name, _ in self.variants:
            low = name.lower()
            m = re.fullmatch(re.escape(base) + r" \((.+)\)", low)
            if m:
                out[m.group(1)] = name
            elif low.endswith(" " + base):
                out[low[: -len(base) - 1]] = name
            elif low.startswith(base + " "):
                out[low[len(base) + 1 :]] = name  # "Bracers of Armor II"
        for phrase, name in list(out.items()):
            if phrase.startswith("type "):  # "bag of holding iv"
                out.setdefault(phrase[5:], name)
            m = re.fullmatch(r"(\d+(?:st|nd|rd|th))-(level|rank)(?: spell)?", phrase)
            if m:  # a wand's "(7th-Level Spell)" or "(4th-Level)" is printed "7th" or "7th level"
                out.setdefault(m.group(1), name)
                out.setdefault(f"{m.group(1)} {m.group(2)}", name)
        return out


class Items:
    """The item records of a pfsrd2-data tree, by link and by name."""

    def __init__(self, data_dir):
        self.by_link, self.by_path = {}, {}
        self.by_name = collections.defaultdict(list)
        self.item_alternates = {}  # (game_obj, aonid) -> {edition, alternate_link}
        for rec in read_records(data_dir, ITEM_DIRS.values()):
            item = Item(os.path.relpath(rec.path, data_dir), rec.obj)
            # A reprint writes the newest object to every file it owns: copies agree.
            seen = self.by_link.setdefault((item.game_obj, item.aonid), item)
            assert (
                seen.game_id == item.game_id
            ), f"{rec.path}: {item.aonid} differs from {seen.path}"
            self.by_path[item.path] = item
            if seen is item:
                self.by_name[(item.name.lower(), item.edition)].append(item)
            alts = {"edition": item.edition, "alternate_link": rec.obj.get("alternate_link")}
            seen = self.item_alternates.setdefault((item.game_obj, item.aonid), alts)
            assert seen == alts, f"{rec.path}: {item.aonid}'s alternate_link differs"
        # deity names, for "religious symbol of <deity>" with no link: "Angazhan (The
        # Ravenous King)" prints as "angazhan", and "Il’surrish" as "il'surrish".
        self.deities = {
            _words(rec.obj["name"].partition(" (")[0])
            for rec in read_records(data_dir, ["deities"])
        }
        # spells and rituals by (game-obj, aonid): what a scroll or wand holds
        self.spells, self.alternates = {}, {}
        self.spell_names = set()  # _words of every spell's and ritual's name
        for rec in read_records(data_dir, SPELL_DIRS.values()):
            o = rec.obj
            body = o.get("spell") or o.get("ritual")
            kind = body.get("spell_type") if o["game-obj"] == "Spells" else "ritual"
            spell = Spell(
                o["game-obj"],
                o["aonid"],
                o["game-id"],
                o["name"],
                o["edition"],
                body.get("rank"),
                kind,
            )
            seen = self.spells.setdefault((spell.game_obj, spell.aonid), spell)
            assert seen == spell, f"{rec.path}: {spell.aonid} differs from its other copy"
            self.spell_names.add(_words(spell.name))
            alts = {"edition": o["edition"], "alternate_link": o.get("alternate_link")}
            seen = self.alternates.setdefault((spell.game_obj, spell.aonid), alts)
            assert seen == alts, f"{rec.path}: {spell.aonid}'s alternate_link differs"
        dangling = set().union(*map(alternate_keys, self.alternates.values())) - self.spells.keys()
        assert not dangling, f"alternate_link to no record: {sorted(dangling)}"
        for item in self.by_path.values():  # reprint copies too: Resolver.item reads them
            base = self.by_link.get(item.base_weapon)
            if base and not (item.ammo or item.ranged):
                item.ammo, item.ranged = base.ammo, base.ranged

    def named(self, name, edition):
        items = self.by_name.get((name.lower(), edition), [])
        return items[0] if len(items) == 1 else None

    def spell(self, link, name, edition):
        """(the spell a scroll or wand holds, the record its link names): through the Spells or
        Rituals link, moved to its one counterpart in the creature's edition (renamed ones
        too); with no counterpart the linked record stays, with two it is unresolved (PM, ow0r
        2026-12-30). No link: the one spell or ritual of that exact name in the creature's
        edition."""
        if link is None:
            same = [
                s for s in self.spells.values() if (_words(s.name), s.edition) == (name, edition)
            ]
            if len(same) != 1:
                raise SpellUnresolved("spell by name", f"{name}: {len(same)} records")
            return same[0], same[0]
        key = (link["game-obj"], link["aonid"])
        linked = self.spells.get(key)
        if linked is None:
            raise SpellUnresolved("spell link", f"no record for {key}")
        if linked.edition == edition:
            return linked, linked
        other = counterparts(self.alternates, key, edition)
        if len(other) > 1:
            raise SpellUnresolved("spell counterparts", ", ".join(f"{g} {a}" for g, a in other))
        return (self.spells[other[0]] if other else linked), linked


def old_page(web_dir, game_obj, aonid):
    """{name, path, level, price} of an old AoN item page, or None when it has none.

    path is the pfsrd2-data file the page would have written.

    AoN publishes a reprint under a new id, and the newer object overwrites the file
    the old page wrote (CLAUDE.md, "Reprints"). So a link to the old id belongs to the
    record now in that file. The path is <type>/<first source>/<name>.json, as
    universal.files writes it.
    """
    page = os.path.join(web_dir, game_obj, f"{game_obj}.aspx.ID_{aonid}.html")
    if not os.path.exists(page):
        return None
    with open(page, encoding="utf-8") as fp:
        text = fp.read()
    title = re.search(r"<title>\s*(.*?) - ", text, re.S)
    assert title, f"{page}: no title"
    name = html.unescape(title.group(1)).strip()
    soup = BeautifulSoup(text, "html.parser")
    labels = {}
    for b in soup.find_all("b"):
        label = b.get_text(strip=True)
        if label in ("Source", "Price") and label not in labels:
            labels[label] = b
    source = labels.get("Source") and labels["Source"].find_next("a")
    price = labels.get("Price") and str(labels["Price"].next_sibling or "")
    level = re.search(r"\b(?:Item|Weapon|Armor|Shield) (\d+\+?)\b", soup.get_text(" "))
    return {
        "name": name,
        "path": source
        and f"{ITEM_DIRS[game_obj]}/{char_replace(source.get_text(strip=True).split(' pg.')[0])}/{char_replace(name)}.json",
        "level": level and level.group(1),
        "price": price and price.strip().rstrip(";").strip() or None,
    }


class Unresolved(Exception):
    def __init__(self, reason, detail=""):
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class SpellUnresolved(Unresolved):
    """A scroll or wand whose spell or rank does not read: never read as something else instead
    (a stand-in's X, valuables)."""


class NotItem(Unresolved):
    """Never an item, whatever its links: unmarked, not pending "link"."""


class Pending(Exception):
    def __init__(self, value):
        super().__init__(value)
        self.value = value


def bad_splits(gear):
    """Indexes of the entries a number split at its comma left behind: "pouch worth 1"
    and "000 gp" are "worth 1,000 gp". The splitter can also move the halves apart
    ("000 gp" first, "belt worth 3" later), so a three-digit fragment marks every
    "worth N" entry in the same line, and "0nn" or a bare number is always a half."""
    names = [g["name"].strip() for g in gear]
    tails = [i for i, n in enumerate(names) if re.fullmatch(r"\d{3}(?: [cgsp]p)?", n)]
    out = {i for i, n in enumerate(names) if re.match(r"0\d\d\b", n) or re.fullmatch(r"\d+", n)}
    for i in tails:
        heads = [j for j, n in enumerate(names) if re.search(r"\bworth \d{1,3}$", n)]
        if heads or i in out:
            out |= {i, *heads}
        elif i and re.search(r"\d$", names[i - 1]):
            out |= {i - 1, i}
    return out


def _quantity(name):
    """(qty or None, name without it): "2 major antidotes", "antidote (2)"."""
    qty = None
    m = re.match(r"(\d+) (?!(?:feet|foot|ft\.?|pounds?|lbs?\.?|miles?|gallons?|days?)\b)(.+)", name)
    if m:  # not "100 feet of rope"
        qty, name = int(m.group(1)), m.group(2)
    m = re.fullmatch(r"(.+?) \((\d+)\)", name)
    if m:  # its grade in the modifier
        if qty is not None:
            raise Unresolved("two quantities")
        name, qty = m.group(1), int(m.group(2))
    return qty, name


def _ammo_shaped(word):
    """Names ammunition: a known ammunition word, or ends in a generic one ("signal arrows")."""
    return word in AMMO_WORDS or word.split()[-1] in GENERIC_AMMO


def _added(variant, name):
    """The words a variant's name adds to its record's: form and grade."""
    return set(_words(variant).split()) - set(_words(name).split())


def _grade_variant(record, grade):
    """A material record's variant for a printed grade: "Cold Iron Weapon (Low-Grade)"."""
    return f"{record.name} ({grade.title()}-Grade)"


def _ref(item):
    return {"game_id": item.game_id, "entry_type": item.entry_type}


def _rewritten(printed, mods):
    """(qty or None, name) after REWRITES, which never answer for a stand-in."""
    qty, name = _quantity(printed)
    if not any(AS_X.match(m) for m in mods):
        name = REWRITES.get(name, name)
    if name != printed and qty is None:  # "100 feet of erinys-hair rope" -> "2 rope"
        qty, name = _quantity(name)
    return qty, name


def _drop_dragon_colour(words):
    """The words without a dragon's colour printed just before "dragonhide" (DRAGON_COLOURS)."""
    i = words.index("dragonhide") if "dragonhide" in words else 0
    return words[: i - 1] + words[i:] if i and words[i - 1] in DRAGON_COLOURS else words


def _own_spell_record(item):
    """Whether the record is a wand or scroll with a record of its own, not a holder (HOLDERS):
    named "wand of …" or "scroll of …", or with spell-rank variants ("Cyrusian Wand")."""
    if item.name in HOLDERS.values():
        return False
    return bool(SPELL_ITEM.fullmatch(item.name.lower())) or any(
        r is not None for r in item.spell_ranks.values()
    )


# a quantity modifier: "4", "×8", "×5 with blightburn resin"
COUNT = re.compile(r"(?:[×x] ?)?(\d+)|[×x] ?(\d+) (.+)")


def _count(mod):
    """The modifier read as a quantity (a COUNT match), or None."""
    return COUNT.fullmatch(_words(mod).removeprefix("with "))


def _read_ranks(mods, read):
    """(ranks, the modifiers left): read(mod) is a modifier's rank or None. A modifier that
    looks like a rank but does not read as one: unresolved, never a near rank."""
    ranks, rest = set(), []
    for mod in mods:
        rank = read(mod)
        if rank is not None:
            ranks.add(rank)
        elif RANK_WORDS.search(_words(mod)):
            raise SpellUnresolved("spell rank text", mod)
        else:
            rest.append(mod)
    return ranks, rest


def _durability(mods):
    """(hardness, hp, bt) printed in a shield's modifiers, or None."""
    text = "; ".join(mods).lower()
    found = [
        re.search(r"\bhardness (\d+)", text),
        re.search(r"\b(?:hp|hit points) (\d+)|(?:^|; )(\d+) hp\b", text),
        re.search(r"\bbt (\d+)", text),
    ]
    if not all(found):
        return None
    return tuple(int(next(g for g in m.groups() if g)) for m in found)


def _parts(modifier):
    """One modifier's parts: "2; sleep" is two the parser left joined."""
    return [p.strip() for p in modifier["name"].split(";")]


def _mods(entry):
    """The printed modifiers, each joined one split into its parts."""
    return [p for m in entry.get("modifiers") or [] for p in _parts(m)]


def _with_ammo(name, mods):
    """ "crossbow with 10 bolts": the bolts are its ammunition, a modifier."""
    m = re.fullmatch(r"(.+) with (\d+ (?:arrows|bolts|bullets|rounds|darts))", name)
    return (m.group(1), [*mods, m.group(2)]) if m else (name, mods)


def _ends_with(text, phrase):
    n = len(phrase.split())
    return text.split()[-n:] == phrase.split()


def _energy_marked(text):
    """text with each "fire resistant" one word "energy-resistant=fire": a rune phrase that
    still carries the energy printed with it (xr15)."""
    return ENERGY_RESISTANT.sub(lambda m: "energy-resistant=" + m.group(1), text)


def _energy_unmarked(text):
    """(text as the rune tables print it, [the energies its marks carried])."""
    return re.sub(r"=[a-z]+", "", text), re.findall(r"=([a-z]+)", text)


def _energy_printed(text):
    """text with each mark as the hyphenated rune name: "energy-resistant=fire" is
    "fire-resistant" (also where print had "fire resistant")."""
    return re.sub(r"energy-resistant=([a-z]+)", r"\1-resistant", text)


def _words(text):
    return " ".join(text.lower().replace("\u2019", "'").split())


class Resolver:
    def __init__(self, items, web_dir=None):
        self.items = items
        self.web_dir = web_dir
        self.superseded = {}  # (game_obj, aonid) -> (old page, item or None), for the report
        self.by_gid = {i.game_id: i for i in items.by_link.values()}
        # game_id is not unique across types (Griffon Cane is a Weapons and an Equipment page)
        self.by_ref = {}
        for i in items.by_link.values():
            seen = self.by_ref.setdefault((i.entry_type, i.game_id), i)
            assert seen is i, f"{i.path}, {seen.path}: one {i.entry_type} game_id"
        self.strict = False  # own record first: no aliases, description words or other edition
        self.materials = {
            i.name.lower() for i in items.by_link.values() if i.category == "Materials"
        }
        # (edition, material, host) -> the material's record for that kind of item
        self.material_hosts = {}
        for i in items.by_link.values():
            low = i.name.lower()
            for host, word in MATERIAL_HOSTS.items():
                if not (i.material and low.endswith(" " + word.lower())):
                    continue
                key = (i.edition, low.removesuffix(" " + word.lower()), host)
                other = self.material_hosts.setdefault(key, i)
                assert other is i, f"two records for {key}: {other.path}, {i.path}"
        self.runes = collections.defaultdict(dict)  # (edition, host) -> {phrase: (item, variant)}
        for item in items.by_link.values():
            if item.rune_host:
                table = self.runes[(item.edition, item.rune_host)]
                for phrase, variant in self._rune_phrases(item):
                    other = table.setdefault(phrase, (item, variant))[0]
                    assert other is item, f"{item.path} and {other.path} both print as {phrase!r}"
        self.rune_words = {p for table in self.runes.values() for p in table}
        # item alternate_link by the records the links name now: a link to an old id a reprint
        # replaced names the record in that page's file (Repeating Heavy Crossbow -> itself)
        self.counterpart_links = {}
        for key, alts in items.item_alternates.items():
            named = []
            for k in sorted(alternate_keys(alts)):
                rec = items.by_link.get(k) or self._by_old_page(k)[1]
                assert rec, f"{key}: alternate_link to no record: {k}"
                named.append({"game-obj": rec.game_obj, "aonid": rec.aonid})
            self.counterpart_links[key] = {"edition": alts["edition"], "alternate_link": named}

    @staticmethod
    def _rune_phrases(item):
        base = item.name.lower().removesuffix(" rune")  # "Reinforcing Rune": "reinforcing"
        if not item.variants:
            yield base, None
        for name, _ in item.variants:
            low = name.lower()
            m = re.fullmatch(re.escape(base) + r"(?: rune)? \((.+)\)", low)
            if m:
                yield f"{m.group(1)} {base}", name
            elif low.removesuffix(" rune") == base:
                yield base, name

    def item(self, link):
        """The record a link names. A link to an old AoN id whose page a reprint replaced
        takes the record now in the file that page would have written, else the one record
        of that name and type (any edition, 521-Architect 2026-12-28); otherwise None."""
        key = (link["game-obj"], link["aonid"])
        if key in self.items.by_link:
            return self.items.by_link[key]
        if key not in self.superseded:
            self.superseded[key] = self._by_old_page(key)
        return self.superseded[key][1]

    def _by_old_page(self, key):
        """(old page, the record it names now or None) for an id with no record."""
        page = old_page(self.web_dir, *key) if self.web_dir else None
        item = page and self.items.by_path.get(page["path"])
        if page and item is None:
            same = [
                i
                for i in self.items.by_link.values()
                if i.game_obj == key[0] and i.name.lower() == page["name"].lower()
            ]
            item = same[0] if len(same) == 1 else None
        return page, item

    # --- the entry ---

    def resolve(self, entry, edition, corpus=False, split=False):
        """(fields, status, reason). status: resolved, pending:<value> or unresolved.

        corpus: the record is corpus-derived, where an entry whose item can't be found
        by name is pending "link" (521-Architect 2026-12-28). On an AoN record it is
        pending "link" too when it carries an item link, else unmarked. split: the
        entry is half of a number the Items line split at its comma (bad_splits).
        reason is also set on a resolved entry when part of it is only in the report
        (a coated share of ammunition). A NotItem (NOT_ITEMS, valuables) is always
        unmarked."""
        self.note = ""
        self.case = None
        self.printed = ""
        self.strict = False
        try:
            if split:
                raise Unresolved("bad comma split")
            fields = self._choices(self._in_edition(self._resolve(entry, edition, corpus), edition))
        except Pending as p:
            return {"pending": p.value}, f"pending:{p.value}", ""
        except Unresolved as u:
            reason = u.reason + (f": {u.detail}" if u.detail else "")
            # Unmarked means "never an item". A corpus entry, or an AoN entry with an item
            # link, is an item we can't name yet: pending "link" (521-Architect 2026-12-28).
            item_link = any(l["game-obj"] in ITEM_DIRS for l in entry.get("links") or [])
            if not split and (corpus or item_link) and not isinstance(u, NotItem):
                return {"pending": "link"}, "pending:link", reason
            return {}, "unresolved", reason
        return fields, "resolved", self.note

    def _choices(self, fields):
        """fields with each printed choice (_choice, on the entry, a rune or an attached
        piece) as choices {key: word} under its record's key (xr15). The word must be one
        the record's own text uses, and the record one that takes a choice: else the parse
        stops. An entry left without a game_id loses nothing: it is read later in full."""
        out = dict(fields)
        word = out.pop("_choice", None)
        if word and "game_id" in out:
            record = self._record(out)
            word = CHOICE_WORDS.get(word, word)
            key = CHOICE_KEYS.get(record.name)
            assert key, f"{record.path}: a choice {word!r} printed on a record that takes none"
            assert re.search(
                CHOICE_OPTIONS[key].format(re.escape(word)), record.text, re.I | re.M
            ), f"{record.path}: {word!r} is none of its options"
            out["choices"] = {key: word}
        for part in ("runes", "attached"):
            if part in out:
                out[part] = [self._choices(piece) for piece in out[part]]
        return out

    # --- the creature's edition (521-Architect and PM, ow0r 2026-12-31) ---

    def _in_edition(self, fields, edition):
        """fields with every game_id in the creature's edition: the item, its runes and
        material, and each ammunition and attached piece (with their own runes)."""
        out = self._moved(fields, edition) if "game_id" in fields else dict(fields)
        if "runes" in out:
            out["runes"] = [self._moved(r, edition, rune=True) for r in out["runes"]]
        if "material" in out:
            out["material"] = self._moved(out["material"], edition)
            grade = out["material"].get("grade")
            to = self._record(out["material"])
            assert not grade or _grade_variant(to, grade) in dict(to.variants), (
                f"{to.path}: no {_grade_variant(to, grade)}, the grade on "
                f"{self._record(fields['material']).path}"
            )
        for key in ("ammunition", "attached"):
            if key in out:
                out[key] = [self._in_edition(piece, edition) for piece in out[key]]
        return out

    def _moved(self, ref, edition, rune=False):
        """ref on the counterpart, its variant read there; ref itself when there is none, or
        when the variant does not read on it exactly once."""
        linked = self._record(ref)
        to = self._counterpart(linked, edition)
        if to is linked:
            return dict(ref)
        out = {**ref, **_ref(to)}
        if "variant" in ref:
            out["variant"] = self._variant_on(linked, ref["variant"], to)
            if out["variant"] is None:
                return dict(ref)
        if rune and "grade" in ref:
            assert any(
                level == ref["grade"] for _, level in to.variants
            ), f"{to.path}: no variant at level {ref['grade']}, the grade on {linked.path}"
        return out

    def _record(self, ref):
        return self.by_ref[(ref["entry_type"], ref["game_id"])]

    def _counterpart(self, item, edition):
        """The one record of item in edition by alternate_link, renamed ones too, else item."""
        if item.edition == edition:
            return item
        key = (item.game_obj, item.aonid)
        other = counterparts(self.counterpart_links, key, edition)
        assert len(other) <= 1, f"{item.path}: {len(other)} counterparts in {edition}: {other}"
        if not other:
            return item
        to = self.items.by_link[other[0]]
        links = self.counterpart_links
        back = key in alternate_keys(links[other[0]]) and other[0] in alternate_keys(links[key])
        assert back, f"{item.path}, {to.path}: linked one way only"
        assert to.game_obj == item.game_obj, f"{item.path} -> {to.path}: another type"
        return to

    @staticmethod
    def _variant_on(linked, variant, to):
        """The variant of to for linked's variant: the one at its level; where several share
        it on either record, the one whose name adds the same words (form, grade) to its
        record's name. None when not exactly one."""
        level = dict(linked.variants)[variant]
        same = [name for name, lvl in to.variants if lvl == level]
        if len(same) > 1 or sum(lvl == level for _, lvl in linked.variants) > 1:
            same = [n for n in same if _added(n, to.name) == _added(variant, linked.name)]
        return same[0] if len(same) == 1 else None

    def _record_named(self, text, edition, after_runes=False):
        """The one item record (not a rune, raw material or bundle) named or aliased by this
        text in this edition, or in the other one for OTHER_EDITION; else None (an OTHER_EDITION
        name with a record in neither is an AssertionError). self.strict: the record's own
        name only (singular, plural or "the" form), no alias, in this edition."""
        alias = not self.strict and (ALIASES.get(text) or ALIASES.get(text.removesuffix("s")))
        if alias:
            names = alias if isinstance(alias, tuple) else (alias,)  # renamed in the remaster
            found = [i for n in names if (i := self.items.named(n, edition))]
            return found[0] if len(found) == 1 else None
        if after_runes and text in ALIASES_AFTER_RUNES and not self.strict:
            return self.items.named(ALIASES_AFTER_RUNES[text], edition)
        record = self._record_by_forms(text, edition)
        if record or text not in OTHER_EDITION or self.strict:
            return record
        other = "remastered" if edition == "legacy" else "legacy"
        record = self._record_by_forms(text, other)
        assert record, f"OTHER_EDITION {text!r}: no single item record in either edition"
        return record

    def _record_by_forms(self, text, edition):
        """The one item record named this text, singular, plural or with "the", in this
        edition; else None."""
        forms = [text, text + "s", "the " + text]
        if text.endswith("s"):
            forms.append(text[:-1])
        for form in forms:
            same = self.items.by_name.get((form, edition), [])
            # a raw material ("cold iron") is never the item; a precious-material item record
            # ("Elven Chain", "Adamantine Shield") is, with its grade as the variant
            same = [
                i
                for i in same
                if not (i.rune_host or i.category == "Materials" or i.name in BUNDLES)
            ]
            if len(same) == 1:
                return same[0]
        return None

    @staticmethod
    def _own_name(base, name):
        """(prefix, suffix) around the record's own name, singular or plural, in the printed
        name, or None."""
        full = base.name.lower().replace("\u2019", "'")
        own = full.removeprefix("the ")  # "The Deck of Destiny" is printed "deck of destiny"
        forms = {full, own, own + "s", own + "es", own.removesuffix("s")}
        head, of, rest = own.partition(" of ")
        if of:  # "elixirs of life"
            forms |= {f"{head}s of {rest}", f"{head}es of {rest}"}
        for form in sorted(forms, key=len)[::-1]:
            m = re.search(r"(^|\s)" + re.escape(form) + r"($|\s)", name)
            if m:
                return name[: m.start()].strip(), name[m.end() :].strip()
        return None

    @staticmethod
    def _suffix(linked, prefix, suffix):
        """The printed words after the linked record's own name that still need reading."""
        if linked.name in DEITY_CHOICE and re.fullmatch(r"of [a-z'-]+(?: [a-z'-]+)?", suffix):
            return ""  # "religious symbol of Gyronna": the deity is the owner's choice
        suffix = suffix.removeprefix("type ")  # "bracers of armor type ii"
        if suffix in KIND_SUFFIXES and not prefix or suffix in WITH_KEYS.get(linked.name, ()):
            return ""
        if suffix == "armor" and linked.game_obj == "Armor":  # "mantis shell armor"
            return ""
        return suffix

    def _core(self, name, linked, edition):
        """(base, prefix, suffix): the item the printed name names. Its own name must be in
        the print; extra words may only be runes, material or grade. Otherwise
        the longest tail of the print that is a record's exact name or an alias names it,
        and when that differs from the link the link is wrong (self.case, for the bead)."""
        words = name.split()
        named = None
        for k in range(len(words), 0, -1):
            after_runes = bool(re.match(r"\+[1-3]$", words[0])) and k < len(words)
            item = self._record_named(" ".join(words[-k:]), edition, after_runes)
            if item:
                named = (item, " ".join(words[:-k]), k)
                break
        own = self._own_name(linked, name) if linked else None
        if own is not None:
            prefix, suffix = own[0], self._suffix(linked, *own)
            clean = not suffix or suffix in linked.grades()
            longer = (
                named
                and named[0].name != linked.name
                and named[2] >= len(name.split()) - len(prefix.split()) - len(suffix.split())
            )
            if clean and not longer:
                return linked, prefix, suffix
        if named:
            if linked and named[0].name == linked.name:  # the link's record, other edition
                return linked, named[1], ""
            if linked:  # the print names another record
                self.case = ("wrong link", linked, named[0])
            return named[0], named[1], ""
        if linked:
            self.case = ("link text differs", linked, None)
            raise Unresolved("link text differs", linked.name)
        return None, name, ""

    def _resolve(self, entry, edition, corpus):
        printed = _words(entry["name"])
        mods = _mods(entry)
        # a printed value first, so a stand-in or an attached print is checked against it: the
        # value is compared with the main item's price only, never the piece's
        if re.search(r"\bworth\b", printed) or any(WORTH.fullmatch(_words(m)) for m in mods):
            return self._valued(entry, edition, corpus)
        if printed in STAND_INS or any(AS_X.match(m) for m in mods):
            return self._stand_in(entry, printed, mods, edition, corpus)
        attached = ATTACHED.fullmatch(printed)
        if attached and ATTACHABLE.search(attached.group(2)):
            return self._attached(entry, *attached.groups(), edition, corpus)
        return self._read(entry, edition, corpus)

    def _stand_in(self, entry, printed, mods, edition, corpus):
        """An entry printed as working "as X": its own record if the exact printed name (or
        OWN_RECORDS) names one, else X with differs [stand_in]. X unresolved: the entry is
        read as printed (_read), unless X is a scroll or wand whose spell or rank does not
        read, which stops with X's reason."""
        count, name = _quantity(printed)
        links = entry.get("links") or []
        if {l["game-obj"] for l in links} - set(ITEM_DIRS) - {"Conditions"}:
            return self._read(entry, edition, corpus)  # glued ability text: PFSRD2-Parser-9v2h
        mods = [m for m in mods if not AS_X.match(m)]
        own = OWN_RECORDS.get((name, edition)) or OWN_RECORDS.get((name, None))
        if own:
            return self._own_record(own, count, mods, edition)
        if name not in STAND_INS and (fields := self._own_read(entry, edition, corpus)):
            return fields
        x, x_links, lead = self._works_as(entry, name, mods)
        # the entry's own links that name words of X: its runes ("+1", "major striking")
        x_links += [l for l in links if l["game-obj"] in ITEM_DIRS and _words(l["name"]) in x]
        try:
            if "+" in lead and x.count("+") > 1:
                raise Unresolved("runes printed twice", name)
            fields = self._read({"name": x, "links": x_links}, edition, corpus)
        except Pending as p:
            if p.value != "link":  # X is known, its material is pending
                raise
            # no reset: every Pending "link" comes before _core or _modifiers set case or note
            return self._read_as_printed(entry, edition, corpus, f"{x}: {p.value}")
        except Unresolved as e:
            self.note, self.case = "", None
            why = e.reason + (f": {e.detail}" if e.detail else "")
            if isinstance(e, SpellUnresolved):  # X is a scroll or wand: not read as printed
                raise SpellUnresolved("stand-in unresolved", f"{x}: {why}") from None
            return self._read_as_printed(entry, edition, corpus, f"{x}: {why}")
        base = self.by_gid[fields["game_id"]]
        fields["qty"] = count
        ammo = self._modifiers(base, [m for m in mods if m.lower() != "broken"], edition, fields)
        if ammo:
            fields["ammunition"] = ammo
        fields["qty"] = fields["qty"] or 1
        fields["differs"] = ["stand_in", *fields.get("differs", [])]
        return fields

    def _own_read(self, entry, edition, corpus):
        """A stand-in's fields when its printed name reads as a record's own or as a scroll
        or wand of a spell, else None. Pending a material, or a spell or rank that does not
        read: the entry stays so."""
        strict, self.strict = self.strict, True
        try:
            return self._read(entry, edition, corpus)
        except Pending as p:  # nothing sets case or note before a Pending "link"
            if p.value != "link":
                raise
        except SpellUnresolved:
            raise  # "wand of fireball (10th; functions as a club)" is no club
        except Unresolved:
            self.note, self.case = "", None
        finally:
            self.strict = strict
        return None

    def _read_as_printed(self, entry, edition, corpus, detail):
        """X unresolved: the entry as printed, else unresolved with why X was not read."""
        try:
            return self._read(entry, edition, corpus)
        except NotItem:
            raise
        except Unresolved:
            raise Unresolved("stand-in unresolved", detail) from None

    def _own_record(self, own, count, mods, edition):
        """An OWN_RECORDS entry: that record, with the printed count (a ruled count wins)
        and ammunition, and differs ["broken"] when a modifier says so."""
        item = self.items.by_link[own[:2]]
        fields = {**_ref(item), "qty": count}
        broken = "broken" in (m.lower() for m in mods)  # "cane (broken; functions as a staff)"
        ammo = self._modifiers(item, [m for m in mods if m.lower() != "broken"], edition, fields)
        if ammo:
            fields["ammunition"] = ammo
        if broken:
            fields["differs"] = ["broken"]
        return {**fields, "qty": own[2] or fields["qty"] or 1}

    def _works_as(self, entry, name, mods):
        """(X, X's links, the printed words carried onto X) for a stand-in."""
        broken = "broken" in (m.lower() for m in mods)  # "oar (broken; functions as a mace)"
        x = STAND_INS.get(name)
        if x is not None:
            return (f"broken {x}" if broken else x), [], ""
        attached = ATTACHED.fullmatch(name)
        if attached and ATTACHABLE.search(attached.group(2)):
            raise Unresolved("stand-in with an attached piece", name)  # X would drop the piece
        found = [
            (m, p)
            for m in entry.get("modifiers") or []
            for p in map(_words, _parts(m))
            if AS_X.match(p)
        ]
        if len(found) > 1:
            raise Unresolved("two stand-ins printed", name)  # which X print means is not ours
        m, part = found[0]
        x_links = [l for l in m.get("links") or [] if l["game-obj"] in ITEM_DIRS]
        x = AS_X.sub("", part).replace("*", "").strip()
        x = CAVEATS.sub("", re.sub(r"^(?:an?|the) ", "", x))
        # X is read without the modifiers, so a rank would be lost ("broken wand of" too)
        if SPELL_ITEM.search(x) and mods:
            raise SpellUnresolved("stand-in as a scroll or wand, with modifiers", name)
        # A material or its grade printed on the stand-in, before its name or after it
        # ("spoon of cold iron, functions as a dagger"), that X does not print: X would lose
        # it, so the entry waits ("+1 silver spoon (as +1 standard-grade silver staff)" keeps
        # it). A STAND_INS X is ruled as it is ("+1 resilient bone armor": bone is
        # description), above.
        material = (self._grams(name) & self.materials) | (
            set(name.split()) & MATERIAL_GRADES.keys()
        )
        if material - self._grams(x):
            raise Pending("material")
        lead = self._carried(name)
        if lead and x.startswith(lead + " "):  # X prints the runes again: "+1 ... (as +1 ...)"
            lead = ""
        if broken:
            lead = f"broken {lead}".strip()
        return (f"{lead} {x}" if lead else x), x_links, lead

    def _carried(self, name):
        """The leading words of a stand-in's printed name that belong on what it works as:
        how it differs ("broken") and, after a +N, its runes ("+1 striking jambiya,
        functions as a dagger"). A rune word with no +N is part of the name ("shadow
        scissors"). A material is not carried: X must print it (_works_as). Any +N,
        differs word or (after a +N) rune left after the carried words: unresolved, as X
        would lose it ("rusty +1 striking spoon", "+1 rusty striking spoon")."""
        words, i, runes = _energy_marked(name).split(), 0, False
        while i < len(words):
            if words[i] in DIFFERS_WORDS or re.fullmatch(r"\+[1-3]", words[i]):
                runes = runes or words[i].startswith("+")
                i += 1
                continue
            n = runes and next(
                (
                    n
                    for n in (3, 2, 1)
                    if _energy_unmarked(" ".join(words[i : i + n]))[0] in self.rune_words
                ),
                None,
            )
            if not n:
                break
            i += n
        rest = words[i:]
        grams = self._grams(_energy_unmarked(" ".join(rest))[0])
        if (
            any(re.fullmatch(r"\+[1-3]", w) for w in rest)
            or grams & DIFFERS_WORDS.keys()
            or runes
            and grams & self.rune_words
        ):
            raise Unresolved("stand-in words out of order", name)
        return _energy_printed(" ".join(words[:i]))

    def _attached(self, entry, a, b, edition, corpus):
        """ "steel shield with +2 striking shield spikes": the spikes, with their own runes,
        are a piece of their own fixed to the shield. The shield unresolved: the entry is
        read as printed (_read). A piece that is never an item has neither game_id nor
        pending. The shield pending a material: the entry is too."""
        if b.endswith("poison") and not _ammo_shaped(a):
            return self._read(entry, edition, corpus)
        links = entry.get("links") or []
        b_links = [l for l in links if _words(l["name"]) in b]
        a_links = [l for l in links if l not in b_links]
        try:
            fields = self._read({**entry, "name": a, "links": a_links}, edition, corpus)
        except Pending as p:
            if p.value != "link":  # "cold iron steel shield with shield spikes"
                raise
            return self._read(entry, edition, corpus)
        except Unresolved:
            self.note, self.case = "", None
            return self._read(entry, edition, corpus)
        note, case = self.note, self.case
        try:
            piece = {"name": b, **self._read({"name": b, "links": b_links}, edition, corpus)}
        except Pending as p:
            piece = {"name": b, "pending": p.value}
        except NotItem:
            piece = {"name": b}
        except Unresolved:
            piece = {"name": b, "pending": "link"}
        self.note, self.case = note, case
        fields["attached"] = [piece]
        return fields

    def _read(self, entry, edition, corpus):
        """The entry read as printed, with the choice its name or a modifier prints for an
        item whose rules leave one open (xr15): "ring of fire resistance" is Ring of Energy
        Resistance, choices {damage_type: "fire"}. resolve checks the word on the record."""
        name, mods = _words(entry["name"]), entry.get("modifiers") or []
        choice = next((m for p in ITEM_CHOICES if (m := p.fullmatch(name))), None)
        if choice:
            word = choice.group(2)
            name = " ".join(g for g in (choice.group(1), choice.group(3)) if g)
            if choice.re is ITEM_CHOICES[0]:  # a modifier may not name another energy
                named = {
                    CHOICE_WORDS.get(w, w)
                    for m in mods
                    for w in ENERGY_WORD.findall(_words(m["name"]))
                }
                assert named <= {
                    word
                }, f"{entry['name']}: modifiers name {sorted(named)}, not {word}"
        elif CHOICE_MODIFIER.fullmatch(name):
            energy_mods = [m for m in mods if ENERGY_WORD.search(_words(m["name"]))]
            energies = [CHOICE_WORDS.get(w, w) for w in (_words(m["name"]) for m in energy_mods)]
            assert (
                len(energy_mods) <= 1 and set(energies) <= CHOICE_MODIFIER_WORDS
            ), f"{entry['name']}: modifiers {[m['name'] for m in energy_mods]} are not one energy"
            word = energies[0] if energies else None
            mods = [m for m in mods if m not in energy_mods]
        else:
            word = None
        fields = self._read_name({**entry, "name": name, "modifiers": mods}, edition, corpus)
        return {**fields, "_choice": word} if word else fields

    def _read_name(self, entry, edition, corpus):
        printed = _words(entry["name"])
        links = entry.get("links") or []
        mods = _mods(entry)
        if printed in NOT_ITEMS:
            raise NotItem("not an item")
        no_item = Pending("link") if corpus else None
        if re.search(r"\bor\b", printed):
            raise no_item or Unresolved("alternatives")
        qty, name = _rewritten(printed, mods)
        self.printed = name
        name, mods, links, differs = self._differs(name, mods, links, edition)
        if "(" in name:
            raise no_item or Unresolved("second bracket")
        kinds = self._kinds(links)
        spell_item = SPELL_ITEM.fullmatch(name)
        if spell_item and not self._own_wand(name, kinds, edition):
            return self._spell_item(
                spell_item, qty=qty, mods=mods, kinds=kinds, edition=edition, differs=differs
            )
        name = self._item_text(name, kinds)
        chunk = re.fullmatch(r"chunk of (.+)", name)  # raw material: "chunk of cold iron"
        if chunk:
            return self._chunk(chunk.group(1), qty, mods, differs, edition, no_item)
        name, mods = _with_ammo(name, mods)
        linked = kinds["base"][0][1] if kinds["base"] else None
        exact = linked and [v for v, _ in linked.variants if v.lower() == name]
        if exact and not mods:  # "emerald fulcrum lens": one of the record's variants
            fields = {**_ref(linked), "qty": qty or 1, "variant": exact[0]}
            return {**fields, "differs": list(dict.fromkeys(differs))} if differs else fields
        # a precious-material shield is linked as a material: "high-grade dragonhide buckler"
        forms = [(s, f) for _, s in kinds["material"] if (f := self._shield_form(s, name, mods))]
        if len({s.game_id for s, _ in forms}) > 1:  # the legacy and the remastered record
            raise Unresolved("precious shield links of two records")
        if forms:
            shield, (variant,) = forms[0]
            return self._shield(
                shield, variant, qty=qty, mods=mods, differs=differs, edition=edition
            )
        base, prefix, suffix = self._core(name, linked, edition)
        if base is None:
            raise no_item or Unresolved("no base link" if links else "no link")
        return self._described(
            base,
            qty=qty,
            affixes=(prefix, suffix),
            mods=mods,
            kinds=kinds,
            edition=edition,
            differs=differs,
        )

    def _shield_form(self, linked, name, mods):
        """(variant or None,) when the print names a form of the linked precious-material
        shield record, else None. Each such shield is a record of its own, never a material
        (521-Architect, ow0r): "high-grade dragonhide buckler" is "Dragonhide Buckler
        (High-Grade)". No grade printed: the linked record, as its link names it even under
        another material's name ("duskwood shield" linked to the legacy Darkwood Shield:
        keep it), its variant read from the printed Hardness, HP and BT, else none."""
        if not (linked.material and linked.host == "shield"):
            return None
        name = " ".join(_drop_dragon_colour(name.split()))
        forms = collections.defaultdict(list)  # "darkwood buckler" -> its graded variants
        for variant, _ in linked.variants:
            m = re.fullmatch(r"(.+) \((\w+-grade)\)", variant.lower())
            if m and f"{m.group(2)} {m.group(1)}" == name:
                return (variant,)
            if m:
                forms[m.group(1)].append(variant)
        material = linked.name.lower().rsplit(" ", 1)[0]  # "darkwood"
        for form in forms:  # the words before the form must be a material: one form fits
            tail = form.removeprefix(material + " ")
            if name.endswith(" " + tail) and name.removesuffix(" " + tail) in self.materials:
                printed = _durability(mods)
                same = [v for v in forms[form] if printed and linked.durability.get(v) == printed]
                return (same[0] if len(same) == 1 else None,)
        return None

    def _shield(self, linked, variant, *, qty, mods, differs, edition):
        """A precious-material shield's fields. Printed Hardness, HP and BT other than the
        chosen variant's, or that fit no one grade when none is printed, are noted for the
        report; a variant or record with none on record notes nothing."""
        fields = {**_ref(linked), "qty": qty}
        if variant:
            fields["variant"] = variant
        printed, record = _durability(mods), linked.durability.get(variant)
        known = any(d and None not in d for d in linked.durability.values())
        if printed and not variant and known:
            self.note = f"durability {printed} fits no one grade of the record"
        elif printed and record and None not in record and printed != record:
            self.note = f"durability {printed} differs from the record's {record}"
        self._modifiers(linked, mods, edition, fields)
        fields["qty"] = fields["qty"] or 1
        if differs:
            fields["differs"] = list(dict.fromkeys(differs))
        return fields

    def _described(self, base, *, qty, affixes, mods, kinds, edition, differs):
        """The fields of an entry whose base item is known."""
        fields = {**_ref(base), "qty": qty}  # None until a count is read: a printed "1" counts
        variant, runes, material = self._grade_and_runes(base, *affixes, mods, kinds, edition)
        if variant:
            fields["variant"] = variant
        if runes:
            fields["runes"] = runes
        if material:
            fields["material"] = material
        ammo = self._modifiers(base, mods, edition, fields)
        if ammo:
            fields["ammunition"] = ammo
        if fields["qty"] is None:
            fields["qty"] = 1
        if differs:
            fields["differs"] = list(dict.fromkeys(differs))
        if _own_spell_record(base):
            unread = [m for m in mods if not (self._own_rank(m) or _count(m))]
            if unread:
                self._add_note("modifier not read: " + "; ".join(unread))
        return fields

    def _add_note(self, note):
        self.note = "; ".join(n for n in (self.note, note) if n)

    def _differs(self, name, mods, links, edition):
        """(name, mods, links, differs): the printed words that say how the item differs
        from its record, taken off. A record's own name keeps them ("Broken Tusk Pendant")."""
        differs = []
        while (  # "broken greatsword"
            name.split(" ", 1)[0] in DIFFERS_WORDS
            and " " in name
            and not self._record_named(name, edition)
        ):
            word, name = name.split(" ", 1)
            differs.append(DIFFERS_WORDS[word])
        if "broken" in (m.lower() for m in mods):  # "rusted full plate (broken)"
            mods = [m for m in mods if m.lower() != "broken"]
            differs.append("broken")
        if "broken" in differs:  # the word links to the Broken condition
            links = [l for l in links if l["game-obj"] != "Conditions"]
        return name, mods, links, differs

    def _chunk(self, text, qty, mods, differs, edition, no_item):
        """ "chunk of cold iron": the raw material's chunk variant, its modifiers read as an
        item's are ("chunk of silver (2)")."""
        material = self.items.named(text, edition)
        variant = material and f"{material.name} Chunk"
        if not (material and material.material and variant in dict(material.variants)):
            raise no_item or Unresolved("chunk", text)
        fields = {**_ref(material), "qty": qty, "variant": variant}
        self._modifiers(material, mods, edition, fields)
        fields["qty"] = fields["qty"] or 1
        if differs:
            fields["differs"] = list(dict.fromkeys(differs))
        return fields

    def _valued(self, entry, edition, corpus):
        """An entry printed with its own value (in its name, or a modifier that is only
        "worth N gp"): the item when the value is the record's price, else valuables, never
        an item (G1: "hourglass worth 10 gp", record 3 gp). A scroll or wand whose spell
        or rank does not read stays unresolved with its reason. A pending material
        under the item stays pending; with no record it is valuables, pending "link"
        or not (PM, jnvc 2026-12-30). A value split at a comma ("worth 2") is no price."""
        name = _words(entry["name"])
        found = re.search(r"\b" + WORTH.pattern, name)
        mods, own = [], None
        for m in entry.get("modifiers") or []:
            parts = _parts(m)
            own = own or next((w for p in parts if (w := WORTH.fullmatch(_words(p)))), None)
            kept = [p for p in parts if not WORTH.fullmatch(_words(p))]
            if kept:
                mods.append({**m, "name": "; ".join(kept)})
        worth = found or own
        if not (worth and worth.group(2)):
            raise NotItem("valuables")
        if found:  # each pass takes one value off, so this ends
            name = (name[: found.start()] + " " + name[found.end() :]).strip()
        try:
            fields = self._resolve({**entry, "name": name, "modifiers": mods}, edition, corpus)
        except Pending as p:
            if p.value == "link":
                raise NotItem("valuables") from None
            raise
        except SpellUnresolved:
            raise  # the spell's reason stays in the report
        except Unresolved:
            raise NotItem("valuables") from None
        if self.by_gid[fields["game_id"]].price != f"{worth.group(1)} {worth.group(2)}":
            raise NotItem("valuables")
        return fields

    def _item_text(self, name, kinds):
        """The printed name left to read once its spell and deity are accounted for."""
        if kinds["Spells"] or kinds["Rituals"]:
            raise Unresolved("spell link", "not a scroll or wand of a spell")
        # "ring of fire resistance" read without its energy (_read): the record's name
        name = re.sub(r"\bring of resistance$", "ring of energy resistance", name)
        deity = kinds["Deities"]
        if not deity and not kinds["base"]:  # "religious symbol of angazhan", no links
            for choice in DEITY_CHOICE:
                head = re.fullmatch(r"(.*\b" + choice.lower() + r") of (.+)", name)
                if head and head.group(2) in self.items.deities:  # not "of solid gold"
                    name = head.group(1)
        if deity:
            tail = " of " + _words(deity[0][0]["name"])
            if len(deity) > 1 or not name.endswith(tail):
                raise Unresolved("deity link elsewhere")
            name = name[: -len(tail)]
        if len(kinds["base"]) > 1:
            raise Unresolved("base links", str(len(kinds["base"])))
        return name

    def _own_wand(self, name, kinds, edition):
        """Whether to read a scroll or wand as any item is, its rank a grade: its base links
        are not one holder (two links, or a link to another item), or with no base link its
        exact name is a record of its own ("wand of thundering echoes")."""
        base = kinds["base"]
        if base:
            return len(base) > 1 or base[0][1].name not in HOLDERS.values()
        return self._record_named(name, edition) is not None

    def _spell_item(self, printed, *, qty, mods, kinds, edition, differs):
        """ "scroll of fly": the scroll or wand that holds the spell (a linked one, else the
        creature's edition's), its variant for the rank, and spell {game_id, entry_type,
        rank} (PM, ow0r 2026-12-30). A cantrip, focus spell or ritual, a link to anything
        but the holder and the spell, or a rank the holder has no variant for: unresolved,
        in the report, never a near rank."""
        kind, name_rank, text = printed.groups()
        holder = (
            kinds["base"][0][1]
            if kinds["base"]
            else self.items.named(HOLDERS[(kind, edition)], edition)
        )
        assert holder, f"no {HOLDERS[(kind, edition)]} record for {edition}"
        if holder.name not in {n for (k, _), n in HOLDERS.items() if k == kind}:
            raise SpellUnresolved("holder link", f"{kind} linked to {holder.name}")
        spell, linked = self.items.spell(self._spell_link(kinds, text), text, edition)
        if text not in (_words(spell.name), _words(linked.name)):  # the link's id, not its text
            raise SpellUnresolved("spell link names another spell", linked.name)
        if spell.kind != "spell":
            raise SpellUnresolved("spell kind", f"{spell.name}: {spell.kind}")
        rank, rest = self._spell_rank(spell, name_rank, mods)
        variants = [v for v, r in holder.spell_ranks.items() if r == rank]
        if len(variants) != 1:
            raise SpellUnresolved("holder rank", f"{holder.name}: no one variant for rank {rank}")
        fields = {**_ref(holder), "qty": qty, "variant": variants[0]}
        fields["spell"] = {"game_id": spell.game_id, "entry_type": SPELL_DIRS[spell.game_obj]}
        fields["spell"]["rank"] = rank
        if self._modifiers(holder, rest, edition, fields):
            raise SpellUnresolved("ammunition on a spell item", "; ".join(rest))
        fields["qty"] = fields["qty"] or 1
        if differs:
            fields["differs"] = list(dict.fromkeys(differs))
        if spell is not linked:
            moved = f"spell link moved: {linked.game_obj} {linked.aonid} -> {spell.aonid}"
            self._add_note(moved)
        return fields

    @staticmethod
    def _spell_link(kinds, text):
        """The spell item's one Spells or Rituals link, or None. A link to anything but the
        holder and the spell, two spell links, or link text naming another spell: a stop."""
        other = [k for k in ("rune", "bundle", "material", "Deities") if kinds[k]]
        if other:  # "+1 wand of fireball" is nothing print gives
            raise SpellUnresolved("links on a spell item", ", ".join(other))
        links = kinds["Spells"] + kinds["Rituals"]
        if len(links) > 1:
            raise SpellUnresolved("spell links", str(len(links)))
        if links and Resolver._spell_text(links[0][0]["name"]) != text:
            raise SpellUnresolved("spell link text differs", links[0][0]["name"])
        return links[0][0] if links else None

    @staticmethod
    def _spell_rank(spell, name_rank, mods):
        """(rank, the modifiers left): the rank printed in the name or a modifier, else the
        spell's lowest. Two different ranks, a rank under the spell's own, or a modifier that
        looks like a rank but does not read as one: unresolved."""
        assert spell.rank, f"{spell.name} ({spell.aonid}): no rank"
        # the modifiers left are for _modifiers: a count ("2", "×2"); "Trick DC 20" is no count
        ranks, rest = _read_ranks(
            mods, lambda mod: int(m.group(1)) if (m := SPELL_RANK.fullmatch(_words(mod))) else None
        )
        ranks |= {int(name_rank)} if name_rank else set()
        if len(ranks) > 1:
            raise SpellUnresolved("spell ranks", ", ".join(map(str, sorted(ranks))))
        rank = ranks.pop() if ranks else spell.rank
        if rank < spell.rank:
            raise SpellUnresolved("spell rank", f"{spell.name}: {rank} under its rank {spell.rank}")
        return rank, rest

    @staticmethod
    def _spell_text(link_text):
        """The spell a link's text names: the link often covers the whole "scroll of fly"."""
        _, low = _quantity(_words(link_text))
        m = SPELL_ITEM.fullmatch(low)
        return m.group(3) if m else low

    def _grade_and_runes(self, base, prefix, suffix, mods, kinds, edition):
        """(variant, runes, material) from the words around the base item's name."""
        prefix, variant, unprinted = self._variant(base, prefix, suffix, mods)
        for word in () if self.strict else DESCRIPTION_WORDS:
            prefix = re.sub(r"(^|\s)" + word + r"($|\s)", " ", prefix).strip()
        runes, material = self._prefix(base, prefix, kinds, edition)
        # A graded item printed with no grade is the item with no variant ("item known,
        # grade not printed"; 521-Architect 2026-12-28), unless the plain item has a price
        # of its own and so is a thing in itself. Only the item itself: a rune or a
        # scroll's rank with no grade stays pending or unresolved.
        if unprinted and base.price:
            raise Unresolved("grade not printed, record has its own price", base.name)
        return variant, runes, material

    def _kinds(self, links):
        """{kind: [(link, item or None)]}: base, rune, bundle, material, Spells, Rituals,
        Deities."""
        kinds = collections.defaultdict(list)
        for link in links:
            go = link["game-obj"]
            if go not in ITEM_DIRS:
                kinds[go].append((link, None))
                continue
            item = self.item(link)
            if item is None:
                raise Pending("link")
            if item.name in BUNDLES:
                kinds["bundle"].append((link, item))
            elif item.rune_host:
                kinds["rune"].append((link, item))
            elif item.material:
                kinds["material"].append((link, item))
            else:
                kinds["base"].append((link, item))
        other = set(kinds) - {"base", "rune", "bundle", "material", "Spells", "Rituals", "Deities"}
        if other:
            raise Unresolved("link to non-item", ", ".join(sorted(other)))
        return kinds

    def _variant(self, base, prefix, text, mods):
        """(prefix left, variant name, why the grade is unprinted). Variants come before
        runes and material ('silver religious symbol'); an unprinted grade is only
        reported once the rest of the name is accounted for."""
        by_rank = self._variant_by_rank(base, mods)
        if by_rank:
            return prefix, by_rank, None
        if not base.variants:
            return " ".join(w for w in prefix.split() if w not in LOOSE_GRADES), None, None
        graded = self._printed_grade(base, prefix, text, mods)
        if graded:
            return (*graded, None)
        by_durability = self._variant_by_durability(base, mods)
        if by_durability:
            return prefix, by_durability, None
        if LOOSE_GRADES & set(prefix.split()):  # a grade the record doesn't have: no variant
            return " ".join(w for w in prefix.split() if w not in LOOSE_GRADES), None, None
        own = [n for n, _ in base.variants if n.lower() == base.name.lower()]
        if len(own) == 1:
            return prefix, own[0], None
        return prefix, None, "no grade printed"

    @staticmethod
    def _printed_grade(base, prefix, text, mods):
        """(prefix left, variant) for a grade printed around the item or in a modifier, or
        None."""
        grades = base.grades()
        found = []
        for phrase, variant in grades.items():
            for where, hay in (("prefix", prefix), ("suffix", text)) + tuple(
                ("mod", m.lower()) for m in mods
            ):
                if re.search(r"(^|\s)" + re.escape(phrase) + r"($|\s)", hay):
                    found.append((len(phrase), phrase, variant, where))
        if found:
            found.sort(reverse=True)
            ends = [f for f in found if f[3] == "prefix" and _ends_with(prefix, f[1])]
            if ends and all(f[3] == "prefix" for f in found):
                # "+2 greater striking major staff": the word next to the item is its grade,
                # the others belong to its runes
                found = ends[:1]
            _, phrase, variant, where = found[0]
            rest = [f for f in found[1:] if f[1] not in phrase]
            if rest:
                raise Unresolved(
                    "ambiguous grade", ", ".join(sorted({phrase} | {f[1] for f in rest}))
                )
            if where == "prefix":
                # Only the grade word nearest the item: "+3 major striking major staff"
                # keeps the first "major" for the rune.
                last = list(re.finditer(r"(^|\s)" + re.escape(phrase) + r"($|\s)", prefix))[-1]
                prefix = (prefix[: last.start()] + " " + prefix[last.end() :]).strip()
            return prefix, variant
        return None

    def _own_rank(self, mod):
        """The rank a wand or scroll with its own record prints in a modifier, the name of a
        spell maybe after it ("7th-level fireball", st2i PM 2026-12-30), else None."""
        low = _words(mod)
        m = SPELL_RANK.match(low)
        if not m:
            return None
        rest = low[m.end() :]
        tails = {rest.strip()}
        if m.group(0).endswith(" spell"):  # the match took the name's first word: "spellwrack"
            tails.add(("spell" + rest).strip())
        if "" in tails or tails & self.items.spell_names:
            return int(m.group(1))
        return None

    def _variant_by_rank(self, base, mods):
        """A wand or scroll with its own record: the one variant for the rank a modifier
        prints, or None when no modifier prints a rank. A rank the record has no one variant
        for: unresolved, never a near rank, and never read as something else instead."""
        if not _own_spell_record(base):
            return None
        ranks, _ = _read_ranks(mods, self._own_rank)
        if not ranks:
            return None
        if len(ranks) > 1:
            raise SpellUnresolved("spell ranks", ", ".join(map(str, sorted(ranks))))
        rank = ranks.pop()
        variants = [v for v, r in base.spell_ranks.items() if r == rank]
        if len(variants) != 1:
            raise SpellUnresolved("own record rank", f"{base.name}: no one variant for rank {rank}")
        return variants[0]

    @staticmethod
    def _variant_by_durability(base, mods):
        """ "duskwood shield (Hardness 5, HP 20, BT 10)": the one grade with them, or None."""
        printed = _durability(mods)
        same = [
            n
            for n, stats in base.durability.items()
            if printed and stats == printed and n.lower().startswith(base.name.lower() + " (")
        ]
        return same[0] if len(same) == 1 else None

    def _prefix(self, base, prefix, kinds, edition):
        """(runes, material) from the text before the base item: +N, rune phrases, and a
        material with its grade."""
        runes = []
        # Bundle links ("+2 striking" -> Magic Weapon) read as plain rune text in the bundle's edition.
        rune_editions = [item.edition for _, item in kinds["rune"] + kinds["bundle"]]
        if len(set(rune_editions)) > 1:
            raise Unresolved("runes of two editions")
        ed = rune_editions[0] if rune_editions else edition
        words = _energy_marked(prefix).split()
        if not words:
            return runes, None
        host = ENTRY_HOSTS.get(self.printed) or base.host
        words, material = self._material(words, host, kinds, edition)
        if not words:  # "cold iron dagger": only the material
            return runes, material
        m = re.fullmatch(r"\+([1-3])", words[0])
        if m:
            runes.append(self._potency(base, host, m.group(1), ed))
            words = words[1:]
        table = self.runes.get((ed, host), {}) if host else {}
        i = 0
        while i < len(words):
            for n in range(min(4, len(words) - i), 0, -1):
                phrase, energies = _energy_unmarked(" ".join(words[i : i + n]))
                if phrase in table:
                    item, variant = table[phrase]
                    rune = self._rune(item, variant)
                    runes.append({**rune, "_choice": energies[0]} if energies else rune)
                    i += n
                    break
            else:
                if words[i] in UNPRICED_MATERIALS:
                    raise Unresolved("unpriced material", words[i])
                raise Unresolved("remainder", _energy_printed(" ".join(words[i:])))
        return runes, material

    def _material(self, words, host, kinds, edition):
        """(words left, material or None): the one material printed among the words, with
        the grade printed just before it, as its record for the item's kind ("Cold Iron
        Weapon"; 521-Architect, ow0r 2026-12-30). Its edition is its link's, else the
        creature's. No record for that material on that kind of item: pending "material"."""
        words = _drop_dragon_colour(words)  # "+2 resilient white dragonhide breastplate"
        found = self._material_spans(words)
        if not found:
            return words, None
        if len(found) > 1:
            raise Unresolved(
                "two materials", ", ".join(" ".join(words[i : i + n]) for i, n in found)
            )
        i, n = found[0]
        name = " ".join(words[i : i + n])
        start = i - (i > 0 and words[i - 1] in MATERIAL_GRADES)
        grade = MATERIAL_GRADES.get(words[start]) if start < i else None
        if any(not _words(item.name).startswith(name) for _, item in kinds["material"]):
            raise Unresolved("material link differs", name)
        linked = {item.edition for _, item in kinds["material"]}
        if len(linked) > 1:
            raise Unresolved("material links of two editions")
        record = self.material_hosts.get((linked.pop() if linked else edition, name, host))
        if record is None:
            raise Pending("material")
        material = _ref(record)
        if grade:
            variant = _grade_variant(record, grade)
            if variant not in dict(record.variants):
                raise Unresolved("material grade", variant)
            material["grade"] = grade
        return words[:start] + words[i + n :], material

    def _material_spans(self, words):
        """(index, length) of each material named among the words, in word order; at each
        word the longest name wins (a three-word name before a one-word one)."""
        found, i = [], 0
        while i < len(words):
            n = next((n for n in (3, 2, 1) if " ".join(words[i : i + n]) in self.materials), 0)
            if n:
                found.append((i, n))
            i += n or 1
        return found

    @staticmethod
    def _grams(text):
        """Every run of one to three words in the text."""
        words = text.split()
        return {" ".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words))}

    def _potency(self, base, host, plus, edition):
        if host not in POTENCY:  # a shield takes no potency rune
            raise Unresolved("rune on an item with no rune host", base.name)
        rune = self.items.named(POTENCY[host], edition)
        if rune is None:
            raise Unresolved("no potency rune record", f"{POTENCY[host]} {edition}")
        return self._rune(rune, f"{rune.name} (+{plus})")

    @staticmethod
    def _rune(item, variant):
        rune = _ref(item)
        if item.variants:
            levels = [lvl for n, lvl in item.variants if n == variant]
            if len(levels) != 1:
                raise Unresolved("rune variant", f"{item.name}: {variant}")
            rune["grade"] = levels[0]
        return rune

    def _modifiers(self, base, mods, edition, fields):
        """Sets qty; returns the ammunition list, one object per kind, or None."""
        ammo = []
        for mod in mods:
            low = _words(mod).removeprefix("with ")  # "with 20 arrows"
            m = _count(mod)
            if m:
                if fields["qty"] is not None:
                    raise Unresolved("two quantities")
                fields["qty"] = int(m.group(1) or m.group(2))
                if m.group(3):
                    self.note = self.note or f"not read: {m.group(3)}"
                continue
            m = re.match(r"\d+ (.+)", low)
            if not m:
                continue  # "Hardness 5", "functions as leather armor": not quantities
            if not (base.ammo or base.ranged or m.group(1) in AMMO_WORDS):
                if _ammo_shaped(m.group(1)):  # "longsword (10 bolts)"
                    self.note = self.note or f"ammunition on an item that takes none: {mod}"
                continue  # "2 doses"
            if re.search(r"\b(coated|of which)\b", low):
                self.note = f"coated share: {mod}"  # a form for the share is for 521-Architect
                continue
            ammo += self._ammo_parts(base, mod, low, edition)
        if len({a["name"] for a in ammo}) < len(ammo):
            raise Unresolved("ammunition kind printed twice")
        return ammo or None

    def _ammo_parts(self, base, mod, low, edition):
        """ "20 arrows and 5 signal arrows": one ammunition object per kind."""
        ammo = []
        for part in re.split(r",? and |, ", low):
            m = re.fullmatch(r"(\d+) (.+)", part)
            if not m:
                raise Unresolved("ammunition", mod)
            if _ammo_shaped(m.group(2)):
                ammo.append(self._ammo(base, m.group(2), int(m.group(1)), edition))
            else:  # "3 charges", "4 magazines with 5 bolts each": shown as printed
                self.note = self.note or f"not ammunition: {part}"
        return ammo

    def _ammo(self, base, word, qty, edition):
        """{name, qty} with the record it names, else pending "ammunition"."""
        ammo = {"name": word, "qty": qty}
        own = self.items.by_link.get(base.ammo[0]) if len(base.ammo) == 1 else None
        item = None
        if word in GENERIC_AMMO or (own and word == own.name.lower()):
            # the record of that exact name ("bolts" is Bolts, on a longbow too), else the
            # weapon record's own ammunition link if it names the word ("darts" on a
            # blowgun is Blowgun Darts); "darts" on a longbow is neither
            named = self.items.named(word, edition)
            if own and (named is None or own.name == named.name):
                named = own if word.removesuffix("s") in own.name.lower() else None
            item = named
        elif word in AMMO_WORDS:
            item = self.items.named(AMMO_WORDS[word], edition)
        ammo.update(_ref(item) if item else {"pending": "ammunition"})
        return ammo
