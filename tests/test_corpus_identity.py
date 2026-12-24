"""Corpus creature identity: game-id matches AoN's record whatever the input (48e)."""

import collections

import pytest

from pfsrd2.corpus_creatures import (
    identity_name,
    identity_pass,
    ledger_identity_aliases,
    load_ledger,
)
from pfsrd2.corpus_markdown import titlecase
from universal.universal import game_id_pass


@pytest.mark.parametrize(
    "printed, expected",
    [
        ("WILL-O’-WISP", "Will-O’-Wisp"),
        ("DENIZEN OF LENG", "Denizen Of Leng"),  # no particle rule: AoN is 50/50
        ("YAMAH (SPELLDRINKER AZATA)", "Yamah (Spelldrinker Azata)"),
        ("GOBLIN  WAR CHANTER", "Goblin War Chanter"),
    ],
)
def test_titlecase(printed, expected):
    assert titlecase(printed) == expected


def test_identity_rules_straighten_apostrophes_and_drop_parentheticals():
    counts = collections.Counter()
    assert identity_name("D’ziriak", counts) == "D'ziriak"
    assert identity_name("Yamah (Spelldrinker Azata)", counts) == "Yamah"
    assert identity_name("Goblin Warrior", counts) == "Goblin Warrior"
    assert counts == {"identity-straight-apostrophe": 1, "identity-drop-parenthetical": 1}


def test_identity_keeps_a_folded_subtier():
    counts = collections.Counter()
    assert identity_name("Phoenix Runes (Subtier 1–2)", counts) == "Phoenix Runes (Subtier 1–2)"
    assert counts == {}


def _aon_id(name, source, page):
    probe = {"name": name, "sources": [{"name": source, "page": page}]}
    game_id_pass(probe)
    return probe["game-id"]


def _corpus(name, page):
    return {"name": name, "sources": [{"name": "Bestiary", "page": page}]}


def test_ledger_aliases_give_the_aon_identity_and_keep_the_printed_record():
    aliases = ledger_identity_aliases(load_ledger(), "PZO2102")
    counts = collections.Counter()
    spawn = _corpus("Vampire Spawn Rogue", 320)
    identity_pass(spawn, aliases, counts)
    assert spawn["game-id"] == _aon_id("Vampire Spawn", "Bestiary", 320)
    assert spawn["name"] == "Vampire Spawn Rogue"
    veiled = _corpus("Veiled Master", 15)
    identity_pass(veiled, aliases, counts)
    assert veiled["game-id"] == _aon_id("Veiled Master", "Bestiary", 14)
    assert veiled["sources"][0]["page"] == 15
    assert counts["pzo2102-vampire-spawn-rogue-identity"] == 1


def test_no_alias_hashes_the_printed_identity():
    struct = _corpus("Goblin Warrior", 184)
    identity_pass(struct, {}, collections.Counter())
    assert struct["game-id"] == _aon_id("Goblin Warrior", "Bestiary", 184)


# aon_title: AoN titles the creature differently (an encounter-group plural)
# and its first source is another book, so no identity.name alias reaches it.
# combined_block: one printed block is several AoN records, so no alias fits.
_UNMATCHED_REASONS = {
    "aon_typo",
    "corpus_extraction",
    "reprint_override",
    "aon_title",
    "not_on_aon",
    "combined_block",
}
_NO_AON = {"not_on_aon", "combined_block"}


def test_every_identity_alias_is_well_formed_and_unique():
    entries = [e for e in load_ledger()["entries"] if e["field"].startswith("identity.")]
    keys = [(e["book"], e["creature"], e["field"]) for e in entries]
    assert len(keys) == len(set(keys))
    for e in entries:
        assert e["evidence"]
        if e["field"] == "identity.unmatched":
            # target aonid, None only when the creature has no AoN page
            assert e["reason"] in _UNMATCHED_REASONS
            assert (e["aon"] is None) == (e["reason"] in _NO_AON)
            continue
        assert e["field"] in ("identity.name", "identity.page") and e["aon"]
        if e["field"] == "identity.page":
            assert int(e["aon"]) != int(e["printed"])


def test_book_meta_cites_the_registered_aon_source_not_the_pzo_code(tmp_path):
    # sources[0].name comes from pfsrd2-data/sources via printings.tsv, so it
    # is AoN's registered book name; the PZO code goes in corpus.book only.
    from pfsrd2.corpus_creatures import book_meta
    from universal.universal import canonical_source_name

    (tmp_path / "printings.tsv").write_text(
        "code\tbook_edition\tprinting\taon_source\nPZO2102\tlegacy\tunknown\tbestiary\n"
    )
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "bestiary.json").write_text('{"name": "Bestiary", "aonid": 2}')
    meta = book_meta("PZO2102", tmp_path, tmp_path)
    assert meta["source"] == "Bestiary" and meta["source_aonid"] == 2
    assert canonical_source_name(meta["source"]) == "Bestiary"
    assert "PZO" not in meta["source"]
