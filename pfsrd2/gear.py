"""Resolve a creature's gear entries to the items they name (PFSRD2-Parser-ow0r, step 1).

A pass over a finished pfsrd2-data tree, like pf2_entry_ids --stamp. It reads only
an entry's printed name, links and modifiers (left exactly as they are) plus the item
records, and sets beside them:

  game_id     the base item's game-id (the record the link points at; never an edition swap)
  qty         an integer, 1 unless a modifier is only a number ("dart (4)")
  variant     the exact name in the item's stat_block.variants
  runes       [{game_id, grade?}], grade the LEVEL of the rune's variant (+1 weapon potency = 2)
  ammunition  [{name, qty, game_id? | pending?}], one per kind, from a modifier like "20 arrows"
  pending     "spell", "material", "rune" or "link": pfsrd2 expects to describe the whole
              entry later ("link": a corpus entry, or a link to an old AoN id, with no
              exact match yet; PFSRD2-Parser-jnvc reviews them)

An entry is in one of three states: game_id (fully described), pending (consumers wait),
or neither (never an item; shown as printed). Never both. Nothing is guessed: anything a
rule here does not account for leaves the entry unresolved, with a reason for the report.
Contract: the 2026-12-25 comments on PFSRD2-Parser-ow0r.
"""

import collections
import glob
import json
import os
import re

from bs4 import BeautifulSoup

from universal.files import char_replace

FIELDS = ("game_id", "entry_type", "qty", "variant", "runes", "ammunition", "pending")
ITEM_DIRS = {"Equipment": "equipment", "Weapons": "weapons", "Armor": "armor", "Shields": "shields"}
GRADE_WORDS = ("minor", "lesser", "moderate", "greater", "major", "true", "supreme")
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
    "wooden taws": "Wooden Taws",
    "explosive ammunition": "Explosive Ammunition",
    "freezing ammunition": "Freezing Ammunition",
}
POTENCY = {"weapon": "Weapon Potency", "armor": "Armor Potency"}
BUNDLES = {"Magic Weapon": "weapon", "Magic Armor": "armor"}
# A graded item printed with no grade: game_id and no variant, no flag ("item known,
# grade not printed"; 521-Architect 2026-12-28, on the ow0r bead). Only for the item
# itself: a rune or a scroll's rank with no grade stays pending or unresolved.
UNPRINTED_GRADE_RESOLVES = True
MATERIAL_GRADES = {"low-grade", "standard-grade", "high-grade"}  # read with the material, step 2
# Printed text -> record name, where print and the record name differ. A checked-in
# list read by the PM; anything not here, and not some record's exact name, is not
# guessed (PFSRD2-Parser-ow0r, 2026-12-28).
ALIASES = {
    "harp": "Musical Instrument",
    "lute": "Musical Instrument",
    "flute": "Musical Instrument",
    "tambourine": "Musical Instrument",
    "panpipes": "Musical Instrument",
    "wineskin": "Waterskin",
    "robes": "Clothing",
    "studded leather": "Studded Leather Armor",
    "potion of healing": "Healing Potion",
    "ring of energy resistance": "Ring of Energy Resistance",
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
    "artisan tools": "Artisan's Tools",
    "instrument": "Musical Instrument",  # "handheld instrument": the grade is Handheld
    "small harp": "Musical Instrument",
    "morin khurr": "Musical Instrument",
}
# Aliases only after runes: "+1 hide" is Hide Armor, a bare "hide" may not be.
ALIASES_AFTER_RUNES = {"hide": "Hide Armor"}
# Words after a record's exact name that only say what it is ("jade cat talisman",
# "nightmare salt poison"), allowed when nothing is printed before the name.
KIND_SUFFIXES = {"talisman", "poison"}
# Printed words that only describe an item's look and change nothing it is: dropped.
# Not rules terms (broken, shoddy), sizes, or materials with a record of their own.
DESCRIPTION_WORDS = ("somewhat disheveled", "battered", "crude", "defiled", "tarnished")
DESCRIPTION_WORDS += ("wooden", "pewter", "obsidian")  # no Materials record of that name
# What a set of manacles is printed with.
WITH_KEYS = {"Manacles": {"with keys", "with key", "and keys", "and key"}}
# Printed text that names something carried that is not the item its link points at
# ("keys to manacles"): never an item, so left unmarked instead of pending "link".
NOT_ITEMS = {
    "keys to manacles",
    "key to chest",
    "keys to prisoner cages",
    "keys to each dormitory door and slave manacles",
    "secure storage key",
}
# Materials printed before an item with no price in our PF2 sources: the entry stays
# pending "link" with this reason, not "remainder" (PM ruling, PFSRD2-Parser-ow0r).
UNPRICED_MATERIALS = {"voidglass": "material with no price in our PF2 sources"}
# Records printed with "of <deity>" after them, with or without a deity link.
DEITY_CHOICE = {"Religious Symbol", "Religious Text"}
HOSTS = {"Handwraps of Mighty Blows": "weapon"}  # an Equipment record that takes weapon runes
# Energy-Resistant is printed with the energy chosen: "greater fire resistant".
ENERGY_RESISTANT = re.compile(r"\b(?:acid|cold|electricity|fire|sonic)[- ]resistant\b")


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
        self.price = (sb.get("price") or {}).get("text")
        self.variants = [(v["name"], v.get("level")) for v in sb.get("variants") or []]
        rune = sb.get("rune")
        self.rune_host = rune.get("host") if rune else None
        self.ammo = sorted(
            {
                (link["game-obj"], link["aonid"])
                for mode in (sb.get("offense") or {}).get("weapon_modes") or []
                for link in (mode.get("ammunition") or {}).get("links") or []
            }
        )

    @property
    def host(self):
        """Which fundamental runes the item takes: weapon, armor or None."""
        if self.game_obj == "Weapons":
            return "weapon"
        if self.game_obj == "Armor":
            return "armor"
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
            m = re.fullmatch(r"(\d+(?:st|nd|rd|th))-(level|rank) spell", phrase)
            if m:  # a wand's "(7th-Level Spell)" is printed "7th" or "7th level"
                out.setdefault(m.group(1), name)
                out.setdefault(f"{m.group(1)} {m.group(2)}", name)
        return out


