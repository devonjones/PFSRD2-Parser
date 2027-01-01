"""char_replace names every record's file, the corpus writer's too (PFSRD2-Parser-569z)."""

import pytest

from universal.files import char_replace


@pytest.mark.parametrize(
    "name, stem",
    [
        # the bead's three cases: corpus and AoN now agree
        ("Jack-o'-Lantern", "jack-o-lantern"),
        ("Angazhan's Rake Trap", "angazhans_rake_trap"),
        ("Phoenix Runes (Subtier 3\u20134)", "phoenix_runes_subtier_3-4"),
        # an em dash and an ASCII hyphen keep the break too
        ("Foo (Subtier 1\u20142)", "foo_subtier_1-2"),
        ("PFS Scenario #1-03: Escaping the Grave", "pfs_scenario_1-03_escaping_the_grave"),
    ],
)
def test_names(name, stem):
    assert char_replace(name) == stem


def test_a_range_never_reads_as_one_number():
    assert char_replace("X (Subtier 1\u20132)") != char_replace("X (Subtier 12)")
