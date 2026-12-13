"""Build ability identities from parsed creature JSON (PFSRD2-Parser-xr73, stage 0).

Reads pfsrd2-data (creatures, NPCs, monster families) read-only and the judge
verdicts committed in pfsrd2/data/identity_verdicts.json; never calls an LLM.
Canonical-text rules (Devon, 2026-12-12):

R1  An ability a monster family defines takes the family text as its canonical
    prose, edition-matched (legacy and remastered family copies are one identity).
R2  Each creature usage keeps its own stat-block text (usage raw_json).
R3  A parameter-only or empty stat-block form ('DC 34') never founds an identity:
    it joins its family's identity, else it is placed as R6 places a name.
R4  With no family (and no UMA), canonical prose is the newest remastered
    instance: the highest AoN id wins, as with reprints.
R5  A creature's ability joins its family's ability of the same name through the
    creature's family link, without similarity scoring. Scoring and the judge
    only decide same-name abilities across unrelated creatures (and R7 families).
R6  An ability with no text, or a short form its family does not define, joins
    its name's identity when the full-text variants of that name form exactly
    one. With several, each usage joins the one holding its own creature's full
    text, else the one holding its creature's family (Devon, 2026-12-13); with no
    single match it is flagged needs_review. A name-only ability with no full
    text anywhere stands alone.
R7  A family ability is scored against the same-name abilities of other families,
    one copy per family (remastered first), as creature variants are. Family
    stat-line grants and parse noise (NOT_FAMILY_ABILITIES) are not scored.
R8  A split verdict is a cannot-link: no scored merge may put its two texts in one
    identity. Merges apply strongest first, so a variant refused by both sides of
    a chain stays with the side it is nearer to.
R9  After placement, each name's identities are compared with each other through
    their canonical texts, so clusters that never met as nearest neighbours are
    still scored. Their merges also obey R8, and a pair R8 already keeps apart is
    not scored.
R10 Riders (on-fail effects, persistent damage, "if already affected" escalations)
    and area shape (cone, line, burst, radius) are parameters (Devon, 2026-12-12):
    pairs are routed on parameter_view, which drops riders and masks the shape.
R11 A text with two or more named options (modes, heads, colours, an effect table)
    is different in kind from a single-effect text: an identity holding one never
    joins an identity holding the other, and such a pair is never judged.
R12 An ability that embeds a universal monster ability (its own
    universal_monster_ability, never a link in its text) joins that UMA's identity
    with no scoring, family abilities included (Devon, 2026-12-12); its own text is
    a usage parameter. Two UMAs (a legacy and a remastered page) never share an
    identity: R1 does not join family copies that link a UMA, and no merge joins
    identities holding different UMAs.
R13 Every variant of a name in ONE_IDENTITY_NAMES joins one identity, with no
    scoring; R8 and R11 do not apply to it, R12 does. Mode, shape, effect, damage,
    tables and lingering effects are usage parameters (Devon, 2026-12-13, Breath
    Weapon: "merge them all with parameters").
"""

import collections
import glob
import hashlib
import itertools
import json
import os

from pfsrd2.ability_enrichment import _walk_abilities, _walk_all_abilities
from pfsrd2.ability_identity import (
    ability_prose,
    content_words,
    family_words,
    is_multi_mode,
    is_short_form,
    jaccard,
    normalise_prose,
    parameter_view,
    route,
)
from pfsrd2.data import get_data

VERDICTS_FILE = "identity_verdicts.json"
JUDGE_VERDICTS = ("merge", "split")  # what the judge may answer; merge_log adds more
ONE_IDENTITY_NAMES = frozenset({"breath weapon"})  # R13

# Family-page entries R7 must not score. Stat-line grants are template parameters,
# not abilities (PFSRD2-Parser-s4r5); the dragon names are lore the family parser
# mistakes for abilities (PFSRD2-Parser-tgks). Applies to family-defined entries only.
NOT_FAMILY_ABILITIES = frozenset(
    {
        "immunities",
        "resistances",
        "weaknesses",
        "speed",
        "senses",
        "saving throws",
        "arcane dragons",
        "divine dragons",
        "occult dragons",
        "primal dragons",
        "draconic families",
    }
)


def _load(path):
    with open(path) as fp:
        return json.load(fp)


