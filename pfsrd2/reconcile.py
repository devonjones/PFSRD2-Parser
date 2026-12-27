"""Reconcile the AoN and corpus source layers into one record per game-id.

The superrepo's docs/source-layers.md is the design: pairing by game-id
(section 1), the value rules 1-6, links and the row shape (section 2), and the
record shape (section 3), and "Failure handling": bad inputs write nothing,
and a book that fails a check (reconcile_books) is withheld while the other
books are written.

A paired record is AoN's record with each disputed value replaced by the
winning side's, plus the corpus citation, at the type's reconciled schema
version. Every difference left after normalisation is a report row.
"""

import collections
import json
import os
import re
import shutil

import jsonschema

from pfsrd2 import reconcile_books as books
from pfsrd2.schema import validate_against_schema
from universal.universal import PRINT_SOURCE_MARKERS, RESULT_LABELS, walk
from universal.utils import error_line, is_empty

# Not compared as values. Identity and metadata the corpus doesn't model, and
# enrichment attached after parsing: a paired holder keeps AoN's value for
# these (the corpus's where only it has one); aonid and corpus each come from
# their own side. links is the exception: each holder's links get their own
# row and follow it (links rules, _Pair.links), so the published list is
# AoN's, the corpus's, or the corpus's plus AoN links its text names. Inside
# a value compared whole all of these go with the winning side, and each AoN
# link the corpus side doesn't also carry is reported as not carried.
NOISE = frozenset(
    {
        "aonid",
        "corpus",
        "game-id",
        "schema_version",
        "license",
        "links",
        "link",
        "alt",
        "game-obj",
        "edition",
        "universal_monster_ability",
        "href",
        "alternate_link",
        "image",
        "images",
        "blog_clearance",
    }
)

# The reconciled version of each schema whose records can be paired
# (section 3), and the schema each record type is written to.
RECONCILED_VERSION = {"creature": 1.5, "hazard": 1.1}
SCHEMA_OF = {"creature": "creature", "npc": "creature", "hazard": "hazard"}

CLASSES = ("converter_bug", "aon_error", "real_difference", "unknown")
_CULPRIT = {"converter_bug": "aon", "aon_error": "corpus"}

# Rule 4's closed list of expansions: print abbreviates, AoN writes it out.
_EXPANSIONS = (re.compile(r"As [^.,;]+\."),)
# Words that open a written-out "As ..." sentence, where no creature is named.
_NOT_A_NAME = r"(?!(?:a|an|the|long|soon|if|it|its|you|your|they|their|part|well|much|far|with) )"
# Print pointing elsewhere instead of writing the ability out: "As bogey. ...",
# "As spriggan bully, but ...", "See *Monster Core* 246."
_ABBREVIATION = re.compile(rf"As {_NOT_A_NAME}[^.,;]+?(?:\.|, but )|See \*[^*]+\* \d+\.")
# Parts print writes beside its shorthand ("Soulscent (occult) As ..."), not in it.
_STATED_BESIDE_SHORTHAND = frozenset({"traits", "action_type"})
# uma_usage's borrowed-creature and unparsed-text fields ("As X." gives
# as_creature): they follow a text that took AoN's.
_PARSED_FROM_TEXT = frozenset({"as_creature", "forms", "unparsed_prefix", "unparsed_suffix"})
# "As bogey." and nothing else: not "As long as ...", "As bogey but ..." or
# "As young forest dragon except 40 temporary Hit Points." (print changes a number).
_AS_CREATURE = re.compile(rf"As {_NOT_A_NAME}(?!.* (?:as|but|except|with) )[^.,;]+\.")

# pdf_vs_aon_errata forms (printings.tsv): does AoN carry errata our PDF lacks?
_DATE = r"\d{4}-\d\d-\d\d"
_ERRATA_FORMS = (
    (re.compile("AoN lists no errata"), False),
    (re.compile(f"PDF last modified {_DATE} before AoN errata {_DATE}"), True),
    (re.compile(f"text check {_DATE}: PDF before AoN errata {_DATE}"), True),
    (
        re.compile(
            f"PDF last modified {_DATE} after AoN errata {_DATE}"
            r"( \(that errata is for the legacy book\))?"
        ),
        False,
    ),
)

_MISSING = object()


def aon_newer(errata):
    """Rule 5: True when printings.tsv's pdf_vs_aon_errata says AoN has errata
    our PDF lacks. Any form outside the accepted list ("unknown: no PDF date"
    included) raises: the book's level isn't recorded."""
    for form, newer in _ERRATA_FORMS:
        if form.fullmatch(errata):
            return newer
    raise ValueError(f"pdf_vs_aon_errata form not accepted: {errata!r}")


