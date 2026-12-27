"""Which traits stand for what a living creature was: its types, ancestry and kind.

Many families print "it also loses any traits that represented its life as a
living creature, such as human and humanoid". data/life_traits.json sorts every
trait a creature can have by that sentence. A trait goes in "life" if it says
what the creature was born or made as (Dragon, Elf, Troll, Demon). It goes in
"keep" if it says anything else: an element, a tradition, a home plane, a state
such as Amphibious or Werecreature, or a kind of undead.
"""

import functools

from pfsrd2.data import get_data


@functools.lru_cache(maxsize=1)
def _lists():
    lists = get_data("life_traits.json")
    life, keep = frozenset(lists["life"]), frozenset(lists["keep"])
    assert not life & keep, f"in both lists of life_traits.json: {sorted(life & keep)}"
    return life, keep


def life_traits():
    return _lists()[0]


def assert_sorted_trait(name):
    """Fail on a creature's trait that life_traits.json does not have yet."""
    life, keep = _lists()
    assert name in life or name in keep, (
        f"New trait {name!r}: add it to data/life_traits.json, so that a ghoul or a lich made "
        'from a creature with it is right. "life" if it is what the creature was born or made '
        'as (Dragon, Elf, Troll), "keep" if it is anything else (Fire, Amphibious, Ghost).'
    )
