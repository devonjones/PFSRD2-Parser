"""templated_references.py on invented text (no book text): one fixture per shape."""

import json
import os

import jsonschema
import pytest

import pfsrd2.templated_references as tr
from pfsrd2.templated_references import (
    Index,
    _inner_base,
    _source,
    assert_not_creature_keys,
    book_blocks,
    book_encounters,
    book_prose,
    parse_citations,
    parse_count,
    printed_name,
    reference_game_id,
    sentence_key,
)

_SCHEMA = json.load(
    open(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "pfsrd2",
            "schema",
            "templated_creature_reference.schema.json",
        )
    )
)


def _creature(name, gid, aonid, book="Bestiary", page=999, edition="legacy", obj="Monsters"):
    return {
        "name": name,
        "game-id": gid,
        "aonid": aonid,
        "edition": edition,
        "game-obj": obj,
        "sources": [{"name": book, "page": page}],
        "stat_block": {"creature_type": {}},
    }


def _template(name, gid, aonid, edition):
    return {
        "name": name,
        "game-id": gid,
        "aonid": aonid,
        "edition": edition,
        "game-obj": "MonsterTemplates",
    }


_INDEX = Index(
    [
        _creature("Mire Lurker", "a" * 32, 9001),
        _creature("Bog Hag", "b" * 32, 9002, book="Monster Core", page=50, edition="remastered"),
    ],
    [
        _template("Elite", "e" * 32, 1, "legacy"),
        _template("Elite", "f" * 32, 22, "remastered"),
        _template("Zombie", "c" * 32, 30, "legacy"),
    ],
    [
        {"name": "Bestiary", "aonid": 1},
        {"name": "Monster Core", "aonid": 2},
        {"name": "Battlecry!", "aonid": 3},
    ],
)
_CTX = {"book": "PZO99999", "source": "Battlecry!", "edition": "legacy", "printing": "First"}

_BLOCK = """<!-- page pdf=11 printed=10 -->
```statblock
ELITE ZOMBIE MIRE LURKERS (2) CREATURE 5
*Pathfinder Bestiary* 6, 999
**Initiative** Perception +12
```
"""


def _valid(record):
    jsonschema.Draft7Validator(_SCHEMA).validate(record)
    return record


def test_a_reference_block_with_two_adjustments_innermost_first():
    (ref,) = book_blocks("PZO99999", _BLOCK, _CTX, _INDEX)
    _valid(ref)
    assert ref["name"] == "Elite Zombie Mire Lurkers" and ref["count"] == 2
    assert ref["base"]["game-id"] == "a" * 32 and ref["base"]["edition"] == "legacy"
    assert [(a["name"], a["game-id"]) for a in ref["adjustments"]] == [
        ("Zombie", "c" * 32),
        ("Elite", "e" * 32),  # the reference's edition (legacy) is preferred
    ]
    assert ref["printed"] == {"level": 5, "initiative": 12}
    assert ref["cited_source"]["name"] == "Bestiary" and ref["cited_source"]["page"] == 999
    assert ref["shape"] == "reference_block"


def test_the_id_survives_an_anchor_shift_and_uses_only_stable_inputs():
    (before,) = book_blocks("PZO99999", _BLOCK, _CTX, _INDEX)
    shifted = "## A new heading\n\nA paragraph corpus added.\n\n" + _BLOCK.replace(
        "```statblock", "```statblock\n", 1
    ).replace("```statblock\n\n", "```statblock\n")
    (after,) = book_blocks(
        "PZO99999", "```statblock\nX CREATURE 1\n**AC** 10\n```\n" + shifted, _CTX, _INDEX
    )
    assert after["corpus"]["location"] != before["corpus"]["location"]
    assert (
        after["game-id"]
        == before["game-id"]
        == reference_game_id("PZO99999", 10, "Elite Zombie Mire Lurkers", 1)
    )