def normalise(value):
    if isinstance(value, str):
        return value.translate(books.NORM)
    if isinstance(value, list):
        return [normalise(v) for v in value]
    if isinstance(value, dict):
        return {k: normalise(v) for k, v in value.items()}
    return value


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in NOISE}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _dicts(value, need=lambda v: True):
    return isinstance(value, list) and value and all(isinstance(v, dict) and need(v) for v in value)


def _named(value):
    return _dicts(value, lambda v: isinstance(v.get("name"), str))


_MARKER = re.compile(rf"(.+) (?:{'|'.join(PRINT_SOURCE_MARKERS)})")


def _unmarked(name):
    m = _MARKER.fullmatch(name)
    return m.group(1) if m else name


def _by_name(i, item):
    return normalise(item["name"]), item["name"]


def _by_spell_name(i, item):
    return _unmarked(normalise(item["name"])), item["name"]


def _by_block(i, item):
    kind = next((k for k in ("cantrips", "constant") if item.get(k)), "")
    return (item.get("level"), kind), f"{kind} {item.get('level')}".strip()


def _by_position(i, item):
    return i, f"#{i + 1}"


def _keyer(path, aon, corpus):
    """How to pair the elements of two lists at path, or None: compare whole.
    Named lists pair by name (a spell's printed source marker stripped);
    spell_list blocks by (level, cantrips, constant); hitpoints entries by
    position when both sides have as many. Any other list is compared whole."""
    field = path.rsplit(".", 1)[-1]
    if _named(aon) and _named(corpus):
        return _by_spell_name if field == "spells" else _by_name
    if field == "spell_list" and _dicts(aon) and _dicts(corpus):
        return _by_block
    if field == "hitpoints" and _dicts(aon) and _dicts(corpus) and len(aon) == len(corpus):
        return _by_position
    return None


def _labels(items, key_of):
    """Each element's (key, occurrence, path label): #2, #3 for repeats."""
    seen, out = {}, []
    for i, item in enumerate(items):
        key, label = key_of(i, item)
        seen[key] = seen.get(key, 0) + 1
        out.append((key, seen[key], label + (f"#{seen[key]}" if seen[key] > 1 else "")))
    return out


def _link_pairs(links):
    if links is None:
        return None
    return [[link.get("name"), [link.get("game-obj"), link.get("aonid")]] for link in links]


def _is_link(value):
    return isinstance(value, dict) and value.get("type") == "link"


def _links_within(value):
    """Every link pair anywhere inside value, in document order: each
    holder's links list, then each link object it holds (a skill's link,
    a source's link and errata), value itself included."""
    found = _link_pairs([value]) if _is_link(value) else []

    def collect(s, _):
        found.extend(_link_pairs(s.get("links") if isinstance(s.get("links"), list) else []))
        for v in s.values():
            if _is_link(v):
                found.extend(_link_pairs([v]))

    walk(value, lambda s: isinstance(s, dict), collect)
    return found


