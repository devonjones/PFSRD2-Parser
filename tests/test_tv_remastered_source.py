"""A remastered page citing Treasure Vault cites the remastered printing.

AoN's source 191 is now Treasure Vault (Remastered), but its pages still cite
"Treasure Vault pg. N", so each parser renames the source on remastered pages
(source_edition_override_pass). PFSRD2-Parser-kel2: feats, armor groups and
diseases never called it, and kept the legacy book's name and game-id.
"""

import json
import os
from types import SimpleNamespace

import pytest

from pfsrd2.affliction import parse_affliction
from pfsrd2.feat import parse_feat
from pfsrd2.item_group import parse_item_group

_WEB = os.path.join(os.path.dirname(__file__), "..", "..", "pfsrd2-web", "2e.aonprd.com")


@pytest.mark.parametrize(
    "parse, page, subtype",
    [
        (parse_feat, "Feats/Feats.aspx.ID_4087.html", None),  # Senses of the Bear
        (parse_item_group, "ArmorGroups/ArmorGroups.aspx.ID_7.html", "armor_group"),  # Wood
        (parse_affliction, "Diseases/Diseases.aspx.ID_24.html", "disease"),  # Blightburn Sickness
    ],
)
def test_a_remastered_treasure_vault_page_cites_the_remastered_printing(
    tmp_path, parse, page, subtype
):
    path = os.path.join(_WEB, page)
    if not os.path.exists(path):
        pytest.skip(f"no pfsrd2-web checkout: {path}")
    options = SimpleNamespace(output=str(tmp_path), stdout=False, dryrun=False, skip_schema=False)
    options.subtype = subtype
    parse(path, options)
    (out,) = [os.path.join(d, f) for d, _, fs in os.walk(tmp_path) for f in fs]
    struct = json.load(open(out))
    assert struct["edition"] == "remastered"
    assert [s["name"] for s in struct["sources"]] == ["Treasure Vault (Remastered)"]