def load_corpus(data_dir):
    """(usages, families, names): usages from creature and NPC JSON, abilities from
    family JSON, and the creature and NPC page names (for family_words)."""
    usages, names = [], []
    for f in sorted(glob.glob(f"{data_dir}/monsters/**/*.json", recursive=True)) + sorted(
        glob.glob(f"{data_dir}/npcs/**/*.json", recursive=True)
    ):
        d = _load(f)
        names.append(d["name"])
        if d["type"] != "creature":
            continue
        ct = d["stat_block"]["creature_type"]
        fam = (ct.get("family") or {}).get("aonid")
        for n, (category, ab) in enumerate(_walk_abilities(d)):
            usages.append(
                {
                    "creature": d["name"],
                    "creature_game_id": d["game-id"],
                    "aonid": d["aonid"],
                    "edition": d["edition"],
                    "level": ct["level"],
                    "family_aonid": fam,
                    "slot": f"{n}:{category}",
                    "name": ab["name"].lower(),
                    "ab": ab,
                    "prose": ability_prose(ab),
                }
            )
    families = {}
    for f in sorted(glob.glob(f"{data_dir}/monster_families/**/*.json", recursive=True)):
        d = _load(f)
        alt = (d.get("alternate_link") or {}).get("aonid")
        families[d["aonid"]] = {
            "name": d["name"],
            "edition": d["edition"],
            "alternate_aonid": alt,
            "abilities": {
                ab["name"].lower(): ab for ab in _walk_all_abilities(d.get("sections", []))
            },
        }
    # an empty corpus would make replace_identity_tables wipe the store
    assert usages and families, f"no creatures or families under {data_dir!r}"
    return usages, families, names


def norm_hash(norm):
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


def _pair_key(name, a, b):
    return (name, frozenset((norm_hash(a["norm_key"]), norm_hash(b["norm_key"]))))


def compact_verdicts(judged, fam_words, date):
    """Judge output -> committed entries, one per judged pair, sorted.

    Judge output is a JSON list of {"name", "verdict", "reason", "model", "prompt",
    "a": {"creature", "prose"}, "nearest": {"creature", "prose"}}. Entries without
    a reason were automatic decisions and are dropped: the builder recomputes them.
    The pair is keyed by hashes of the normalised prose, so a verdict survives a
    change of representative usage but not a change to normalise_prose.
    """
    out = []
    for o in judged:
        if not o.get("reason"):
            continue
        assert o["verdict"] in JUDGE_VERDICTS, f"unknown verdict: {o!r}"
        a, b = o["a"], o["nearest"]
        out.append(
            {
                "name": o["name"],
                "a": norm_hash(normalise_prose(a["prose"], a["creature"], fam_words)),
                "b": norm_hash(normalise_prose(b["prose"], b["creature"], fam_words)),
                "a_creature": a["creature"],
                "b_creature": b["creature"],
                "verdict": o["verdict"],
                "reason": o["reason"],
                "model": o["model"],
                "prompt": o["prompt"],
                "date": date,
            }
        )
    return sorted(out, key=lambda c: (c["name"], c["a"], c["b"]))


def load_verdicts(entries):
    """Committed entries -> {(name, {hash a, hash b}): (verdict, reason, model)}."""
    out = {}
    for c in entries:
        assert c["verdict"] in JUDGE_VERDICTS, f"unknown verdict: {c!r}"
        key = (c["name"], frozenset((c["a"], c["b"])))
        assert key not in out, f"pair listed twice: {c!r}"
        out[key] = (c["verdict"], c["reason"], c["model"])
    return out


class _UnionFind(dict):
    def find(self, k):
        self.setdefault(k, k)
        while self[k] != k:
            self[k] = self[self[k]]
            k = self[k]
        return k

    def union(self, a, b):
        self[self.find(a)] = self.find(b)


