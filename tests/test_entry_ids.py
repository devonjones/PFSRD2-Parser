"""bin/pf2_entry_ids, run for real on a small clone of a data repo (PFSRD2-Parser-vm96)."""

import contextlib
import io
import json
import os
import re
import runpy
import subprocess
import sys
import uuid
from unittest import mock

import pytest

from pfsrd2 import entry_ids as ei

REPO = os.path.join(os.path.dirname(__file__), "..")
SCRIPT = os.path.join(REPO, "bin", "pf2_entry_ids")
SHARED = "c" * 32  # a spell and a monster printed under one name on one page


def record(name, gid, game_obj, **fields):
    sources = [{"name": "Player Core", "type": "source"}]
    return {"name": name, "game-id": gid, "game-obj": game_obj, "sources": sources, **fields}


def link(name, gid, game_obj, type_="trait"):
    return {"name": name, "game-id": gid, "game-obj": game_obj, "type": type_}


FIRE = link("Fire", "a" * 32, "Traits")
FILES = {
    "traits/player_core/fire.json": record("Fire", "a" * 32, "Traits"),
    "conditions/player_core/blinded.json": record("Blinded", "b" * 32, "Conditions"),
    "spells/player_core/servant.json": record(
        "Servant", SHARED, "Spells", spell={"traits": [FIRE]}
    ),
    "monsters/player_core/servant.json": record("Servant", SHARED, "Monsters", traits=[FIRE]),
    "monsters/bestiary/servant.json": record("Servant", SHARED, "Monsters", traits=[FIRE]),
    "monster_templates/player_core/elite.json": record(
        "Elite",
        "d" * 32,
        "MonsterTemplates",
        equivalent_link={
            "type": "equivalent_link",
            "entry_type": "monster_templates",
            "game_id": "d" * 32,
        },
    ),
    "blog_images/x.json": {"type": "blog_image"},
}


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


class Data:
    """A clone, and the origin it was cloned from."""

    def __init__(self, path):
        self.path = path

    def write(self, name, obj):
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, indent=2, sort_keys=True))

    def read(self, name):
        return json.loads((self.path / name).read_text())

    def rows(self):
        return {(r["type"], r["game-id"]): r for r in self.read("entry_ids.json")}

    def id(self, type_, gid):
        return self.rows()[type_, gid]["entry-id"]

    def aliases(self, *rows):
        full = [{"name": "x", "reason": "aon_id_changed", **row} for row in rows]
        (self.path / "game_id_aliases.json").write_text(json.dumps(full))

    def push(self):
        git(self.path, "add", "-A")
        git(self.path, "commit", "-qm", "x")
        git(self.path, "push", "-q", "origin", "HEAD:main")

    def text(self):
        files = sorted(p for p in self.path.rglob("*.json"))
        return {str(p): p.read_text() for p in files}

    def run(self, *args, ok=True):
        # in-process: a child python would import pfsrd2 from the installed checkout
        argv, out = [SCRIPT, args[0], str(self.path), *args[1:]], io.StringIO()
        with (
            mock.patch.object(sys, "argv", argv),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            pytest.raises((SystemExit, subprocess.CalledProcessError)) as end,
        ):
            runpy.run_path(SCRIPT, run_name="__main__")
        assert (getattr(end.value, "code", 1) == 0) == ok, out.getvalue()
        return out.getvalue()

    def mint(self, expect_new, *args, ok=True):
        return self.run("--mint", "--expect-new", str(expect_new), *args, ok=ok)


@pytest.fixture
def data(tmp_path, monkeypatch):
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", tmp_path / "origin"], check=True)
    subprocess.run(["git", "clone", "-q", tmp_path / "origin", tmp_path / "data"], check=True)
    data = Data(tmp_path / "data")
    git(data.path, "checkout", "-q", "-B", "main")
    for name, obj in FILES.items():
        data.write(name, obj)
    data.aliases()
    data.push()
    return data


@pytest.fixture
def minted(data):
    data.mint(5)
    data.push()
    return data