def test_an_unresolved_base_is_kept_and_marked():
    md = "<!-- page pdf=11 printed=10 -->\n```statblock\nSWAMP THING CREATURE 3\n*Pathfinder Bestiary* 999\n```\n"
    (ref,) = book_blocks("PZO99999", md, _CTX, _INDEX)
    _valid(ref)
    assert ref["base"] == {"name": "Swamp Thing", "unresolved": True}


_PROSE = "<!-- page pdf=21 printed=20 -->\nUse an elite bog hag (*Monster Core* 50) as statistics for Old Mag.\n"
_SENTENCE = "Use an elite bog hag (*Monster Core* 50) as statistics for Old Mag."
_LEDGER = [
    {
        "book": "PZO99999",
        "sentence": sentence_key(_SENTENCE),
        "verdict": "reference",
        "refs": [
            {"name": "Old Mag", "phrase": "elite bog hag", "citations": "(*Monster Core* 50)"}
        ],
    }
]


def test_a_classified_prose_sentence_becomes_a_reference():
    (ref,) = book_prose("PZO99999", _PROSE, _CTX, _LEDGER, _INDEX)
    _valid(ref)
    assert ref["shape"] == "use_statistics_prose" and ref["name"] == "Old Mag"
    assert ref["base"]["game-id"] == "b" * 32
    assert [a["name"] for a in ref["adjustments"]] == ["Elite"]


def test_an_unclassified_prose_sentence_fails():
    with pytest.raises(AssertionError, match="unclassified prose sentence"):
        book_prose("PZO99999", _PROSE, _CTX, [], _INDEX)


def test_a_ledger_sentence_no_longer_printed_fails():
    with pytest.raises(AssertionError, match="no longer in the book"):
        book_prose("PZO99999", "Nothing here.\n", _CTX, _LEDGER, _INDEX)


_THREAT = (
    "<!-- page pdf=31 printed=30 -->\n"
    "**Threat** Low (60 XP) **PC Troops** 2 mire lurkers (40 XP each) "
    "**Enemy Commanders** elite bog hag MC (30 XP)\n"
)


def test_an_encounter_line_lists_its_references():
    refs = book_encounters("PZO99999", _THREAT, _CTX, _INDEX)
    for ref in refs:
        _valid(ref)
    lurkers, hag = refs
    assert lurkers["name"] == "mire lurkers"  # printed lower case, kept
    # untagged and not in the citing book, but one record anywhere has the name
    assert lurkers["count"] == 2 and lurkers["base"]["inferred"]
    assert lurkers["base"]["game-id"] == "a" * 32
    assert hag["base"]["game-id"] == "b" * 32 and [a["name"] for a in hag["adjustments"]] == [
        "Elite"
    ]


def test_an_unparseable_encounter_entry_fails():
    with pytest.raises(AssertionError, match="unparsed encounter entry"):
        book_encounters(
            "PZO99999",
            "<!-- page pdf=1 printed=1 -->\n**Threat** Low (60 XP) **PC Troops** ???\n",
            _CTX,
            _INDEX,
        )


def test_a_reference_id_in_the_alias_file_fails():
    (ref,) = book_blocks("PZO99999", _BLOCK, _CTX, _INDEX)
    with pytest.raises(AssertionError, match="reference game-ids in game_id_aliases"):
        assert_not_creature_keys(
            [ref], [{"alias": ref["game-id"], "game-id": "x", "reason": "aon_typo"}]
        )


def test_a_capitalised_name_keeps_its_joining_words_lower_case():
    assert printed_name("FA AND KUEN") == "Fa and Kuen"
    assert printed_name("LURKER IN THE  MIRE") == "Lurker in the Mire"
    assert printed_name("apprentice\u00a0magician clique") == "apprentice magician clique"
    md = _BLOCK.replace("ELITE ZOMBIE MIRE LURKERS (2)", "LORD OF THE MIRE LURKERS (2)")
    (ref,) = book_blocks("PZO99999", md, _CTX, _INDEX)
    assert ref["name"] == "Lord of the Mire Lurkers"