class Items:
    """The item records of a pfsrd2-data tree, by link and by name."""

    def __init__(self, data_dir):
        self.by_link, self.by_path = {}, {}
        self.by_name = collections.defaultdict(list)
        for sub in ITEM_DIRS.values():
            for f in sorted(glob.glob(os.path.join(data_dir, sub, "**", "*.json"), recursive=True)):
                with open(f) as fp:
                    record = json.load(fp)
                item = Item(os.path.relpath(f, data_dir), record)
                # A reprint writes the newest object to every file it owns: copies agree.
                seen = self.by_link.setdefault((item.game_obj, item.aonid), item)
                assert seen.game_id == item.game_id, f"{f}: {item.aonid} differs from {seen.path}"
                self.by_path[item.path] = item
                if seen is item:
                    self.by_name[(item.name.lower(), item.edition)].append(item)

    def named(self, name, edition):
        items = self.by_name.get((name.lower(), edition), [])
        return items[0] if len(items) == 1 else None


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
        html = fp.read()
    title = re.search(r"<title>\s*(.*?) - ", html, re.S)
    if not title:
        return None
    name = title.group(1).strip()
    soup = BeautifulSoup(html, "html.parser")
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


class Pending(Exception):
    def __init__(self, value):
        super().__init__(value)
        self.value = value


def bad_splits(gear):
    """Indexes of the entries a number split at its comma left behind: "pouch worth 1"
    and "000 gp" are "worth 1,000 gp". The splitter can also move the halves apart
    ("000 gp" first, "belt worth 3" later), so a three-digit fragment marks every
    "worth N" entry in the same line, and "0nn" or a bare number is always a half.
    A bead for the splitter."""
    names = [g["name"].strip() for g in gear]
    tails = [i for i, n in enumerate(names) if re.match(r"\d{3}\b", n)]
    out = {i for i, n in enumerate(names) if re.match(r"0\d\d\b", n) or re.fullmatch(r"\d+", n)}
    for i in tails:
        heads = [j for j, n in enumerate(names) if re.search(r"\bworth \d{1,3}$", n)]
        if heads or i in out:
            out |= {i, *heads}
        elif i and re.search(r"\d$", names[i - 1]):
            out |= {i - 1, i}
    return out


def _ref(item):
    return {"game_id": item.game_id, "entry_type": item.entry_type}


