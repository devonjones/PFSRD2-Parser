"""Military Athletics and Herexen favored weapon (bd_521Studios-vazj)."""

from pfsrd2.enrichment.overrides import load_overrides

HEREXEN = (
    "<li>Swap out the herexen's weapon for the deity's favored weapon. If the weapon"
    " is simple, increase the damage die by one step; if it's two-handed, decrease"
    " the herexen's attack bonus with that weapon by 2.</li>"
)


def _entries(key, name, text_part):
    return [
        o
        for o in load_overrides("change_overrides.json", key=key)
        if o["source_name"] == name and text_part in o["change_text"]
    ]


def test_military_athletics_is_the_guerrilla_rule():
    (military,) = _entries("overrides", "Military", "Athletics")
    (guerrilla,) = _entries("overrides", "Guerrilla", "Athletics")
    assert military["source_type"] == "monster_family"
    assert military["change_text"] == (
        "<li>If the creature has the Athletics skill, reduce its modifier by 2.</li>"
    )
    assert military["enriched"] == guerrilla["enriched"]
    (effect,) = military["enriched"]["effects"]
    assert effect["value"] == -2


def test_herexen_weapon_swap_is_effectless_and_quarantined():
    (override,) = _entries("overrides", "Herexen", "favored weapon")
    (quarantine,) = _entries("quarantines", "Herexen", "favored weapon")
    assert override["change_text"] == quarantine["change_text"] == HEREXEN
    assert override["source_type"] == quarantine["source_type"] == "monster_family"
    assert override["enriched"]["effects"] == []
    assert quarantine["reason"].startswith("conditional_on_choice:")