def test_printed_counts():
    assert parse_count("3") == (3, None)
    assert parse_count("6, 8, OR 12") == (None, [6, 8, 12])
    assert parse_count("2–4") == (None, [2, 3, 4])
    assert parse_count("5 or 6") == (None, [5, 6])
    for bad in (
        "a few",
        "1,000",
        "2-4-6",
        "12-",
        "OR 5",
        "5 OR",
        ", 3",
        "3–1",
        "2 OR 4 OR 6",
        "\uff11\uff12",
    ):
        with pytest.raises(AssertionError, match="unparsed count"):
            parse_count(bad)


def test_count_and_count_options_are_exclusive_in_the_schema():
    (ref,) = book_blocks("PZO99999", _BLOCK.replace("(2)", "(6, 8, OR 12)"), _CTX, _INDEX)
    assert ref["count_options"] == [6, 8, 12] and "count" not in _valid(ref)
    (ref,) = book_blocks("PZO99999", _BLOCK.replace("(2)", "(2–4)"), _CTX, _INDEX)
    assert _valid(ref)["count_options"] == [2, 3, 4]
    with pytest.raises(jsonschema.ValidationError):
        _valid(dict(ref, count=2))


def test_an_unruled_word_that_is_not_description_fails():
    # a descriptor with a template word, citing another book: not silently dropped
    md = _BLOCK.replace(
        "*Pathfinder Bestiary* 6, 999", "Spectral mire lurker (*Pathfinder Bestiary* 999)"
    )
    with pytest.raises(AssertionError, match="neither description nor adjustment"):
        book_blocks("PZO99999", md, _CTX, _INDEX)
    md = _BLOCK.replace(
        "*Pathfinder Bestiary* 6, 999", "Male mire lurker (*Pathfinder Bestiary* 999)"
    )
    (ref,) = book_blocks("PZO99999", md, _CTX, _INDEX)
    assert ref["adjustments"] == [] and ref["base"]["game-id"] == "a" * 32


def test_a_printed_change_after_a_semicolon_stays_in_cited_label():
    md = _BLOCK.replace(
        "*Pathfinder Bestiary* 6, 999", "*Pathfinder Bestiary* 999; replace Bite with Claw"
    )
    (ref,) = book_blocks("PZO99999", md, _CTX, _INDEX)
    assert ref["cited_label"] == "*Pathfinder Bestiary* 999; replace Bite with Claw"
    assert ref["cited_source"]["page"] == 999


def test_an_ambiguous_name_stays_unresolved():
    index = Index(
        [
            _creature("Mire Lurker", "a" * 32, 9001),
            _creature("Mire Lurker", "d" * 32, 9003, book="Monster Core"),
        ],
        [],
        _INDEX.sources.values(),
    )
    (ref,) = book_encounters("PZO99999", _THREAT.split("**Enemy")[0] + "\n", _CTX, index)
    assert ref["base"] == {"name": "mire lurkers", "unresolved": True}


def test_a_possessive_in_a_header_names_an_owner_not_an_adjustment():
    md = _BLOCK.replace("ELITE ZOMBIE MIRE LURKERS (2)", "VERDANT’S MIRE LURKER").replace(
        "*Pathfinder Bestiary* 6, 999", "*Pathfinder Bestiary* 999"
    )
    (ref,) = book_blocks("PZO99999", md, _CTX, _INDEX)
    assert ref["adjustments"] == [] and ref["base"]["game-id"] == "a" * 32


# ------------------------------------------------- pfsrd2-1yr: AV1/AV2 bases


def _with_family(rec, family):
    rec["stat_block"]["creature_type"]["family"] = {"name": family}
    return rec