class _Pair:
    def __init__(self, game_id, rulings, patterns, aon_is_newer):
        self.game_id = game_id
        self.rulings = rulings
        self.patterns = patterns
        self.aon_is_newer = aon_is_newer
        self.rows, self.used, self.problems, self.dropped_links = [], set(), [], []

    def ruling(self, row):
        rul = self.rulings.get((self.game_id, row["path"]))
        if rul is None:
            return None
        self.used.add(rul["id"])
        if not self._matches(rul, row):
            self.problems.append((rul["id"], "stale: a source value no longer equals the ruling's"))
        for side in ("aon", "corpus"):
            if books.needless_hash(rul[side], row[side]):
                self.problems.append((rul["id"], f"{side} value is hashed but fits the cap"))
        if _CULPRIT.get(rul["class"], rul["chosen"]) != rul["chosen"]:
            self.problems.append(
                (rul["id"], f"chooses {rul['chosen']} against its class {rul['class']}")
            )
        return rul

    def pattern(self, row):
        for pat in self.patterns:
            cls = pat(row)
            if cls:
                return cls
        return None

    def decide(self, row):
        rul = self.ruling(row)
        if rul:
            return dict(
                row, chosen=rul["chosen"], rule=1, ruling=rul["id"], **{"class": rul["class"]}
            )
        cls = self.pattern(row) or "unknown"
        done = {"class": cls, "ruling": None}
        if cls in _CULPRIT:
            return dict(row, chosen=_CULPRIT[cls], rule=2, **done)
        if is_empty(row["aon"]) or is_empty(row["corpus"]):
            return dict(row, chosen="aon" if is_empty(row["corpus"]) else "corpus", rule=3, **done)
        if isinstance(row["aon"], str) and isinstance(row["corpus"], str):
            if any(exp.fullmatch(row["corpus"]) for exp in _EXPANSIONS):
                return dict(row, chosen="aon", rule=4, **done)
        if self.aon_is_newer:
            return dict(row, chosen="aon", rule=5, **done)
        return dict(row, chosen="corpus", rule=6, **done)

    def leaf(self, aon, corpus, path):
        """A value compared whole: the published value, or _MISSING."""
        a = None if aon is _MISSING else _strip(aon)
        c = None if corpus is _MISSING else _strip(corpus)
        if a is not None and c is not None and normalise(a) == normalise(c):
            return aon
        row = self.decide({"game-id": self.game_id, "path": path, "aon": a, "corpus": c})
        self.rows.append(row)
        if row["chosen"] == "aon":
            return aon
        self._not_carried(path, _links_within(aon), _links_within(corpus))
        return corpus

    def value(self, aon, corpus, path):
        if _is_link(aon) or _is_link(corpus):  # a link's name and target go together
            return self.leaf(aon, corpus, path)
        if isinstance(aon, dict) and isinstance(corpus, dict):
            return self.holder(aon, corpus, path)
        key_of = _keyer(path, aon, corpus)
        if key_of:
            return self.elements(aon, corpus, path, key_of)
        return self.leaf(aon, corpus, path)

    def holder(self, aon, corpus, path):
        start = len(self.rows)
        out = {}
        for key in [*aon, *(k for k in corpus if k not in aon)]:
            if key in NOISE:
                if key != "links":
                    out[key] = aon[key] if key in aon else corpus[key]
                continue
            v = self.value(
                aon.get(key, _MISSING), corpus.get(key, _MISSING), f"{path}.{key}" if path else key
            )
            if v is not _MISSING:
                out[key] = v
        self._parts_follow_text(path, start, aon, out)
        if "links" in aon or "links" in corpus:
            fields = {
                f"{path}.{k}" if path else k
                for k in {*aon, *corpus} - NOISE
                if isinstance(aon.get(k), str) or isinstance(corpus.get(k), str)
            }
            texts = [r for r in self.rows[start:] if r["path"] in fields]
            links = self.links(aon.get("links"), corpus.get("links"), path, out, texts)
            if links is not None:
                out["links"] = links
        return out

    def _parts_follow_text(self, path, start, aon, out):
        """A part AoN alone writes out (an effect, a requirement: corpus null,
        so rule 3 took AoN) takes the class of its holder's text row when that
        text is print's shorthand or citation ("As bogey. ...", "See ...") and
        took AoN: print wrote no parts, and the class is decided on the text.
        A text that writes the ability out classes no part, since a part print
        lacks there may be a converter drop. Nor do traits or an action: print
        states those beside its shorthand, so AoN alone having them may be a
        drop. Known limit: range is sometimes stated there too, and follows."""
        prefix = f"{path}." if path else ""
        text = next((r for r in self.rows[start:] if r["path"] == f"{prefix}text"), None)
        if text is None or text["class"] == "unknown" or text["chosen"] != "aon":
            return
        if self._stale(text):
            return
        self._take_parsed_fields(prefix, start, text, aon, out)
        if not isinstance(text["corpus"], str) or not _ABBREVIATION.match(text["corpus"]):
            return
        for row in self.rows[start:]:
            part = row["path"][len(prefix) :]
            if row is text or not row["path"].startswith(prefix) or "." in part or "[" in part:
                continue
            if part in _STATED_BESIDE_SHORTHAND:
                continue
            if row["rule"] == 3 and row["corpus"] is None and row["class"] == "unknown":
                row["class"] = text["class"]

    def _take_parsed_fields(self, prefix, start, text, aon, out):
        """uma_usage's fields restate the text they were parsed from ("As summer
        hora queen." gives as_creature), so they are AoN's, or absent, as AoN's
        record has them, and take the text's class. A ruling or pattern that
        kept print's value for one of them is reported, not overridden."""
        rows = [
            r
            for r in self.rows[start:]
            if r["path"].startswith(prefix)
            and re.match(r"[^.\[]*", r["path"][len(prefix) :])[0] in _PARSED_FROM_TEXT
        ]
        kept = [r for r in rows if r["rule"] in (1, 2) and r["chosen"] != "aon"]
        if kept:
            for r in kept:
                why = "its text took AoN's, so this field must too"
                self.problems.append((r["ruling"] or self.game_id, f"{r['path']}: {why}"))
            return
        for row in rows:
            if row["rule"] not in (1, 2):
                row.update(chosen="aon", **{"class": text["class"]})
        for field in _PARSED_FROM_TEXT:
            if field in aon:
                out[field] = aon[field]
            else:
                out.pop(field, None)

    def _stale(self, row):
        rul = self.rulings.get((self.game_id, row["path"]))
        return rul is not None and not self._matches(rul, row)

    @staticmethod
    def _matches(rul, row):
        return all(books.ruling_value_matches(rul[s], row[s]) for s in ("aon", "corpus"))

    def elements(self, aon, corpus, path, key_of):
        """Lists pair element by element on key_of's key and occurrence; an element
        with no partner is a one-sided row under its own label."""
        a_lab, c_lab = _labels(aon, key_of), _labels(corpus, key_of)
        c_at = {(k, n): i for i, (k, n, _) in enumerate(c_lab)}
        a_keys = {(k, n) for k, n, _ in a_lab}
        out, placed = [], set()

        def corpus_only(upto):
            for i in range(upto):
                key = c_lab[i][:2]
                if key not in a_keys and i not in placed:
                    placed.add(i)
                    v = self.leaf(_MISSING, corpus[i], f"{path}[{c_lab[i][2]}]")
                    if v is not _MISSING:
                        out.append(v)

        for i, (k, n, label) in enumerate(a_lab):
            j = c_at.get((k, n))
            if j is None:
                v = self.leaf(aon[i], _MISSING, f"{path}[{label}]")
            else:
                corpus_only(j)
                v = self.value(aon[i], corpus[j], f"{path}[{label}]")
            if v is not _MISSING:
                out.append(v)
        corpus_only(len(corpus))
        return out

    def links(self, aon, corpus, path, out, texts):
        """One links row per holder, compared as its (name, target) pairs.
        texts: the rows of the holder's own text fields."""
        pa, pc = _link_pairs(aon), _link_pairs(corpus)
        if normalise(pa) == normalise(pc):
            return aon
        where = f"{path}.links" if path else "links"
        row = {"game-id": self.game_id, "path": where, "aon": pa, "corpus": pc, "rule": None}
        rul = self.ruling(row)
        merge = False
        if rul:
            row.update(chosen=rul["chosen"], ruling=rul["id"], **{"class": rul["class"]})
        elif texts:
            # one links array, several text fields: any corpus-chosen text
            # makes the links corpus's, and its row is the one copied
            pick = next((r for r in texts if r["chosen"] == "corpus"), texts[0])
            row.update(chosen=pick["chosen"], ruling=pick["ruling"], **{"class": pick["class"]})
            merge = pick["chosen"] == "corpus"
        else:
            cls = self.pattern(row) or "unknown"
            row.update(
                chosen="corpus" if cls == "aon_error" else "aon", ruling=None, **{"class": cls}
            )
        self.rows.append(row)
        if row["chosen"] == "aon":
            return aon
        published = list(corpus or [])
        if merge:
            text = normalise(" ".join(v for v in out.values() if isinstance(v, str))).lower()
            names = {normalise(link.get("name", "")).lower() for link in published}
            for link in aon or []:
                name = normalise(link.get("name", "")).lower()
                if name and name not in names and name in text:
                    published.append(link)
                    names.add(name)
        self._not_carried(row["path"], pa or [], _link_pairs(published))
        return published if corpus is not None or published else None

    def _not_carried(self, path, aon_pairs, kept):
        """Report each AoN link pair the published side's pairs (kept) don't
        match once normalised, counting repeats."""
        kept = [normalise(pair) for pair in kept]
        for pair in aon_pairs:
            if normalise(pair) in kept:
                kept.remove(normalise(pair))
            else:
                self.dropped_links.append((path, pair))


