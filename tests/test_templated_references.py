"""templated_references.py on invented text (no book text): one fixture per shape."""

import json
import os

import jsonschema
import pytest

from pfsrd2.templated_references import (
    Index,
    assert_not_creature_keys,
    book_blocks,
    book_encounters,
    book_prose,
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