_B2 = [
    _creature("Dream Spider", "1" * 32, 9101, book="Bestiary 2", page=249),
    _creature("Giant Maggot", "2" * 32, 9102, book="Bestiary 2", page=120),
    _creature("Giant Fly", "3" * 32, 9103, book="Bestiary 2", page=120),
    _with_family(_creature("Evangelist", "4" * 32, 9104, book="Bestiary 2", page=282), "Velstrac"),
    _creature("Zebub", "5" * 32, 9105, book="Bestiary 2", page=72),
    _creature("Wolf", "0" * 32, 9100, book="Bestiary", page=334),
    _creature("Violet Fungus", "6" * 32, 9106, book="Bestiary 2", page=286),
    _creature("Erinys", "7" * 32, 9107, book="Bestiary", page=89),
    _creature("Decoy", "8" * 32, 9108, book="Bestiary", page=249),
]


_B2_INDEX = Index(
    _B2,
    [_template("Weak", "9" * 32, 2, "legacy")],
    [*_INDEX.sources.values(), {"name": "Bestiary 2", "aonid": 4}],
)


def _block(header, cite):
    return f"<!-- page pdf=11 printed=10 -->\n```statblock\n{header}\n{cite}\n**Initiative** Perception +1\n```\n"


def _base(header, cite, index=_B2_INDEX):
    (ref,) = book_blocks("PZO99999", _block(header, cite), _CTX, index)
    return ref["base"].get("game-id"), [a["name"] for a in ref["adjustments"]]


def test_a_volume_number_printed_after_the_italics_is_part_of_the_label():
    # AV1 Dream Spiders: Bestiary 2 page 249, not Bestiary pages 2 and 249
    assert parse_citations("*Pathfinder Bestiary* 2 249") == [("Pathfinder Bestiary 2", [249])]
    assert _base("DREAM SPIDERS (2) CREATURE 0", "*Pathfinder Bestiary* 2 249") == ("1" * 32, [])


def test_a_number_after_the_italics_stays_a_page_unless_it_names_a_book():
    assert parse_citations("*Pathfinder Bestiary* 6, 340") == [("Pathfinder Bestiary", [6, 340])]
    assert parse_citations("*Pathfinder Bestiary* 2, 249") == [("Pathfinder Bestiary", [2, 249])]
    assert parse_citations("*Pathfinder Core Rulebook* 2 249") == [
        ("Pathfinder Core Rulebook", [2, 249])
    ]


def test_a_registry_error_is_not_read_as_not_a_book(monkeypatch):
    # only an unknown label is "not a book"; a label mapped to an unregistered name fails
    def broken(label):
        raise AssertionError(f"Unregistered source name {label!r}")

    monkeypatch.setattr(tr, "find_source_name_for_label", broken)
    with pytest.raises(AssertionError, match="Unregistered"):
        parse_citations("*Pathfinder Bestiary* 2 249")


def test_italics_opened_before_the_parenthesis_still_cite_the_book():
    # AV1 Mudlicker Maggot: "Giant maggot *(Pathfinder Bestiary 2* 120)"
    assert _base("MUDLICKER MAGGOT CREATURE 0", "Giant maggot *(Pathfinder Bestiary 2* 120)") == (
        "2" * 32,
        [],
    )


def test_a_base_printed_inside_its_descriptor_resolves_on_the_cited_page():
    # AV1 Vaulgrist / AV2 Cratonys: "Female evangelist velstrac" is Evangelist
    cite = "Female evangelist velstrac (*Pathfinder Bestiary 2* 282)"
    assert _base("VAULGRIST CREATURE 6", cite) == ("4" * 32, [])
    (ref,) = book_blocks("PZO99999", _block("VAULGRIST CREATURE 6", cite), _CTX, _B2_INDEX)
    assert "inferred" not in ref["base"]  # found on the cited page, not guessed