def _variants(usages, families, fam_words):
    """key -> variant. Keys: (name, "creature", norm, aonid of the usage's family if
    that family defines the ability, else None),
    (name, "uma", game-id, norm), (name, "family", aonid)."""
    variants = {}
    for u in usages:
        norm = normalise_prose(u["prose"], u["creature"], fam_words)
        uma = u["ab"].get("universal_monster_ability")
        if uma:
            key = (u["name"], "uma", uma["game-id"], norm)
        else:
            # one wording used in two families must not join the two families' abilities
            fid = u["family_aonid"]
            own = fid if fid is not None and u["name"] in families[fid]["abilities"] else None
            key = (u["name"], "creature", norm, own)
        v = variants.setdefault(
            key,
            {
                "key": key,
                "name": u["name"],
                "norm_key": norm,
                "side": u,
                "usages": [],
                "editions": set(),
                "source_kind": "creature",
                "source_ref": None,
                "uma": uma["game-id"] if uma else None,
            },
        )
        v["usages"].append(u)
        v["editions"].add(u["edition"])
    for aonid, fam in families.items():
        for name, ab in fam["abilities"].items():
            prose = ability_prose(ab)
            key = (name, "family", aonid)
            variants[key] = {
                "key": key,
                "name": name,
                "usages": [],
                "editions": {fam["edition"]},
                "norm_key": normalise_prose(prose, fam["name"], fam_words),
                "side": {"creature": fam["name"], "prose": prose, "ab": ab, "aonid": aonid},
                "source_kind": "family",
                "source_ref": f"MonsterFamilies:{aonid}",
                "uma": (ab.get("universal_monster_ability") or {}).get("game-id"),
            }
    return variants


def _fixed_unions(variants, families, uf):
    """R1 (a family's legacy and remastered copies), R12 (UMA) and R13 unions: no
    scoring."""
    for aonid, fam in families.items():
        if fam["alternate_aonid"] is None:
            continue
        alt = families[fam["alternate_aonid"]]
        for name in fam["abilities"]:
            pair = ((name, "family", aonid), (name, "family", fam["alternate_aonid"]))
            if name in alt["abilities"] and not any(variants[k]["uma"] for k in pair):
                uf.union(*pair)
    for key, v in variants.items():
        if v["uma"]:
            uf.union(key, ("uma", v["uma"]))
    for key, v in variants.items():
        if v["name"] in ONE_IDENTITY_NAMES and not v["uma"]:  # R12 still binds UMAs
            uf.union(key, ("one", v["name"]))


def build(usages, families, fam_words, verdicts):
    """Return the plan: identities, variants, usages, merge_log and counts.
    Marks needs_review on the input usages it sends to review."""
    variants = _variants(usages, families, fam_words)
    uf, log, counts = _UnionFind(), [], collections.Counter()
    for key in variants:
        uf.find(key)
    _fixed_unions(variants, families, uf)
    ctx = {
        "variants": variants,
        "verdicts": verdicts,
        "fam_words": fam_words,
        "cannot": _cannot_links(verdicts),
        "hashes": _root_hashes(variants, uf),
        "kinds": _root_kinds(variants, uf),
        "umas": _root_umas(variants, uf),
        "edges": [],
        "uf": uf,
    }
    _place_families(variants, ctx, uf, log, counts)
    by_name = collections.defaultdict(list)
    for key, v in variants.items():
        if key[1] == "creature":
            by_name[v["name"]].append(v)
    textless = []
    for vs in by_name.values():
        pool = [v for v in vs if not is_short_form(v["side"]["prose"])]
        words = {id(v): content_words(v["norm_key"]) for v in pool}
        for v in vs:
            outcome = _place(v, pool, words, ctx, uf, log)
            if outcome == "textless":
                textless.append(v)  # decided once every texted variant has its identity
            elif outcome:
                counts[outcome] += 1
    _apply_edges(ctx, uf, log, counts)
    _compare_identities(variants, ctx, uf, log, counts)
    _place_textless(textless, variants, uf, log, counts)
    return _assemble(variants, uf, log, counts)


def _place(v, pool, words, ctx, uf, log):
    """Decide one creature variant; return the count it falls under (or None)."""
    name = v["name"]
    if v["key"][3] is not None:  # R5 (and R3 for short forms with a family)
        fk = (name, "family", v["key"][3])
        assert _link(v["key"], fk, ctx, uf, force=True), f"R5 refused: {v['key']!r}"
        log.append(_entry(v["key"], fk, None, "family", "merge"))
        return "family"
    if is_short_form(v["side"]["prose"]):  # R6 (and R3); '' is a short form
        return "textless"
    others = [o for o in pool if o is not v]
    if not others:
        return None
    return _score(v, others, words, ctx, log)


