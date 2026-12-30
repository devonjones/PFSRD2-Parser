"""The levels that make a nymph a nymph queen, as a pick.

Print gives the range, 6 to 10 levels, but no numbers. So each number rises by
what its column of the building tables rises between the two levels.
"""

from pfsrd2.enrichment.change_extractor import damage_adjustment_item
from pfsrd2.enrichment.level_scaling import level_conditional
from pfsrd2.family_effects import HP, LEVEL, OFFENSE, Pick, add_item, adjust, by_level

# The ordinary nymphs in print
_LOWEST, _HIGHEST = 1, 9

# Gamemastery Guide p. 60-66 and GM Core p. 115-121, for levels 1 to 19: the moderate column, but
# the low one for Hit Points, because the moderate one gives most queens more than print does.
# Hit Points are the middle of the printed range, damage is the printed average.
_AC = (15, 17, 18, 20, 21, 23, 24, 26, 27, 29, 30, 32, 33, 35, 36, 38, 39, 41, 42)
_SAVE = (7, 8, 9, 11, 12, 14, 15, 16, 18, 19, 21, 22, 23, 25, 26, 28, 29, 30, 32)
_PERCEPTION = _SAVE
_SKILL = (6, 7, 9, 10, 12, 13, 15, 16, 18, 19, 21, 22, 24, 25, 27, 28, 30, 31, 33)
_HIT_POINTS = (
    *(15, 23, 34, 45, 56, 71, 86, 101, 116, 131),
    *(146, 161, 176, 191, 206, 221, 236, 251, 266),
)
_ATTACK = (7, 9, 10, 12, 13, 15, 16, 18, 19, 21, 22, 24, 25, 27, 28, 30, 31, 33, 34)
_DAMAGE = (5, 8, 10, 12, 13, 15, 17, 18, 20, 22, 23, 25, 27, 28, 30, 31, 32, 33, 35)
_DC = (14, 15, 17, 18, 19, 21, 22, 23, 25, 26, 27, 29, 30, 31, 33, 34, 35, 37, 38)

_ADJUSTED = (
    ("$.defense.ac.value", _AC),
    (f"{HP}.hp", _HIT_POINTS),
    ("$.defense.saves.fort.value", _SAVE),
    ("$.defense.saves.ref.value", _SAVE),
    ("$.defense.saves.will.value", _SAVE),
    ("$.senses.perception.value", _PERCEPTION),
    ("$.statistics.skills[*].value", _SKILL),
    (f"{OFFENSE}[*].attack.bonus.bonuses", _ATTACK),
    (f"{OFFENSE}[*].spells.spell_attack", _DC),
    (f"{OFFENSE}[*].spells.saving_throw.dc", _DC),
    (f"{OFFENSE}[*].ability.saving_throw[*].dc", _DC),
    ("$.defense.automatic_abilities[*].saving_throw[*].dc", _DC),
    ("$.defense.reactive_abilities[*].saving_throw[*].dc", _DC),
)


def _rise(column, levels):
    """starting level -> what `column` rises in that many levels; None for one not in print."""

    def rise(level):
        if not _LOWEST <= level <= _HIGHEST:
            return None
        return column[level + levels - 1] - column[level - 1]

    return rise


def _queen(_struct, name):
    levels = int(name.split()[0])
    effects = []
    for target, column in _ADJUSTED:
        effects += by_level(lambda rise, target=target: adjust(target, rise), _rise(column, levels))
    effects += by_level(
        lambda rise: add_item(
            f"{OFFENSE}[*].attack.damage", damage_adjustment_item(rise, notes="Nymph Queen")
        ),
        _rise(_DAMAGE, levels),
    )
    # The level last, because every effect above reads it. It keeps to the table's levels as
    # they do: a creature with a new level and its old numbers would be wrong.
    raised = adjust(LEVEL, levels)
    raised["conditional"] = level_conditional(_LOWEST, _HIGHEST)
    return {"name": name, "effects": [*effects, raised]}


_LEVELS = (
    Pick(
        "A nymph queen is 6 to 10 levels higher than an ordinary nymph of the same type, with "
        "enhanced numerical statistics and improved Strikes to match.",
        ("+6 levels", "+7 levels", "+8 levels", "+9 levels", "+10 levels"),
        "For an ordinary nymph of level 1 to 9. The book gives the range of levels but no numbers, "
        "so the amounts are ours, from the game's tables for building creatures: AC, saves, "
        "Perception, skills, attacks, Strike damage and DCs each rise by what the moderate column "
        "rises between the two levels, and Hit Points by what the low column rises. A nymph with "
        "many Hit Points comes out well below its queen in print: at +10 levels the asterid has 40 "
        "fewer and the oceanid 100 fewer. Speeds, weaknesses, resistances, spells and the damage "
        "of other abilities stay as they are. Pick this before Elite or Weak, because it goes by "
        "the nymph's own level.",
        most=1,
        conditional=level_conditional(_LOWEST, _HIGHEST),
        option=_queen,
    ),
)
QUEEN_PICKS = {
    77: _LEVELS,  # Bestiary p. 246
    449: _LEVELS,  # Monster Core p. 244
}
_QUEEN = {"Change Shape", "Focus Beauty", "Inspiration", "Tied to the Land"}
# What every queen has
QUEEN_NOT_OFFERED = {
    77: _QUEEN | {"Nymph’s Beauty"},
    449: _QUEEN | {"Nymph's Beauty"},
}