def reconcile_pair(aon, corpus, *, rulings=None, patterns=(), aon_is_newer=False):
    """One paired record and its report rows.

    rulings: {(game-id, path): ruling}, the ledger's entries in the ruling
    shape. patterns: callables, row -> class or None, tried in order.
    Returns (record, rows, used ruling ids, problems, AoN links not carried).
    """
    schema = SCHEMA_OF.get(aon["type"])
    # the corpus writes an NPC as a creature (pattern npc_type); nothing else crosses
    same = corpus["type"] == aon["type"] or (aon["type"], corpus["type"]) == ("npc", "creature")
    if schema not in RECONCILED_VERSION or not same:
        raise ValueError(f"{aon['game-id']}: can't pair a {aon['type']} with a {corpus['type']}")
    pair = _Pair(aon["game-id"], rulings or {}, patterns, aon_is_newer)
    record = pair.holder(aon, corpus, "")
    record["schema_version"] = RECONCILED_VERSION[schema]
    return record, pair.rows, pair.used, pair.problems, pair.dropped_links


_SPLIT_NAMES = re.compile(
    "|".join([*map(re.escape, RESULT_LABELS), "Effect", r"Requirements?", r"Stage \d+"])
)


def split_element(row):
    """A degree of success, affliction stage, Effect or Requirements line the
    converter split out of its ability into an element of its own (9orl A1,
    A2; PFSRD2-Parser-wk2s)."""
    if row["aon"] is None and isinstance(row["corpus"], dict):
        if _SPLIT_NAMES.fullmatch(row["corpus"].get("name", "")):
            return "converter_bug"
    return None