def _place_families(variants, ctx, uf, log, counts):
    """R7: one copy per family (after R1) against the other families' copies."""
    by_name = collections.defaultdict(list)
    for key, v in variants.items():
        excluded = (
            v["name"] in NOT_FAMILY_ABILITIES
            or is_short_form(v["side"]["prose"])
            or v["uma"]  # R12 already placed it
        )
        if key[1] == "family" and not excluded:
            by_name[v["name"]].append(v)
    for vs in by_name.values():
        group = {id(v): uf.find(v["key"]) for v in vs}
        firsts = {}
        for v in sorted(vs, key=lambda v: (v["editions"] != {"remastered"}, -v["side"]["aonid"])):
            firsts.setdefault(group[id(v)], v)
        words = {id(v): content_words(v["norm_key"]) for v in vs}
        for v in sorted(firsts.values(), key=lambda v: v["key"]):
            others = [o for o in vs if uf.find(o["key"]) != uf.find(v["key"])]
            if others:
                counts["family_" + _score(v, others, words, ctx, log)] += 1
                _apply_edges(ctx, uf, log, counts)


def _compare_identities(variants, ctx, uf, log, counts):
    """R9: each name's identities against each other, through their canonical texts.
    An identity holding an unscored family entry (NOT_FAMILY_ABILITIES) sits out."""
    groups = collections.defaultdict(lambda: collections.defaultdict(list))
    excluded = set()
    for key, v in variants.items():
        if key[1] == "family" and v["name"] in NOT_FAMILY_ABILITIES:
            excluded.add(uf.find(key))
        elif not is_short_form(v["side"]["prose"]):
            groups[v["name"]][uf.find(key)].append(v)
    for by_root in groups.values():
        members = [m for root, m in by_root.items() if root not in excluded]
        canon = sorted((_canonical(m)[0] for m in members), key=lambda v: str(v["key"]))
        for a, b in itertools.combinations(canon, 2):
            counts["cluster_" + _judge_pair(a, b, ctx, log)] += 1
    _apply_edges(ctx, uf, log, counts)


def _score(v, others, words, ctx, log):
    """Route v against its nearest same-name variant; return the count it falls under."""
    return _judge_pair(v, _nearest(v, others, words, ctx["verdicts"]), ctx, log)


def _judge_pair(a, b, ctx, log):
    """Route a same-name pair: propose a merge (applied later by _apply_edges), or log
    the split or the queued pair. Return the count it falls under."""
    if _umas_apart(a["key"], b["key"], ctx):
        return "uma_apart"
    if _kinds_apart(a["key"], b["key"], ctx):
        return "kind_apart"
    decision, j, _veto = route(_view(a["side"]), _view(b["side"]), ctx["fam_words"])
    if decision == "merge":
        ctx["edges"].append((j, a["key"], b["key"], "auto", None, None))
        return "auto_merge"
    got = ctx["verdicts"].get(_pair_key(a["name"], a, b))
    if got is None and _kept_apart(a["key"], b["key"], ctx):
        return "kept_apart"  # R8 already answers it: nothing to ask the judge
    if got is None:
        log.append(_entry(a["key"], b["key"], j, "llm", "queued"))
        return "queued"
    verdict, reason, model = got
    if verdict == "merge":
        ctx["edges"].append((j, a["key"], b["key"], "llm", model, reason))
    else:
        log.append(_entry(a["key"], b["key"], j, "llm", verdict, model, reason))
    return f"llm_{verdict}"


def _view(side):
    """R10's view of a side; a text that is all rider keeps its own words."""
    view = parameter_view(side["prose"])
    return side if is_short_form(view) else {**side, "prose": view}


def _apply_edges(ctx, uf, log, counts):
    """R8: apply proposed merges strongest first; one a split verdict forbids is
    logged as blocked."""
    edges, ctx["edges"] = ctx["edges"], []
    for j, a, b, method, model, reason in sorted(
        edges, key=lambda e: (-e[0], str(e[1]), str(e[2]))
    ):
        merged = _link(a, b, ctx, uf)
        log.append(_entry(a, b, j, method, "merge" if merged else "blocked", model, reason))
        if not merged:
            counts["blocked"] += 1


