"""A remastered page citing Treasure Vault cites the remastered printing.

AoN's source 191 is now Treasure Vault (Remastered), but its pages still cite
"Treasure Vault pg. N", so each parser renames the source on remastered pages
(source_edition_override_pass). PFSRD2-Parser-kel2: feats, armor groups and
diseases never called it, and kept the legacy book's name and game-id.
"""

import json
import os
from hashlib import md5
from types import SimpleNamespace

import pytest

from pfsrd2.affliction import parse_affliction
from pfsrd2.feat import parse_feat
from pfsrd2.item_group import parse_item_group

_WEB = os.path.join(os.path.dirname(__file__), "..", "..", "pfsrd2-web", "2e.aonprd.com")


@pytest.mark.parametrize(
    "parse, page, subtype",
    [
        (parse_feat, "Feats/Feats.aspx.ID_4087.html", None),
        (parse_item_group, "ArmorGroups/ArmorGroups.aspx.ID_7.html", "armor_group"),
        (parse_affliction, "Diseases/Diseases.aspx.ID_24.html", "disease"),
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
    with open(out) as f:
        struct = json.load(f)
    assert struct["edition"] == "remastered"
    (source,) = struct["sources"]
    assert source["name"] == "Treasure Vault (Remastered)"
    # The rename must come before the passes that read the name
    pre_id = f"Treasure Vault (Remastered): {source.get('page')}: {struct['name']}"
    assert struct["game-id"] == md5(pre_id.encode()).hexdigest()
    (licensed,) = struct["license"]["sections"][0]["sections"]
    assert licensed["name"] == "Treasure Vault (Remastered)"