def refused(data, *args, **kwargs):
    """The output of a run that must fail and must change no file."""
    before = data.text()
    out = data.mint(*args, ok=False, **kwargs)
    assert data.text() == before
    return out


class TestMint:
    def test_one_id_per_type_and_game_id(self, minted):
        rows = minted.rows()
        assert set(rows) == {
            ("traits", "a" * 32),
            ("conditions", "b" * 32),
            ("spells", SHARED),
            ("monsters", SHARED),
            ("monster_templates", "d" * 32),
        }
        assert len({r["entry-id"] for r in rows.values()}) == 5
        assert all(uuid.UUID(r["entry-id"]).version == 4 for r in rows.values())
        assert rows["spells", SHARED] == {
            "entry-id": minted.id("spells", SHARED),
            "type": "spells",
            "game-id": SHARED,
            "name": "Servant",
            "book": "Player Core",
        }

    def test_records_and_links_carry_the_ids(self, minted):
        fire, monster = minted.id("traits", "a" * 32), minted.id("monsters", SHARED)
        spell = minted.read("spells/player_core/servant.json")
        assert spell["entry-id"] == minted.id("spells", SHARED)
        assert spell["spell"]["traits"][0]["entry-id"] == fire
        for book in ("player_core", "bestiary"):  # a reprint is one entry
            assert minted.read(f"monsters/{book}/servant.json")["entry-id"] == monster
        elite = minted.read("monster_templates/player_core/elite.json")
        assert elite["equivalent_link"]["entry_id"] == elite["entry-id"]
        assert minted.read("blog_images/x.json") == {"type": "blog_image"}

    def test_minting_again_changes_nothing(self, minted):
        before = minted.text()
        assert "0 minted, 0 moved, 0 merged, 0 retired" in minted.mint(0)
        assert minted.text() == before

    def test_an_unexpected_count_lists_the_new_records(self, data):
        out = refused(data, 4)
        assert "expected 4 new entries, found 5" in out
        assert f"conditions Blinded ({'b' * 32})" in out

    def test_a_stale_checkout_is_refused(self, minted):
        minted.write("traits/player_core/cold.json", record("Cold", "e" * 32, "Traits"))
        minted.push()
        git(minted.path, "reset", "-q", "--hard", "HEAD~1")
        assert "does not contain origin/main" in refused(minted, 0)

    def test_a_failed_fetch_is_refused(self, minted):
        git(minted.path, "remote", "set-url", "origin", "/nonexistent")
        refused(minted, 0)

    def test_a_directory_inside_a_checkout_is_refused(self, minted):
        sub = Data(minted.path / "traits")
        assert "not the top of a git checkout" in refused(sub, 0)

    def test_a_row_published_on_main_can_not_be_dropped(self, minted):
        rows = [r for r in minted.read("entry_ids.json") if r["type"] != "traits"]
        (minted.path / "entry_ids.json").write_text(ei.dump_map(rows))
        assert "is on origin/main but not in this map" in refused(minted, 1)

    def test_map_only_leaves_the_records_alone(self, data):
        records = data.text()
        data.mint(5, "--map-only")
        after = data.text()
        assert after.pop(str(data.path / "entry_ids.json"))
        assert after == records
        data.run("--check", "--map-only")
        assert "differs from the map" in data.run("--check", ok=False)

    def test_a_link_to_no_record_is_refused(self, data):
        ghost = link("Ghost", "f" * 32, "Traits")
        data.write("conditions/player_core/x.json", record("X", "e" * 32, "Conditions", t=[ghost]))
        assert f"x.json: no entry id for traits {'f' * 32}" in refused(data, 6)

    @pytest.mark.parametrize(
        "embedded",
        [
            link("Sword", "a" * 32, "Weapons", "weapon"),
            {"game-id": "a" * 32, "type": "gear"},
            {"game_id": "a" * 32, "game-obj": "Traits", "type": "gear"},
        ],
    )
    def test_an_unknown_kind_of_link_is_refused(self, data, embedded):
        data.write("conditions/player_core/x.json", record("X", "e" * 32, "Conditions", g=embedded))
        assert "x.json: a game-id in an object of unknown type" in refused(data, 6)