_SPELL_NAME = re.compile(r".*\.spells\[[^\]]*\]\.name")


def source_marker(row):
    """A spell name the converter kept print's source marker on ("agitate
    LODM" for AoN's "agitate"; PFSRD2-Parser-wk2s). Pairing already strips
    the marker, so the two are the same spell in the same block."""
    a, c = row["aon"], row["corpus"]
    if _SPELL_NAME.fullmatch(row["path"]) and isinstance(a, str) and isinstance(c, str):
        if normalise(c) != normalise(a) and _unmarked(normalise(c)) == normalise(a):
            return "converter_bug"
    return None


def npc_type(row):
    """An NPC the converter wrote as a creature: the corpus can't tell them
    apart, so AoN's type stands."""
    if row["path"] == "type" and (row["aon"], row["corpus"]) == ("npc", "creature"):
        return "converter_bug"
    return None


def as_creature_text(row):
    """Print's whole text is "As <creature>." and AoN writes the ability out
    (rule 4 takes AoN's): print abbreviates. "As X, but ..." is not this."""
    a, c = row["aon"], row["corpus"]
    if row["path"] == "text" or row["path"].endswith(".text"):
        if isinstance(a, str) and a.strip() and isinstance(c, str):
            if _AS_CREATURE.fullmatch(c):
                return "real_difference"
    return None


def aon_only_links(row):
    """AoN links a holder the corpus links nothing in (print has no links).
    Only asked when the holder's text fields agree: a links row with a text
    row takes that row's class instead."""
    if row["path"] == "links" or row["path"].endswith(".links"):
        if is_empty(row["corpus"]) and not is_empty(row["aon"]):
            return "real_difference"
    return None


def _aon_only(row, path, cls):
    if row["path"] == path and is_empty(row["corpus"]) and not is_empty(row["aon"]):
        return cls
    return None


def recall_knowledge(row):
    """AoN's Recall Knowledge DCs: its own numbers, not printed in the stat block."""
    return _aon_only(row, "stat_block.creature_type.knowledge", "real_difference")


def family_unconverted(row):
    """The family print heads its pages with, which the converter doesn't
    carry yet (PFSRD2-Parser-qykb)."""
    return _aon_only(row, "stat_block.creature_type.family", "converter_bug")


def sections_unconverted(row):
    """Lore sections and sidebars, which the corpus layer has none of yet
    (PFSRD2-Parser-heq9)."""
    return _aon_only(row, "sections", "converter_bug")


# The closed list of known patterns, tried in order.
PATTERNS = (
    split_element,
    source_marker,
    npc_type,
    as_creature_text,
    aon_only_links,
    recall_knowledge,
    family_unconverted,
    sections_unconverted,
)


_RULING_KEYS = frozenset({"game-id", "path", "chosen", "class"})


def rulings_from(ledger):
    """{(game-id, path): ruling} for the ledger entries in the ruling shape;
    the others are evidence (section 2, rule 1). An entry with only some of
    the ruling keys, a ruling without id, book, aon or corpus, or a ruling id used
    twice, raises."""
    out, ids = {}, set()
    for entry in ledger["entries"]:
        has = _RULING_KEYS & entry.keys()
        if not has:
            continue
        if has != _RULING_KEYS:
            raise books.BadInput(f"ruling {entry.get('id')}: missing {sorted(_RULING_KEYS - has)}")
        lack = sorted({"id", "book", "aon", "corpus"} - entry.keys())
        if lack:
            raise books.BadInput(f"ruling {entry.get('id')}: missing {lack}")
        if not isinstance(entry["id"], str) or not entry["id"]:
            raise books.BadInput(f"ruling id {entry['id']!r} is not a name")
        names = all(isinstance(entry[k], str) and entry[k] for k in ("game-id", "path"))
        if not (names and books.is_code(entry["book"])):
            raise books.BadInput(f"ruling {entry['id']}: book, game-id or path is not a name")
        if entry["id"] in ids:
            raise books.BadInput(f"ruling id {entry['id']} used twice")
        ids.add(entry["id"])
        key = (entry["game-id"], entry["path"])
        if key in out:
            raise books.BadInput(f"two rulings for {key}: {out[key]['id']}, {entry['id']}")
        if entry["chosen"] not in ("aon", "corpus") or entry["class"] not in CLASSES:
            raise books.BadInput(f"ruling {entry['id']}: bad chosen or class")
        out[key] = entry
    return out


