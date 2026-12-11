"""Every pool ability of a template or family is added, consumed, or exempt.

pfsrd2-api adds a template's whole ability pool implicitly only when the
template has no changes array. Once it has one, a pool ability no effect
references is skipped with only an "unconsumed ability" warning. This check
makes that drop loud: each ability must be named by an effect's source or
`names`, or listed in overrides/unadded_pool_abilities.json with its reason.
"""

import json
import os
import re

_EXEMPTIONS = os.path.join(
    os.path.dirname(__file__), "..", "..", "overrides", "unadded_pool_abilities.json"
)

# The source forms the encodings use. Anything else fails, so a new form is
# taught here rather than silently treated as covering nothing.
_BLANKET = {"$.changes[*].abilities": "changes", "$.abilities": "pool"}
_SECTION = re.compile(r"^\$\.sections\[\?\(@\.name=='.+'\)\]\.abilities$")
_NAMED = re.compile(r"^\$\.(changes\[\*\]\.abilities|abilities)\[\?\(@\.name=='(.+)'\)\]$")


def load_exemptions():
    with open(_EXEMPTIONS) as fp:
        entries = json.load(fp)["exemptions"]
    return {(e["source_type"], e["source_name"], e["ability"]): e["reason"] for e in entries}


def _effects(node):
    """Every effect, including those inside select options."""
    if isinstance(node, dict):
        if "operation" in node:
            yield node
        for value in node.values():
            yield from _effects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _effects(value)


def unreferenced_pool_abilities(obj):
    """Names of pool abilities no effect references, for a template/family object."""
    changes = obj.get("changes")
    if changes is None:
        return []  # no changes array: the engine adds the whole pool
    in_changes = [a["name"] for c in changes for a in c.get("abilities") or []]
    in_pool = [a["name"] for a in obj.get("abilities") or []]
    covered = set()
    for effect in _effects([c.get("effects") for c in changes]):
        covered.update(effect.get("names") or [])
        source = effect.get("source")
        if source is None:
            continue
        if source in _BLANKET:
            covered.update(in_changes if _BLANKET[source] == "changes" else in_pool)
            continue
        if _SECTION.match(source):
            continue  # a family's named ability section, not the pool
        m = _NAMED.match(source)
        assert m, f"{obj.get('name')}: unknown ability source form {source!r}"
        covered.add(m[2])
    return [n for n in in_changes + in_pool if n not in covered]