class TestLostAndMovedRecords:
    def test_a_lost_record_needs_an_alias_or_a_retirement(self, minted):
        lost = minted.id("conditions", "b" * 32)
        (minted.path / "conditions/player_core/blinded.json").unlink()
        assert "has a row but no record" in refused(minted, 0)
        minted.mint(0, "--retire", lost)
        assert minted.rows()["conditions", "b" * 32]["retired"] is True
        minted.run("--check")

        minted.write(
            "conditions/player_core/blinded.json", FILES["conditions/player_core/blinded.json"]
        )
        assert "has a dead row" in minted.run("--check", ok=False)
        minted.mint(0)
        row = minted.rows()["conditions", "b" * 32]
        assert row["entry-id"] == lost and "retired" not in row

    def test_a_published_record_can_not_be_retired(self, minted):
        assert "not a lost record" in refused(minted, 0, "--retire", minted.id("spells", SHARED))
        assert "no such row" in refused(minted, 0, "--retire", "nope")

    def rename(self, data, new="e" * 32):
        path = "conditions/player_core/blinded.json"
        data.write(path, record("Blind", new, "Conditions"))
        data.aliases({"type": "conditions", "alias": "b" * 32, "game-id": new})

    def test_a_changed_game_id_keeps_its_entry_id(self, minted):
        old = minted.id("conditions", "b" * 32)
        self.rename(minted)
        assert "0 minted, 1 moved" in minted.mint(0)
        row = minted.rows()["conditions", "e" * 32]
        assert (row["entry-id"], row["name"]) == (old, "Blind")
        assert ("conditions", "b" * 32) not in minted.rows()
        minted.run("--check")

    def test_a_new_game_id_may_be_shared_with_another_type(self, minted):
        ids = {r["entry-id"] for r in minted.rows().values()}
        self.rename(minted, new=SHARED)  # what 9ouk does to 102 records
        minted.mint(0)
        assert {r["entry-id"] for r in minted.rows().values()} == ids

    def test_two_entries_that_become_one_are_merged(self, minted):
        minted.write("conditions/player_core/dazzled.json", record("D", "e" * 32, "Conditions"))
        minted.mint(1)
        kept, dropped = (minted.id("conditions", c * 32) for c in "be")
        # e is merged into b, then b into f: both must point at f
        (minted.path / "conditions/player_core/dazzled.json").unlink()
        e_to_b = {"type": "conditions", "alias": "e" * 32, "game-id": "b" * 32}
        minted.aliases(e_to_b)
        assert "0 minted, 0 moved, 1 merged" in minted.mint(0)
        assert minted.rows()["conditions", "e" * 32]["merged_into"] == kept
        minted.write("conditions/player_core/stunned.json", record("S", "f" * 32, "Conditions"))
        minted.mint(1)
        (minted.path / "conditions/player_core/blinded.json").unlink()
        minted.aliases(
            {**e_to_b, "game-id": "f" * 32},
            {"type": "conditions", "alias": "b" * 32, "game-id": "f" * 32},
        )
        minted.mint(0)
        merged = {
            r["entry-id"]: r["merged_into"] for r in minted.rows().values() if "merged_into" in r
        }
        assert merged == dict.fromkeys((kept, dropped), minted.id("conditions", "f" * 32))
        minted.run("--check")

    def test_an_entry_that_changes_type_under_one_citation(self, minted):
        minted.write("npcs/player_core/guard.json", record("Guard", "e" * 32, "NPCs"))
        minted.mint(1)
        guard = minted.id("npcs", "e" * 32)
        (minted.path / "npcs/player_core/guard.json").unlink()
        minted.write("monsters/player_core/guard.json", record("Guard", "e" * 32, "Monsters"))
        minted.aliases(
            {"type": "monsters", "old_type": "npcs", "alias": "e" * 32, "game-id": "e" * 32}
        )
        assert "0 minted, 1 moved" in minted.mint(0)
        assert minted.id("monsters", "e" * 32) == guard
        assert ("npcs", "e" * 32) not in minted.rows()
        minted.run("--check")

    @pytest.mark.parametrize(
        "aliases,problem",
        [
            ([{"alias": "1", "game-id": "b" * 32}], "has no type"),
            ([{"type": "conditions", "alias": "b" * 32, "game-id": "b" * 32}], "is a live record"),
            ([{"type": "conditions", "alias": "1", "game-id": "2"}], "which has no record"),
            ([{"type": "conditions", "alias": "1", "game-id": "b" * 32}] * 2, "more than one row"),
            (
                [
                    {"type": "conditions", "alias": "1", "game-id": "2"},
                    {"type": "conditions", "alias": "2", "game-id": "b" * 32},
                ],
                "which is itself an alias",
            ),
        ],
    )
    def test_a_bad_alias_is_refused(self, minted, aliases, problem):
        minted.aliases(*aliases)
        assert problem in refused(minted, 0)
        assert problem in minted.run("--check", ok=False)

    def test_one_old_id_may_lead_two_types_apart(self, minted):
        minted.aliases(
            {"type": "conditions", "alias": "1", "game-id": "b" * 32},
            {"type": "traits", "alias": "1", "game-id": "a" * 32},
        )
        minted.mint(0)