def _words(text):
    return " ".join(text.lower().replace("\u2019", "'").split())


class Resolver:
    def __init__(self, items, web_dir=None):
        self.items = items
        self.web_dir = web_dir
        self.superseded = {}  # (game_obj, aonid) -> (old page, item or None), for the report
        self.materials = {
            i.name.lower() for i in items.by_link.values() if i.category == "Materials"
        }
        self.runes = collections.defaultdict(dict)  # (edition, host) -> {phrase: (item, variant)}
        for item in items.by_link.values():
            if item.rune_host:
                for phrase, variant in self._rune_phrases(item):
                    self.runes[(item.edition, item.rune_host)].setdefault(phrase, (item, variant))

    @staticmethod
    def _rune_phrases(item):
        base = item.name.lower()
        if not item.variants:
            yield base, None
        for name, _ in item.variants:
            low = name.lower()
            m = re.fullmatch(re.escape(base) + r" \((.+)\)", low)
            if m:
                yield f"{m.group(1)} {base}", name
            elif low == base:
                yield base, name

    def item(self, link):
        """The record a link names. A link to an old AoN id whose page a reprint replaced
        takes the record now in the file that page would have written, else the one record
        of that name and type (any edition, 521-Architect 2026-12-28); otherwise None."""
        key = (link["game-obj"], link["aonid"])
        if key in self.items.by_link:
            return self.items.by_link[key]
        if key not in self.superseded:
            page = old_page(self.web_dir, *key) if self.web_dir else None
            item = page and self.items.by_path.get(page["path"])
            if page and item is None:
                same = [
                    i
                    for i in self.items.by_link.values()
                    if i.game_obj == key[0] and i.name.lower() == page["name"].lower()
                ]
                item = same[0] if len(same) == 1 else None
            self.superseded[key] = (page, item)
        return self.superseded[key][1]

    # --- the entry ---

    def resolve(self, entry, edition, corpus=False, split=False):
        """(fields, status, reason). status: resolved, pending:<value> or unresolved.

        corpus: the record is corpus-derived, where an entry whose item can't be found
        by name is pending "link" (521-Architect 2026-12-28); on an AoN record it is
        never an item and stays unmarked. split: the entry is half of a number the
        Items line split at its comma (bad_splits). reason is also set on a resolved
        entry when part of it is only in the report (a coated share of ammunition)."""
        self.note = ""
        self.case = None
        try:
            if split:
                raise Unresolved("bad comma split")
            fields = self._resolve(entry, edition, corpus)
        except Pending as p:
            return {"pending": p.value}, f"pending:{p.value}", ""
        except Unresolved as u:
            reason = u.reason + (f": {u.detail}" if u.detail else "")
            # Unmarked means "never an item". A corpus entry, or an AoN entry with an item
            # link, is an item we can't name yet: pending "link" (521-Architect 2026-12-28).
            item_link = any(l["game-obj"] in ITEM_DIRS for l in entry.get("links") or [])
            if not split and (corpus or item_link) and _words(entry["name"]) not in NOT_ITEMS:
                return {"pending": "link"}, "pending:link", reason
            return {}, "unresolved", reason
        return fields, "resolved", self.note

    def _record_named(self, text, edition, after_runes=False):
        """The one item record (not a rune, material or bundle) whose name, singular or
        plural, or whose alias, is this text in this edition; else None."""
        if text in ALIASES:
            return self.items.named(ALIASES[text], edition)
        if after_runes and text in ALIASES_AFTER_RUNES:
            return self.items.named(ALIASES_AFTER_RUNES[text], edition)
        forms = [text, text + "s", "the " + text]
        if text.endswith("s"):
            forms.append(text[:-1])
        for form in forms:
            same = self.items.by_name.get((form, edition), [])
            same = [i for i in same if not (i.rune_host or i.material or i.name in BUNDLES)]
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

    def _core(self, name, linked, edition):
        """(base, prefix, suffix): the item the printed name names. Its own name must be in
        the print; extra words may only be runes, material or grade (rule 1). Otherwise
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
            prefix, suffix = own
            if linked.name in DEITY_CHOICE and re.fullmatch(r"of [a-z'-]+(?: [a-z'-]+)?", suffix):
                suffix = ""  # "religious symbol of Gyronna": the deity is the owner's choice
            suffix = suffix.removeprefix("type ")  # "bracers of armor type ii"
            if suffix in KIND_SUFFIXES and not prefix or suffix in WITH_KEYS.get(linked.name, ()):
                suffix = ""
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
            if linked and named[0] is not linked:
                self.case = ("wrong link", linked, named[0])
            elif linked:
                self.case = ("alias", linked, named[0])
            return named[0], named[1], ""
        if linked:
            self.case = ("link text differs", linked, None)
            raise Unresolved("link text differs", linked.name)
        return None, name, ""

    def _resolve(self, entry, edition, corpus):
        name = _words(entry["name"])
        links = entry.get("links") or []
        # "2; sleep" is two modifiers the parser left joined
        mods = [p.strip() for m in entry.get("modifiers") or [] for p in m["name"].split(";")]
        no_item = Pending("link") if corpus else None
        if re.search(r"\bor\b", name):
            raise no_item or Unresolved("alternatives")
        qty = None
        m = re.match(
            r"(\d+) (?!(?:feet|foot|ft\.?|pounds?|lbs?\.?|miles?|gallons?|days?)\b)(.+)", name
        )
        if m:  # "2 major antidotes", not "100 feet of rope"
            qty, name = int(m.group(1)), m.group(2)
        m = re.fullmatch(r"(.+?) \((\d+)\)", name)
        if m:  # "antidote (2)", its grade in the modifier
            if qty is not None:
                raise Unresolved("two quantities")
            name, qty = m.group(1), int(m.group(2))
        if "(" in name:
            raise no_item or Unresolved("second bracket")
        kinds = collections.defaultdict(list)
        for link in links:
            go = link["game-obj"]
            if go in ITEM_DIRS:
                item = self.item(link)
                if item is None:
                    raise Pending("link")
                kind = (
                    "bundle"
                    if item.name in BUNDLES
                    else "rune"
                    if item.rune_host
                    else "material"
                    if item.material
                    else "base"
                )
                kinds[kind].append((link, item))
            else:
                kinds[go].append((link, None))
        other = set(kinds) - {"base", "rune", "bundle", "material", "Spells", "Deities"}
        if other:
            raise Unresolved("link to non-item", ", ".join(sorted(other)))
        if re.match(r"^(scroll|wand)s? of ", name) and not self._record_named(name, edition):
            raise Pending("spell")  # with or without a rank, linked to the spell or not
        if kinds["Spells"]:
            raise Unresolved("spell link", "not a scroll or wand of a spell")
        name = re.sub(
            r"^ring of (?:acid|cold|electricity|fire|sonic) resistance$",
            "ring of energy resistance",
            name,
        )
        deity = kinds["Deities"]
        if deity:
            tail = " of " + _words(deity[0][0]["name"])
            if len(deity) > 1 or not name.endswith(tail):
                raise Unresolved("deity link elsewhere")
            name = name[: -len(tail)]
        if len(kinds["base"]) > 1:
            raise Unresolved("base links", str(len(kinds["base"])))
        m = re.fullmatch(r"(.+) with (\d+ (?:arrows|bolts|bullets|rounds|darts))", name)
        if m:  # "crossbow with 10 bolts": the bolts are its ammunition
            name, mods = m.group(1), [*mods, m.group(2)]
        linked = kinds["base"][0][1] if kinds["base"] else None
        base, prefix, suffix = self._core(name, linked, edition)
        if base is None:
            raise no_item or Unresolved("no base link" if links else "no link")
        fields = {**_ref(base), "qty": 1}
        prefix, variant, unprinted = self._variant(base, prefix, suffix, mods)
        for word in DESCRIPTION_WORDS:
            prefix = re.sub(r"(^|\s)" + word + r"($|\s)", " ", prefix).strip()
        runes, pending = self._prefix(base, prefix, kinds, edition)
        if pending:
            raise Pending(pending)
        if unprinted and base.price:
            # A record with a price of its own and grades too: the plain item is a
            # thing in itself, so an unprinted grade can't be read as "grade unknown".
            raise Unresolved("grade not printed, record has its own price", base.name)
        if unprinted and not UNPRINTED_GRADE_RESOLVES:
            raise Unresolved("ambiguous grade", unprinted)
        if variant:
            fields["variant"] = variant
        if runes:
            fields["runes"] = runes
        ammo = self._modifiers(base, mods, edition, fields)
        if ammo:
            fields["ammunition"] = ammo
        if qty is not None:
            if fields["qty"] != 1:
                raise Unresolved("two quantities")
            fields["qty"] = qty
        return fields

    def _variant(self, base, prefix, text, mods):
        """(prefix left, variant name, why the grade is unprinted). Variants come before
        runes and material ('silver religious symbol'); an unprinted grade is only
        reported once the rest of the name is accounted for."""
        if not base.variants:
            return prefix, None, None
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
            _, phrase, variant, where = found[0]
            rest = [f for f in found[1:] if f[1] not in phrase]
            if rest:
                raise Unresolved(
                    "ambiguous grade", ", ".join(sorted({phrase} | {f[1] for f in rest}))
                )
            if where == "prefix":
                prefix = re.sub(r"(^|\s)" + re.escape(phrase) + r"($|\s)", " ", prefix).strip()
            return prefix, variant, None
        own = [n for n, _ in base.variants if n.lower() == base.name.lower()]
        if len(own) == 1:
            return prefix, own[0], None
        return prefix, None, "no grade printed"

    def _prefix(self, base, prefix, kinds, edition):
        """(runes, pending) from the text before the base item: +N, rune phrases, material."""
        runes, pending = [], None
        # Bundle links ("+2 striking" -> Magic Weapon) read as plain rune text in the bundle's edition.
        rune_editions = [item.edition for _, item in kinds["rune"] + kinds["bundle"]]
        if len(set(rune_editions)) > 1:
            raise Unresolved("runes of two editions")
        ed = rune_editions[0] if rune_editions else edition
        words = ENERGY_RESISTANT.sub("energy-resistant", prefix).split()
        if not words:
            return runes, None
        host = base.host
        m = re.fullmatch(r"\+([1-3])", words[0])
        if m:
            if not host:
                raise Unresolved("rune on an item with no rune host", base.name)
            rune = self.items.named(POTENCY[host], ed)
            if rune is None:
                raise Unresolved("no potency rune record", f"{POTENCY[host]} {ed}")
            runes.append(self._rune(rune, f"{rune.name} (+{m.group(1)})"))
            words = words[1:]
        table = self.runes.get((ed, host), {}) if host else {}
        i = 0
        while i < len(words):
            for n in range(min(4, len(words) - i), 0, -1):
                phrase = " ".join(words[i : i + n])
                if phrase in table:
                    item, variant = table[phrase]
                    runes.append(self._rune(item, variant))
                    i += n
                    break
                if phrase in self.materials or phrase in MATERIAL_GRADES:
                    pending = pending or "material"
                    i += n
                    break
            else:
                if words[i] in UNPRICED_MATERIALS:
                    raise Unresolved("unpriced material", words[i])
                raise Unresolved("remainder", " ".join(words[i:]))
        return runes, pending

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
            low = _words(mod)
            m = re.fullmatch(r"(?:[×x] ?)?(\d+)", low)
            if m:  # "4", "×8"
                fields["qty"] = int(m.group(1))
                continue
            if not re.match(r"\d+ ", low) or not (base.ammo or low.split(" ", 1)[1] in AMMO_WORDS):
                continue  # "Hardness 5", "2 doses", "functions as leather armor": not quantities
            if re.search(r"\b(coated|of which)\b", low):
                self.note = f"coated share: {mod}"  # a form for the share is for 521-Architect
                continue
            for part in re.split(r",? and |, ", low):
                m = re.fullmatch(r"(\d+) (.+)", part)
                if not m:
                    raise Unresolved("ammunition", mod)
                ammo.append(self._ammo(base, m.group(2), int(m.group(1)), edition))
        return ammo or None

    def _ammo(self, base, word, qty, edition):
        ammo = {"name": word, "qty": qty}
        own = self.items.by_link.get(base.ammo[0]) if len(base.ammo) == 1 else None
        if word in GENERIC_AMMO or (own and word == own.name.lower()):
            if own:  # the weapon record's own ammunition link ("blowgun darts")
                ammo.update(_ref(own))
            return ammo
        if word in AMMO_WORDS:
            item = self.items.named(AMMO_WORDS[word], edition)
            if item:
                ammo.update(_ref(item))
        return ammo