def _link(a, b, ctx, uf, force=False):
    """Union a's and b's identities unless (R8) a split verdict separates two of
    their texts. force is for the unscored rules (R5)."""
    ra, rb = uf.find(a), uf.find(b)
    if ra == rb:
        return True
    if _umas_apart(a, b, ctx):  # R12 binds even the unscored rules
        return False
    if not force and (_kept_apart(a, b, ctx) or _kinds_apart(a, b, ctx)):
        return False
    ha, hb = ctx["hashes"][ra], ctx["hashes"][rb]
    ka, kb = ctx["kinds"][ra], ctx["kinds"][rb]
    ua, ub = ctx["umas"][ra], ctx["umas"][rb]
    uf.union(a, b)
    ctx["hashes"][uf.find(a)] = ha | hb
    ctx["kinds"][uf.find(a)] = ka | kb
    ctx["umas"][uf.find(a)] = ua | ub
    return True


def _kept_apart(a, b, ctx):
    """R8: a split verdict separates a text of a's identity from one of b's."""
    ra, rb = ctx["uf"].find(a), ctx["uf"].find(b)
    hb = ctx["hashes"][rb]
    return ra != rb and any(
        ctx["cannot"].get((a[0], h), frozenset()) & hb for h in ctx["hashes"][ra]
    )


def _kinds_apart(a, b, ctx):
    """R11: one identity holds a multi-option text and the other a single-effect one."""
    if ctx["uf"].find(a) == ctx["uf"].find(b):
        return False
    ka, kb = ctx["kinds"][ctx["uf"].find(a)], ctx["kinds"][ctx["uf"].find(b)]
    return (True in ka and False in kb) or (False in ka and True in kb)


def _umas_apart(a, b, ctx):
    """R12: a's and b's identities hold different UMAs."""
    ua, ub = ctx["umas"][ctx["uf"].find(a)], ctx["umas"][ctx["uf"].find(b)]
    return bool(ua and ub and ua != ub)


def _root_umas(variants, uf):
    """Each identity root's UMA game-ids (at most one, by R12)."""
    out = collections.defaultdict(set)
    for key, v in variants.items():
        if v["uma"]:
            out[uf.find(key)].add(v["uma"])
    return out


def _root_kinds(variants, uf):
    """Each identity root's kinds (multi-option or not) of its texts; short forms
    and empty texts carry no kind."""
    out = collections.defaultdict(set)
    for key, v in variants.items():
        prose = v["side"]["prose"]
        if prose.strip() and not is_short_form(prose):
            out[uf.find(key)].add(is_multi_mode(prose))
    return out


def _cannot_links(verdicts):
    """R8: (name, text hash) -> the text hashes a split verdict keeps apart from it."""
    out = collections.defaultdict(set)
    for (name, pair), (verdict, _reason, _model) in verdicts.items():
        if verdict == "split" and len(pair) == 2:
            a, b = pair
            out[(name, a)].add(b)
            out[(name, b)].add(a)
    return out


def _root_hashes(variants, uf):
    """Each identity root's member text hashes, after the fixed unions."""
    out = collections.defaultdict(set)
    for key, v in variants.items():
        out[uf.find(key)].add(norm_hash(v["norm_key"]))
    return out


def _nearest(v, others, words, verdicts):
    """Highest Jaccard; among ties, the first that already has a verdict, so tie
    order never forces a re-judge."""
    score = {id(o): jaccard(words[id(v)], words[id(o)]) for o in others}
    best = max(score.values())
    tied = sorted((o for o in others if score[id(o)] == best), key=lambda o: o["norm_key"])
    return next(
        (o for o in tied if _pair_key(v["name"], v, o) in verdicts),
        tied[0],
    )


def _review(v, log):
    for u in v["usages"]:
        u["needs_review"] = True
    log.append(_entry(v["key"], None, None, "auto", "review"))


def _place_textless(textless, variants, uf, log, counts):
    """R6: place each empty or short-form ability its family does not define."""
    full = collections.defaultdict(set)  # name -> roots holding a full text
    fams = collections.defaultdict(set)  # root -> family aonids of its usages
    owners = collections.defaultdict(set)  # root -> creatures with a full text in it
    member = {}  # root -> a full-text variant in it (a root can be a synthetic node)
    for o in variants.values():
        root = uf.find(o["key"])
        fams[root] |= {u["family_aonid"] for u in o["usages"]}
        if not is_short_form(o["side"]["prose"]):
            full[o["name"]].add(root)
            member.setdefault(root, o["key"])
            owners[root] |= {u["creature_game_id"] for u in o["usages"]}
    for v in textless:
        roots = full[v["name"]]
        parts = collections.defaultdict(list)  # target root -> usages
        for u in v["usages"]:
            parts[_target(u, roots, owners, fams)].append(u)
        if len(parts) > 1:
            del variants[v["key"]]
        for target, us in parts.items():
            part = v if len(parts) == 1 else _split(v, us, target, variants)
            if target is not None:
                uf.union(part["key"], target)
                log.append(_entry(part["key"], member[target], None, "auto", "merge"))
                counts["short_joined" if v["side"]["prose"].strip() else "name_only_joined"] += 1
            elif not roots and not v["side"]["prose"].strip():
                counts["name_only_alone"] += 1
            else:
                _review(part, log)
                counts["needs_review"] += 1