class TestStamp:
    def test_a_fresh_parse_gets_its_ids_back(self, minted):
        before = minted.text()
        for name, obj in FILES.items():
            minted.write(name, obj)
        minted.run("--stamp", "spells", "traits")
        assert minted.read("spells/player_core/servant.json")["entry-id"]
        assert "entry-id" not in minted.read("conditions/player_core/blinded.json")
        minted.run("--stamp")
        assert minted.text() == before

    def test_an_unknown_record_is_listed_and_left_without_an_id(self, minted):
        before = (minted.path / "entry_ids.json").read_text()
        new = record("Cold", "e" * 32, "Traits", **{"entry-id": "made up"})
        minted.write("traits/player_core/cold.json", new)
        assert f"cold.json: no entry id for traits {'e' * 32}" in minted.run("--stamp", "traits")
        assert "entry-id" not in minted.read("traits/player_core/cold.json")
        assert (minted.path / "entry_ids.json").read_text() == before
        assert "no entry id for traits" in minted.run("--check", ok=False)

    def test_a_tree_without_a_map_is_left_alone(self, tmp_path):
        scratch = Data(tmp_path)
        scratch.write("traits/player_core/fire.json", FILES["traits/player_core/fire.json"])
        before = scratch.text()
        assert "no entry_ids.json" in scratch.run("--stamp", "traits")
        assert scratch.text() == before

    def test_the_map_wins_over_a_record(self, minted):
        fire = minted.id("traits", "a" * 32)
        wrong = record("Fire", "a" * 32, "Traits", **{"entry-id": str(uuid.uuid4())})
        minted.write("traits/player_core/fire.json", wrong)
        assert "fire.json: an entry id differs from the map" in minted.run("--check", ok=False)
        minted.run("--stamp", "traits")
        assert minted.read("traits/player_core/fire.json")["entry-id"] == fire


class TestCheck:
    def test_a_minted_tree_passes(self, minted):
        before = minted.text()
        minted.run("--check")
        assert minted.text() == before

    def test_no_map(self, data):
        assert "no entry_ids.json" in data.run("--check", ok=False)

    def break_map(self, data, change):
        rows = data.read("entry_ids.json")
        change(rows)
        (data.path / "entry_ids.json").write_text(ei.dump_map(rows))
        return data.run("--check", ok=False)

    def test_a_merge_that_left_two_rows_for_one_key(self, minted):
        second = {**minted.rows()["spells", SHARED], "entry-id": str(uuid.uuid4())}
        assert "has more than one row" in self.break_map(minted, lambda rows: rows.append(second))

    def test_one_entry_id_twice(self, minted):
        def change(rows):
            rows[0]["entry-id"] = rows[1]["entry-id"]

        assert "has more than one row" in self.break_map(minted, change)

    def test_a_merge_into_a_dead_row(self, minted):
        def change(rows):
            rows[0]["merged_into"] = "nope"

        assert "which is not a live row" in self.break_map(minted, change)

    def test_a_row_lost_from_main(self, minted):
        assert "is on origin/main but not in this map" in self.break_map(minted, lambda r: r.pop())

    def test_a_map_in_another_format(self, minted):
        rows = minted.read("entry_ids.json")
        (minted.path / "entry_ids.json").write_text(json.dumps(rows))
        assert "is not one row per line" in minted.run("--check", ok=False)


