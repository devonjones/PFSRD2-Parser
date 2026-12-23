"""A family's thumbnail becomes its image whatever the file type (PFSRD2-Parser-dl58)."""

import pytest

from pfsrd2.monster_family import _extract_image


@pytest.mark.parametrize("filename", ["Anadi.png", "Rime_Dragon.webp"])
def test_the_thumbnail_link_becomes_the_image(filename):
    details = [
        {
            "name": "<a href='MonsterFamilies.aspx?ID=1'>Rime Dragon</a>",
            "text": f'<a href="Images\\Monsters\\{filename}"></a>Cold <a href="Rules.aspx?ID=1">x</a>',
        }
    ]
    assert _extract_image(details) == {
        "type": "image",
        "name": "Rime Dragon",
        "game-obj": "MonsterFamilies",
        "image": filename,
    }
    assert details[0]["text"] == 'Cold <a href="Rules.aspx?ID=1">x</a>'


@pytest.mark.parametrize("href", ["Monsters.aspx?ID=1", "Images\\Treasure\\Wayfinder.webp"])
def test_any_other_link_is_left_alone(href):
    text = f'<a href="{href}">x</a>'
    details = [{"name": "Rime Dragon", "text": text}]
    assert _extract_image(details) is None
    assert details[0]["text"] == text
