"""How a corpus block finds the AoN record it prints (_present_twin)."""

from pfsrd2.corpus_creatures import _page_key, _present_twin, _singulars, twin_index
from pfsrd2.corpus_markdown import HEAD, entry_headings

_SRC = "Pathfinder #150: Broken Promises"


def _rec(gid, name, level, *sources):
    return {"game-id": gid, "name": name, "level": level, "sources": list(sources)}


def _twin(recs, header, page, heading=None, gid="none"):
    head = HEAD.match(header)
    name = _countless(head[1])
    key = _page_key(_SRC, page, name)
    by_id, present = twin_index(recs)
    return _present_twin(by_id, present, key, {"game-id": gid}, heading, lambda r: r["level"], head)


def _countless(name):
    return name.split(" (")[0].title()


_EMALIZA = _rec("e", "Emaliza Zandivar", 20, {"name": _SRC, "page": 86})


def test_the_entry_headings_page_finds_aons_record():
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87, ("EMALIZA ZANDIVAR", "86")) is (
        _EMALIZA
    )


def test_the_headings_case_does_not_matter():
    heading = ("Emaliza Zandivar", "86")
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87, heading) is _EMALIZA


def test_an_unrelated_heading_on_the_previous_page_finds_nothing():
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87, ("RINNARV", "86")) is None
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87) is None


def test_the_same_name_at_another_level_fails():
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 86) is _EMALIZA
    error = _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 18", 86)
    assert error == "matches AoN e (Emaliza Zandivar) at level 20, printed 18"


def test_a_game_id_match_checks_the_level_too():
    error = _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 18", 99, gid="e")
    assert error.startswith("matches AoN e ")
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 99, gid="e") is _EMALIZA


def test_the_game_id_wins_over_the_page_key():
    other = _rec("f", "Emaliza Zandivar", 20, {"name": "Monster Core 2", "page": 99})
    assert _twin([_EMALIZA, other], "EMALIZA ZANDIVAR CREATURE 20", 86, gid="f") is other


def test_every_printing_of_a_reprint_is_a_key():
    witchwyrd = _rec(
        "w", "Witchwyrd", 6, {"name": "Monster Core 2", "page": 355}, {"name": _SRC, "page": 90}
    )
    assert _twin([witchwyrd], "WITCHWYRD CREATURE 6", 90) is witchwyrd


def test_two_records_under_one_key_fail():
    twins = [_EMALIZA, _rec("f", "Emaliza Zandivar", 20, {"name": _SRC, "page": 86})]
    error = _twin(twins, "EMALIZA ZANDIVAR CREATURE 20", 86)
    assert error == "source, page and name match 2 AoN records: ['e', 'f']"


def test_two_records_on_the_blocks_and_the_headings_page_fail():
    other = _rec("f", "Emaliza Zandivar", 20, {"name": _SRC, "page": 87})
    heading = ("EMALIZA ZANDIVAR", "86")
    error = _twin([_EMALIZA, other], "EMALIZA ZANDIVAR CREATURE 20", 87, heading)
    assert error == "source, page and name match 2 AoN records: ['e', 'f']"


def test_two_records_for_two_singular_spellings_fail():
    recs = [_rec(g, n, 1, {"name": _SRC, "page": 41}) for g, n in (("a", "Axe"), ("b", "Ax"))]
    error = _twin(recs, "AXES (2) CREATURE 1", 41)
    assert error == "source, page and name match 2 AoN records: ['a', 'b']"


_ENFORCER = _rec("s", "Scarlet Triad Enforcer", 15, {"name": _SRC, "page": 41})


def test_a_counted_plural_finds_the_singular():
    assert _twin([_ENFORCER], "SCARLET TRIAD ENFORCERS (2) CREATURE 15", 41) is _ENFORCER


def test_every_singular_spelling_is_tried():
    zombie = _rec("z", "Plague Zombie", 1, {"name": _SRC, "page": 41})
    assert _singulars("plague zombies")[0] != "plague zombie"
    assert _twin([zombie], "PLAGUE ZOMBIES (2) CREATURE 1", 41) is zombie


def test_a_counted_plural_finds_the_singular_on_the_headings_page():
    enforcer = _rec("s", "Scarlet Triad Enforcer", 15, {"name": _SRC, "page": 40})
    heading = ("SCARLET TRIAD ENFORCERS", "40")
    assert _twin([enforcer], "SCARLET TRIAD ENFORCERS (2) CREATURE 15", 41, heading) is enforcer


def test_a_heading_on_an_unnumbered_page_is_no_key():
    # "printed=" with no number: nothing to look up, and no crash on int("")
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87, ("EMALIZA ZANDIVAR", "")) is None


def test_a_plural_without_a_count_stays_plural():
    assert _twin([_ENFORCER], "SCARLET TRIAD ENFORCERS CREATURE 15", 41) is None


def test_the_exact_name_wins_over_the_singular():
    plural = _rec("p", "Scarlet Triad Enforcers", 15, {"name": _SRC, "page": 41})
    assert _twin([_ENFORCER, plural], "SCARLET TRIAD ENFORCERS (2) CREATURE 15", 41) is plural


def test_singulars():
    assert _singulars("scarlet triad enforcers") == ["scarlet triad enforcer"]
    assert _singulars("harpies") == ["harpy", "harpi", "harpie"]
    assert _singulars("ooze") == []
    assert "weak violet fungus" in _singulars("weak violet fungi")  # as templated_references
    assert "erinys" in _singulars("erinyes")


def test_entry_headings_give_the_headings_page():
    md = (
        "<!-- page pdf=88 printed=86 -->\n# EMALIZA ZANDIVAR\n\nprose\n"
        "<!-- page pdf=89 printed=87 -->\n```statblock\nEMALIZA ZANDIVAR CREATURE 20\n```\n"
        "```statblock\nRINNARV CREATURE 18\n```\n"
    )
    assert entry_headings(md) == [("EMALIZA ZANDIVAR", "86"), ("EMALIZA ZANDIVAR", "86")]
    md += "# ULTHADAR \n\n## TACTICS\n\n```statblock\nULTHADAR CREATURE 19\n```\n"
    assert entry_headings(md)[1:] == [("EMALIZA ZANDIVAR", "86"), ("ULTHADAR", "87")]
    assert entry_headings("```statblock\nWOLF CREATURE 1\n```\n") == [None]
    # a heading before the first page mark has no page, so it is no key
    assert entry_headings("# WOLF\n```statblock\nWOLF CREATURE 1\n```\n") == [("WOLF", None)]
    assert _twin([_EMALIZA], "EMALIZA ZANDIVAR CREATURE 20", 87, ("EMALIZA ZANDIVAR", None)) is None
