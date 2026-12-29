"""A label left in a family ability's text stops the parse (PFSRD2-Parser-dnzg).

AoN left the action icon of Furious Headbutt as an unfilled template tag. It
never closes, so the labels and both sidebars after it went into the text.
"""

import re

import pytest
from bs4 import BeautifulSoup

from pfsrd2.monster_family import _content_filter
from tests.test_monster_family_grants_pipeline import (  # noqa: F401 (no_model is a fixture)
    _GHOST,
    needs_site,
    no_model,
    parse_edited_page,
)

_TAG = "<action.types#2%%>"
_ICON = '<span class="action" title="Single Action">[one-action]</span>'


def _beheaded(html):
    """The page with its icon, whether or not the site beside the parser has it."""
    return re.sub(r"</action\.types#2%%>", "", html.replace(_TAG, _ICON))


@pytest.mark.parametrize("parser", ["html.parser", "lxml"])
def test_an_unfilled_template_tag_fails(parser):
    page = f'<div id="main"><h1>Beheaded</h1><b>Furious Headbutt</b> {_TAG} <b>Effect</b> It hits</div>'
    with pytest.raises(AssertionError, match=re.escape(f"template tag {_TAG}")):
        _content_filter(BeautifulSoup(page, parser))


@needs_site
def test_furious_headbutt_has_its_fields(tmp_path, monkeypatch):
    page = parse_edited_page(220, _beheaded, tmp_path, monkeypatch)
    section = page["sections"][1]
    (headbutt,) = [a for a in section["abilities"] if a["name"] == "Furious Headbutt"]
    assert headbutt["action_type"]["name"] == "One Action"
    assert headbutt["frequency"] == "once per round"
    assert headbutt["effect"].startswith("The beheaded makes a wild Strike")
    assert "text" not in headbutt
    assert [s["name"] for s in section["sections"]] == [
        "Monstrous Heads",
        "More Beheaded Abilities",
    ]


@needs_site
@pytest.mark.parametrize("label", ["Frequency", "<strong>Frequency</strong>"])
def test_a_label_in_a_family_abilitys_text_fails(label, tmp_path, monkeypatch):
    def plain(html):
        html, edits = re.subn(r"<b>\s*Frequency</b>", label, _beheaded(html))
        assert edits == 1
        return html

    message = r"^MonsterFamilies\.aspx\.ID_220\.html: 'Furious Headbutt' text opens on the label Frequency"
    with pytest.raises(AssertionError, match=message):
        parse_edited_page(220, plain, tmp_path, monkeypatch)