def test_a_ruled_role_word_may_follow_the_base():
    # AV2 Azvalvigander: "Female zebub quartermaster" is Zebub
    cite = "Female zebub quartermaster (*Pathfinder Bestiary 2* 72)"
    assert _base("AZVALVIGANDER CREATURE 3", cite) == ("5" * 32, [])


def test_words_before_an_inner_base_are_still_adjustments():
    cite = "Weak female zebub quartermaster (*Pathfinder Bestiary 2* 72)"
    assert _base("AZVALVIGANDER CREATURE 3", cite) == ("5" * 32, ["Weak"])


def test_the_longest_name_inside_a_descriptor_wins():
    fire = _with_family(
        _creature("Fire Evangelist", "f" * 32, 9112, book="Bestiary 2", page=282), "Velstrac"
    )
    index = Index([*_B2, fire], [], _B2_INDEX.sources.values())
    cite = "Female fire evangelist velstrac (*Pathfinder Bestiary 2* 282)"
    assert _base("VAULGRIST CREATURE 6", cite, index) == ("f" * 32, [])


def test_one_record_listed_twice_is_no_tie():
    evangelist = _B2[3]  # a copy: the same record twice, not the same object (keyed on game-id)
    found = _inner_base(
        "Female evangelist velstrac", [evangelist, dict(evangelist)], "Bestiary 2", 282
    )
    assert found == (evangelist, ["Female"])


def test_an_unruled_word_after_the_base_leaves_it_unresolved():
    # "wolf lord" may be another creature, so it is not read as Wolf
    (ref,) = book_blocks(
        "PZO99999",
        _block("ASH HOUND CREATURE 3", "Male wolf lord (*Pathfinder Bestiary* 334)"),
        _CTX,
        _B2_INDEX,
    )
    assert ref["base"].get("unresolved")


def test_two_records_named_inside_a_descriptor_fail():
    twin = _with_family(
        _creature("Evangelist", "e" * 31 + "1", 9111, book="Bestiary 2", page=283), "Velstrac"
    )
    index = Index([*_B2, twin], [], _B2_INDEX.sources.values())
    cite = "Female evangelist velstrac (*Pathfinder Bestiary 2* 282)"
    with pytest.raises(AssertionError, match="equally near"):
        _base("VAULGRIST CREATURE 6", cite, index)


def test_a_name_inside_a_descriptor_needs_a_cited_page():
    # the inner match is grounded by the cite: with no page it is not tried
    # the citing book holds the Evangelist, so only the missing page stops it
    index = Index(_B2, [], [*_INDEX.sources.values(), {"name": "Bestiary 2", "aonid": 4}])
    ref = book_blocks(
        "PZO99999",
        _block("VAULGRIST CREATURE 6", "Female evangelist velstrac (see sidebar)"),
        {**_CTX, "source": "Bestiary 2"},
        index,
    )
    assert ref[0]["base"].get("unresolved")


def test_irregular_plurals_name_their_base():
    # AV2 Erinyes (Erinys), AV1 Weak Violet Fungi (Violet Fungus)
    assert _base("ERINYES (2) CREATURE 8", "*Pathfinder Bestiary* 89") == ("7" * 32, [])
    assert _base("WEAK VIOLET FUNGI (2) CREATURE 2", "*Pathfinder Bestiary 2* 6, 286") == (
        "6" * 32,
        ["Weak"],
    )


def test_a_citation_links_an_aon_source_by_aonid_and_a_corpus_source_without():
    aon = {"name": "Bestiary", "aonid": 7}
    book = {"name": "PFS 9-99", "corpus": {"book": "PZOPFS9999"}}
    index = Index([], [], [aon, book])
    assert _source("Bestiary", 3, index)["link"]["aonid"] == 7
    assert "aonid" not in _source("PFS 9-99", 3, index)["link"]  # cuy3
    with pytest.raises(KeyError):  # neither AoN's nor the corpus's
        _source("Odd", 3, Index([], [], [{"name": "Odd"}]))