class TestStampOnly:
    def test_a_pilot_passes_while_other_types_are_unstamped(self, data):
        data.mint(5, "--map-only")
        data.push()
        data.run("--stamp", "conditions", "spells")
        assert "ids compared in 2" in data.run("--check", "--stamp-only", "origin/main")

    @pytest.mark.parametrize(
        "name,obj,problem",
        [
            (
                "traits/player_core/fire.json",
                record("Fire!", "a" * 32, "Traits"),
                "differs from origin/main by more than its entry ids",
            ),
            (
                "traits/bestiary/fire.json",
                record("Fire", "a" * 32, "Traits"),
                "differs from origin/main by more than its entry ids",
            ),
            ("trait.schema.1.1.json", {}, "is changed but is not a record"),
        ],
    )
    def test_any_other_change_fails(self, minted, name, obj, problem):
        minted.write(name, obj)
        minted.run("--stamp")
        out = minted.run("--check", "--stamp-only", "origin/main", ok=False)
        assert f"{name} {problem}" in out

    def test_a_changed_record_must_have_the_maps_id(self, data):
        data.mint(5, "--map-only")
        data.push()
        wrong = {**FILES["traits/player_core/fire.json"], "entry-id": "made up"}
        data.write("traits/player_core/fire.json", wrong)
        out = data.run("--check", "--stamp-only", "origin/main", ok=False)
        assert "fire.json: an entry id differs from the map" in out


def test_loaders_read_records_without_entry_ids():
    text = json.dumps({"entry-id": "1", "name": "x", "links": [{"entry_id": "2", "game_id": "3"}]})
    obj = json.loads(text, object_hook=ei.drop_entry_id)
    assert obj == {"name": "x", "links": [{"game_id": "3"}]}


def test_every_reader_of_published_records_into_the_store_drops_entry_ids():
    loaders = [f for f in os.listdir(os.path.join(REPO, "bin")) if re.fullmatch(r"pf2_\w+_load", f)]
    assert loaders
    for name in loaders:
        with open(os.path.join(REPO, "bin", name)) as fp:
            body = fp.read()
        if name == "pf2_spell_load":
            with open(os.path.join(REPO, "pfsrd2", "sql", "spells.py")) as fp:
                body = fp.read()
        assert body.count("json.load(") == body.count("object_hook=drop_entry_id") == 1, name


def _id_properties(node):
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            yield properties
        for value in node.values():
            yield from _id_properties(value)
    elif isinstance(node, list):
        for value in node:
            yield from _id_properties(value)


def test_schemas_allow_an_entry_id_beside_every_published_game_id():
    folder = os.path.join(REPO, "pfsrd2", "schema")
    checked = 0
    for name in sorted(os.listdir(folder)):
        # templated references are not records, and are not stamped
        if not name.endswith(".json") or name.startswith("templated_"):
            continue
        with open(os.path.join(folder, name)) as fp:
            schema = json.load(fp)
        for properties in _id_properties(schema):
            # no published alternate_link has a game-id
            if properties.get("type", {}).get("enum") == ["alternate_link"]:
                continue
            for game_id, entry_id in (("game-id", "entry-id"), ("game_id", "entry_id")):
                assert (game_id in properties) == (entry_id in properties), name
                checked += game_id in properties
        assert "entry-id" not in schema.get("required", []), name
    assert checked