def _target(u, roots, owners, fams):
    """The one root a textless usage joins: its creature's own text, then its family."""
    if len(roots) > 1:
        roots = {r for r in roots if u["creature_game_id"] in owners[r]} or {
            r for r in roots if u["family_aonid"] in fams[r] - {None}
        }
    return next(iter(roots)) if len(roots) == 1 else None


def _split(v, us, target, variants):
    """Add a copy of v holding only the usages R6 sends to target; its key gains target."""
    part = {**v, "key": v["key"] + (target,), "usages": us}
    part["editions"] = {u["edition"] for u in us}
    variants[part["key"]] = part
    return part


def _entry(a, b, score, method, verdict, model=None, reason=None):
    return {
        "a": a,
        "b": b,
        "score": score,
        "method": method,
        "verdict": verdict,
        "model": model,
        "reason": reason,
    }


def _canonical(members):
    uma = any(v["uma"] for v in members)
    used = [v for v in members if v["usages"]]
    fams = [v for v in members if v["source_kind"] == "family"]
    if fams and not (uma and used):  # R1: remastered family text, then the newest
        best = max(fams, key=lambda v: (v["editions"] == {"remastered"}, v["side"]["aonid"]))
        return best, "family"

    def newest(v):  # R4 (and a UMA's identity): a remastered usage, highest AoN id
        return max((u["edition"] == "remastered", u["aonid"]) for u in v["usages"])

    return max(used, key=newest), "uma" if uma else "instance"


def _assemble(variants, uf, log, counts):
    groups = collections.defaultdict(list)
    for key, v in variants.items():
        groups[uf.find(key)].append(v)
    identities, out_variants, out_usages = [], [], []
    vid = {}
    for members in sorted(groups.values(), key=lambda m: min(str(v["key"]) for v in m)):
        members.sort(key=lambda v: str(v["key"]))
        iid = len(identities) + 1
        for v in members:
            vid[v["key"]] = len(out_variants) + 1
            out_variants.append(
                {
                    "id": vid[v["key"]],
                    "identity_id": iid,
                    "name": v["name"],
                    "norm_key": v["norm_key"],
                    "prose": v["side"]["prose"],
                    "editions": {e for e in v["editions"] if e},
                    "source_kind": v["source_kind"],
                    "source_ref": v["source_ref"],
                }
            )
            for u in v["usages"]:
                out_usages.append(
                    {
                        **u,
                        "id": len(out_usages) + 1,
                        "variant_id": vid[v["key"]],
                        "needs_review": u.get("needs_review", False),
                    }
                )
        canon, src = _canonical(members)
        uma = next((v["uma"] for v in members if v["uma"]), None)
        identities.append(
            {
                "id": iid,
                "name": canon["name"],
                "is_uma": uma is not None,
                "uma_game_id": uma,
                "canonical_variant_id": vid[canon["key"]],
                "canonical_source": src,
            }
        )
    merge_log = [{**m, "a": vid[m["a"]], "b": vid.get(m["b"])} for m in log]
    counts.update(identities=len(identities), variants=len(out_variants), usages=len(out_usages))
    return {
        "identities": identities,
        "variants": out_variants,
        "usages": out_usages,
        "merge_log": merge_log,
        "counts": dict(counts),
    }


def build_from_disk(data_dir, verdicts_path=None):
    """verdicts_path None reads the committed verdicts."""
    usages, families, names = load_corpus(data_dir)
    entries = get_data(VERDICTS_FILE) if verdicts_path is None else _load(verdicts_path)
    return build(usages, families, family_words(names), load_verdicts(entries))


def default_data_dir():
    return os.environ.get("PF2_DATA_DIR", "")