def _records(root, side):
    """({game-id: [relative path, ...]}, {game-id: its first record's summary,
    with "books": every file's corpus book}) for a layer's record files. The
    layer's top-level files (README, game_id_aliases.json) and the checked-in
    reconcile/ files are not records."""
    out, first = {}, {}

    def unreadable(exc):
        raise books.BadInput(f"{root}: unreadable: {exc}") from exc

    if not os.path.isdir(root):
        raise books.BadInput(f"{root}: not a layer directory")
    for dirpath, dirs, files in os.walk(root, onerror=unreadable):
        dirs[:] = sorted(
            d for d in dirs if d != ".git" and (dirpath, d) != (root, books.CHECKED_IN)
        )
        if dirpath == root:
            continue
        for name in sorted(files):
            if not name.endswith(".json"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            record = _record(os.path.join(root, rel))
            books.check_layer_record(side, rel, record)
            out.setdefault(record["game-id"], []).append(rel)
            summary = first.setdefault(record["game-id"], _summary(rel, record))
            summary.setdefault("books", set()).add(books.dig(record, "corpus", "book"))
    return {gid: sorted(rels) for gid, rels in out.items()}, first


def _summary(rel, record):
    """What book attribution and B9 read: the layer directory, name, the
    corpus book, AoN's first source (none for an AoN source record) and the
    aonid. check_layer_record has checked a corpus record's book and name and
    an AoN record's source; the aonid may be absent."""
    return {
        "type": rel.split(os.sep, 1)[0],
        "name": record.get("name"),
        "book": books.dig(record, "corpus", "book"),
        "source": books.dig(record, "sources", 0, "name"),
        "aonid": record.get("aonid"),
    }


def _record(path):
    try:
        with open(path) as fp:
            record = json.load(fp)
        record["game-id"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise books.BadInput(f"{path}: not a record: {error_line(exc)}") from exc
    return record


def _load(path):
    with open(path) as fp:
        return json.load(fp)


def _reconcile_one(gid, aon_paths, corpus_path, printings, rulings):
    """One pair: (record or None when it can't be published, rows, used ruling
    ids, problems, AoN links not carried, (aon, corpus) as loaded). A pair
    that fails its schema or degree check still reports the problems found
    before; the caller counts every ruling of a failed pair as used, so none
    is reported unused."""
    a = _load(aon_paths[0])
    c = _load(corpus_path)
    sides = (a, c)
    if any(_load(other) != a for other in aon_paths[1:]):
        return None, [], set(), [(gid, f"AoN copies differ: {aon_paths}")], [], sides
    where = os.path.basename(corpus_path)
    book = c["corpus"]["book"]
    if book not in printings:
        return (
            None,
            [],
            set(),
            [(gid, f"{where}: book {book!r} is not in printings.tsv")],
            [],
            sides,
        )
    try:
        newer = aon_newer(printings[book]["pdf_vs_aon_errata"])
        record, rows, used, problems, dropped = reconcile_pair(
            a, c, rulings=rulings, patterns=PATTERNS, aon_is_newer=newer
        )
    except (KeyError, ValueError) as exc:
        return None, [], set(), [(gid, f"{where}: {error_line(exc)}")], [], sides
    try:
        validate_against_schema(record, f"{SCHEMA_OF[record['type']]}.schema.json")
    except jsonschema.ValidationError as exc:
        at = "/".join(map(str, exc.absolute_path)) or "(top)"
        why = f"{where}: fails its schema at {at}: {exc.message}"
        return None, [], set(), [*problems, (gid, why)], [], sides
    except AssertionError as exc:
        why = f"{where}: fails its degree check: {' '.join(str(exc).split())}"
        return None, [], set(), [*problems, (gid, why)], [], sides
    return record, rows, used, problems, dropped, sides


def _by_aon_id(corpus, alias, problems):
    """{AoN game-id: [corpus path, ...]}, resolving corpus ids through alias."""
    paired = {}
    for cid, rels in sorted(corpus.items()):
        if len(rels) > 1:
            problems.append((cid, f"corpus record in two files: {rels}"))
        paired.setdefault(alias.get(cid, cid), []).append(rels[0])
    return paired


def _checked_in(corpus_dir):
    """{book: (report tuples, record set)} as checked in; None where absent."""
    root = os.path.join(corpus_dir, books.CHECKED_IN)
    out = {}
    for book in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not os.path.isdir(os.path.join(root, book)):
            raise books.BadInput(f"{root}/{book}: not a book's directory")
        files = [os.path.join(root, book, f) for f in (books.REPORT, books.RECORD_SET)]
        try:
            out[book] = tuple(_load(f) if os.path.exists(f) else None for f in files)
        except (OSError, ValueError) as exc:
            raise books.BadInput(f"{root}/{book}: {error_line(exc)}") from exc
        books.check_checked_in_files(book, *out[book])
    return out


class _Run:
    """One reconcile run, planned whole before anything is written: each
    file's game-id, each game-id's books, and each book's failures."""

    def __init__(self, aon_dir, corpus_dir, printings, ledger, aliases):
        self.aon_dir, self.corpus_dir, self.printings = aon_dir, corpus_dir, printings
        self.alias = books.check_aliases(aliases)
        entries = books.check_ledger(ledger)
        self.rulings = rulings_from(ledger)
        self.unmatched = [e for e in entries if e.get("field") == "identity.unmatched"]
        self.aon, self.aon_meta = _records(aon_dir, "aon")
        self.corpus, self.corpus_meta = _records(corpus_dir, "corpus")
        self.files = []  # (rel, data, src, game-id)
        self.gid_books = collections.defaultdict(set)
        self.rows = collections.defaultdict(list)
        self.record_sets = collections.defaultdict(dict)
        self.failed = collections.defaultdict(list)
        self.dropped, self.renamed, self.used = [], [], set()
        self.paired_books = set()
        self.checked_in = _checked_in(corpus_dir)
        self.source_names = books.source_names(aon_dir, printings)

    def fail(self, book, why):
        self.failed[book].append(why)

    def aon_books(self, gid):
        source = self.aon_meta[gid]["source"]
        return {b for b, name in self.source_names.items() if name == source}

    def plan(self):
        pair_problems = []
        paired = _by_aon_id(self.corpus, self.alias, pair_problems)
        cids_of = collections.defaultdict(list)
        for cid in sorted(self.corpus):
            cids_of[self.alias.get(cid, cid)].append(cid)
        for gid in sorted(set(self.aon) | set(paired)):
            for cid in cids_of[gid]:
                book = self.corpus_meta[cid]["book"]
                self.record_sets[book][cid] = gid if gid in self.aon else books.UNMATCHED
                self.gid_books[gid] |= self.corpus_meta[cid]["books"]  # each file's book
            if len(paired.get(gid, ())) > 1:  # game-ids are unique, paired or not
                pair_problems.append((gid, f"two corpus records pair with it: {paired[gid]}"))
            self._route(gid, paired, cids_of[gid])
        self._written_twice()
        for what, why in pair_problems:
            for book in sorted(self.gid_books.get(self.alias.get(what, what), ())):
                self.fail(book, f"{what}: {why}")
        for rul in self.rulings.values():
            if rul["id"] not in self.used:
                self.fail(rul["book"], f"{rul['id']}: unused ruling")

    def _route(self, gid, paired, cids):
        """Copy a one-sided record, or reconcile a pair."""
        if gid not in paired:
            self.gid_books[gid] |= self.aon_books(gid)
            self._copy(self.aon_dir, self.aon[gid], gid)
        elif gid not in self.aon:
            self._copy(self.corpus_dir, [rel for cid in cids for rel in self.corpus[cid]], gid)
        else:
            self.pair(gid, self.corpus_meta[cids[0]]["book"], paired[gid][0])

    def _copy(self, root, rels, gid):
        self.files += [(rel, None, os.path.join(root, rel), gid) for rel in rels]

    def _written_twice(self):
        first = {}
        for rel, _, src, gid in self.files:
            label = src or "a pair"
            if first.setdefault(rel, (gid, label))[0] != gid:
                why = f"{rel}: written twice: {first[rel][1]} and {label}"
                for book in sorted(self.gid_books[gid] | self.gid_books[first[rel][0]]):
                    self.fail(book, why)

    def pair(self, gid, book, corpus_rel):
        self.paired_books.add(book)
        aon_paths = [os.path.join(self.aon_dir, rel) for rel in self.aon[gid]]
        record, rows, used, problems, dropped, sides = _reconcile_one(
            gid, aon_paths, os.path.join(self.corpus_dir, corpus_rel), self.printings, self.rulings
        )
        self.used |= used
        by_id = {r["id"]: r for r in self.rulings.values()}
        for what, why in problems:
            self.fail(by_id[what]["book"] if what in by_id else book, f"{what}: {why}")
        for rid in sorted(used):
            if by_id[rid]["book"] != book:
                why = f"ruling {rid} is for {by_id[rid]['book']}, applied to {book}'s {gid}"
                for b in sorted({book, by_id[rid]["book"]}):
                    self.fail(b, why)
        if record is None:
            # the pair is reported failed: its rulings can't be judged unused
            self.used |= {r["id"] for (g, _), r in self.rulings.items() if g == gid}
            return
        self.rows[book] += rows
        self.dropped += [{"game-id": gid, "path": path, "link": link} for path, link in dropped]
        for b, whys in books.extra_spells(book, gid, record, sides, _spell_block).items():
            for why in whys:
                self.fail(b, why)
        if os.path.basename(corpus_rel) not in {os.path.basename(r) for r in self.aon[gid]}:
            self.renamed.append([self.aon[gid][0], corpus_rel])
        self.files += [(rel, record, None, gid) for rel in self.aon[gid]]

    def reconciled(self):
        """Books with a corpus record, checked-in files or a ruling."""
        named = {m["book"] for m in self.corpus_meta.values()} | set(self.checked_in)
        return sorted(named | {r["book"] for r in self.rulings.values()})

    def judge(self, web_dir):
        corpus_books = {m["book"] for m in self.corpus_meta.values()}
        unpaired = [
            (m["book"], m["name"], cid)
            for cid, m in self.corpus_meta.items()
            if self.alias.get(cid, cid) not in self.aon
        ]
        results = [books.pairing(unpaired, self.unmatched), books.ruling_size(self.rulings)]
        for book in self.reconciled():
            report, record_set = self.checked_in.get(book, (None, None))
            if book not in corpus_books:
                results.append({book: ["checked-in files or rulings, but no records"]})
            results += [
                books.record_set(book, self.record_sets[book], record_set),
                books.ratchet(book, books.report_tuples(self.rows[book]), report),
                books.printings(
                    book,
                    self.printings.get(book),
                    book in self.paired_books,
                    self.source_names.get(book),
                    aon_newer,
                ),
                books.unknown_rows(book, self.rows[book]),
                self.pages(book, web_dir),
            ]
        for book, whys in books.merge(*results).items():
            self.failed[book] += whys

    def pages(self, book, web_dir):
        """B9 over the page types the book's records can be on AoN: the
        corpus layer's types, and NPCs for monsters (the converter writes
        NPCs under monsters/)."""
        entries = [e for e in self.unmatched if e["book"] == book and e["reason"] == "not_on_aon"]
        if not entries:
            return {}
        if web_dir is None:
            raise books.BadInput(f"{book} has not_on_aon entries: pfsrd2-web is needed")
        kinds = {m["type"] for m in self.corpus_meta.values() if m["book"] == book}
        kinds |= {"npcs"} if "monsters" in kinds else set()
        found = {}
        for kind in sorted(kinds):
            ids = {m["aonid"] for m in self.aon_meta.values() if m["type"] == kind}
            found |= books.missing_pages(web_dir, kind, ids)
        return books.not_on_aon(book, entries, found)

    def withheld_ids(self):
        """Every game-id of a failed book: its records, and both sides of each
        record-set entry, as run and as checked in (alias and reprint twins)."""
        out = {gid for gid, bs in self.gid_books.items() if bs & set(self.failed)}
        for book in self.failed:
            for rs in (
                self.record_sets[book],
                (self.checked_in.get(book) or (None, None))[1] or {},
            ):
                out |= {self.alias.get(c, c) for c in rs} | set(rs.values())
        return out


def _spell_block(holder, block):
    """B8's key: the spells holder's name and the block's pairing key."""
    return (normalise(holder.get("name")), *_by_block(0, block)[0])


def plan_layers(aon_dir, corpus_dir, *, printings, ledger, aliases, web_dir=None):
    """Read and judge two source layers, writing nothing. printings: {book
    code: printings.tsv row}. aliases: game_id_aliases.json rows. Raises
    BadInput on an input it can't trust."""
    run = _Run(aon_dir, corpus_dir, printings, ledger, aliases)
    run.plan()
    run.judge(web_dir)
    run.held = run.withheld_ids()
    return run


def write_layers(run, out_dir, book_dir=None):
    """Write a planned run: a record on one side only is copied byte for
    byte; a pair is written at each of AoN's paths for it (a reprint can sit
    in two folders). A failed book's records are withheld: left out of
    out_dir and listed. Each reconciled book's report and record set go to
    book_dir/<book>/, failed or not, for review.
    Returns the report: rows, AoN links not carried over, failed books with
    their reasons, withheld paths and pairs whose file names differ.
    """
    for book in run.reconciled() if book_dir else ():
        _write(os.path.join(book_dir, book, books.REPORT), books.report_tuples(run.rows[book]))
        record_set = dict(sorted(run.record_sets[book].items()))
        _write(os.path.join(book_dir, book, books.RECORD_SET), record_set)
    for rel, data, src, gid in run.files:
        if gid not in run.held:
            _put(out_dir, rel, data, src)
    return {
        "rows": [r for book in sorted(run.rows) for r in run.rows[book]],
        "links_not_carried": run.dropped,
        "failed": dict(sorted(run.failed.items())),
        "withheld": sorted({rel for rel, _, _, gid in run.files if gid in run.held}),
        "renamed": run.renamed,
    }


def reconcile_layers(aon_dir, corpus_dir, out_dir, *, book_dir=None, **inputs):
    """plan_layers, then write_layers."""
    return write_layers(plan_layers(aon_dir, corpus_dir, **inputs), out_dir, book_dir)


def _put(out_dir, rel, data, src):
    path = os.path.join(out_dir, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if src:
        shutil.copyfile(src, path)
    else:
        _write(path, data, indent=2, sort_keys=True)


def _write(path, data, **kw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fp:
        json.dump(data, fp, **(kw or {"indent": 1, "ensure_ascii": False}))
