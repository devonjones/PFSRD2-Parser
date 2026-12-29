"""Give a finished data tree the licences of a reparse, and change nothing else (vzq2).

A reparse of a book's pages brings every unpublished change on main with it; the
licence alone can't be rebuilt from a finished record, as license_consolidation_pass
folded its nested records' licences in. So the pages are reparsed into a scratch
tree, and only each record's `license` is carried over.
"""

import json
import os

# The 54 Treasure Vault / Dark Archive records that are ORC though their first
# source is the OGL printing: 52 kel2 leftovers (each has a twin under
# treasure_vault_remastered/) and AoN's 2 remastered Dark Archive pages. Their fix
# is its own change; until then a relicense leaves them as they are.
KEPT = frozenset(
    {
        "diseases/treasure_vault/blightburn_sickness.json",
        "feats/treasure_vault/bear_empathy.json",
        "feats/treasure_vault/bear_hug.json",
        "feats/treasure_vault/call_ursine_ally.json",
        "feats/treasure_vault/expert_snowcasting.json",
        "feats/treasure_vault/fearsome_fangs.json",
        "feats/treasure_vault/first_frost.json",
        "feats/treasure_vault/frozen_breadth.json",
        "feats/treasure_vault/great_bear.json",
        "feats/treasure_vault/greater_snow_step.json",
        "feats/treasure_vault/icy_apotheosis.json",
        "feats/treasure_vault/immortal_bear.json",
        "feats/treasure_vault/legendary_tattoo_artist.json",
        "feats/treasure_vault/master_snowcasting.json",
        "feats/treasure_vault/mighty_bear.json",
        "feats/treasure_vault/quick_setup.json",
        "feats/treasure_vault/senses_of_the_bear.json",
        "feats/treasure_vault/snowcaster.json",
        "feats/treasure_vault/snowstep.json",
        "feats/treasure_vault/tattoo_artist.json",
        "feats/treasure_vault/terrible_transformation.json",
        "feats/treasure_vault/ursine_avenger_form.json",
        "feats/treasure_vault/winters_embrace.json",
        "feats/treasure_vault/winters_kiss.json",
        "hazards/dark_archive/thalassophobia_pool.json",
        "monsters/dark_archive/verdure_s_moonflower.json",
        "traits/treasure_vault/adjusted.json",
        "traits/treasure_vault/barding.json",
        "traits/treasure_vault/brace.json",
        "traits/treasure_vault/coda.json",
        "traits/treasure_vault/combination.json",
        "traits/treasure_vault/critical_fusion.json",
        "traits/treasure_vault/deflecting.json",
        "traits/treasure_vault/entrench.json",
        "traits/treasure_vault/foldaway.json",
        "traits/treasure_vault/harnessed.json",
        "traits/treasure_vault/hefty.json",
        "traits/treasure_vault/hindering.json",
        "traits/treasure_vault/injection.json",
        "traits/treasure_vault/inscribed.json",
        "traits/treasure_vault/integrated.json",
        "traits/treasure_vault/laminar.json",
        "traits/treasure_vault/launching.json",
        "traits/treasure_vault/lozenge.json",
        "traits/treasure_vault/missive.json",
        "traits/treasure_vault/ponderous.json",
        "traits/treasure_vault/processed.json",
        "traits/treasure_vault/recovery.json",
        "traits/treasure_vault/relic.json",
        "traits/treasure_vault/repeating.json",
        "traits/treasure_vault/shield_throw.json",
        "traits/treasure_vault/spellgun.json",
        "traits/treasure_vault/training.json",
        "traits/treasure_vault/vehicular.json",
    }
)


def relicense(data_dir, reparse_dir, paths, write=False):
    """{path: (old kind, new kind)} for each of `paths` (relative to both trees)
    whose licence the reparse changes. Writes them only with `write`."""
    changed = {}
    for path in paths:
        if path in KEPT:
            continue
        with open(os.path.join(data_dir, path), encoding="utf-8") as f:
            record = json.load(f)
        with open(os.path.join(reparse_dir, path), encoding="utf-8") as f:
            license = json.load(f)["license"]
        if record["license"] == license:
            continue
        changed[path] = (record["license"]["license"], license["license"])
        if write:
            record["license"] = license
            with open(os.path.join(data_dir, path), "w", encoding="utf-8") as f:
                json.dump(record, f, indent=2, sort_keys=True)
    return changed
