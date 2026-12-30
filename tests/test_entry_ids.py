"""bin/pf2_entry_ids, run for real on a small clone of a data repo (PFSRD2-Parser-vm96)."""

import contextlib
import fcntl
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


def equivalent(type_, gid):
    return {"type": "equivalent_link", "entry_type": type_, "game_id": gid}


def link(name, gid, game_obj, type_="trait"):
    return {"name": name, "game-id": gid, "game-obj": game_obj, "type": type_}


FIRE = link("Fire", "a" * 32, "Traits")
FILES = {
    "traits/player_core/fire.json": record("Fire", "a" * 32, "Traits"),
    "conditions/player_core/blinded.json": record("Blinded\u2019s", "b" * 32, "Conditions"),
    "spells/player_core/servant.json": record(
        "Servant", SHARED, "Spells", spell={"traits": [FIRE]}
    ),
    "monsters/player_core/servant.json": record("Servant", SHARED, "Monsters", traits=[FIRE]),
    "monsters/bestiary/servant.json": record(
        "Servant", SHARED, "Monsters", traits=[FIRE], sources=[{"name": "Bestiary"}]
    ),
    "monster_templates/player_core/elite.json": record(
        "Elite",
        "d" * 32,
        "MonsterTemplates",
        equivalent_link=equivalent("spells", SHARED),
        other=equivalent("monsters", SHARED),
    ),
    "blog_images/x.json": {"type": "blog_image"},
    "blog_images_photos/y.json": {"type": "blog_image"},
    "license/ogl.json": {"name": "OGL"},
    ".claude/settings.json": {},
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
            pytest.raises(SystemExit) as end,
        ):
            runpy.run_path(SCRIPT, run_name="__main__")
        assert (end.value.code == 0) == ok, out.getvalue()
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


def refused(data, *args):
    """The output of a run that must fail and must change no file."""
    before = data.text()
    out = data.mint(*args, ok=False)
    assert data.text() == before
    return out


def test_the_licence_takes_the_id_production_gave_it_never_a_minted_one(minted, monkeypatch):
    gid, id_ = "license/open_game_license_version_10a.json", "0ce762a0-52d1-4adc-b449-ae5398b662ad"
    monkeypatch.setattr(ei, "NO_ENTRY_IDS", ei.NO_ENTRY_IDS - {"license"})
    minted.write("license/ogl.json", record("OGL", gid, "License"))
    assert f"'entry-id': '{id_}'" in refused(minted, 1)
    row = {"entry-id": id_, "type": "license", "game-id": gid, "name": "OGL", "book": None}
    with pytest.raises(ei.EntryIdError, match="for a second licence"):
        ei.parse_map(json.dumps([{**row, "game-id": "e" * 32}]))
    minted.write("entry_ids.json", [*minted.read("entry_ids.json"), row])
    minted.mint(0)
    assert minted.id("license", gid) == id_ == minted.read("license/ogl.json")["entry-id"]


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
        assert rows["monsters", SHARED]["book"] == "Bestiary"  # the first path's
        ids = [r["entry-id"] for r in minted.read("entry_ids.json")]
        assert ids == sorted(ids)
        assert (minted.path / "entry_ids.json").read_text().endswith("}\n]\n")

    def test_records_and_links_carry_the_ids(self, minted):
        fire, monster = minted.id("traits", "a" * 32), minted.id("monsters", SHARED)
        spell = minted.read("spells/player_core/servant.json")
        assert spell["entry-id"] == minted.id("spells", SHARED)
        assert spell["spell"]["traits"][0]["entry-id"] == fire
        for book in ("player_core", "bestiary"):  # a reprint is one entry
            assert minted.read(f"monsters/{book}/servant.json")["entry-id"] == monster
        elite = minted.read("monster_templates/player_core/elite.json")
        assert elite["equivalent_link"]["entry_id"] == spell["entry-id"]
        assert elite["other"]["entry_id"] == monster
        assert minted.read("blog_images/x.json") == {"type": "blog_image"}

    def test_a_record_keeps_its_parsers_format(self, minted):
        text = (minted.path / "conditions/player_core/blinded.json").read_text()
        line = f'  "entry-id": "{minted.id("conditions", "b" * 32)}",\n'
        bare = json.dumps(FILES["conditions/player_core/blinded.json"], indent=2, sort_keys=True)
        assert line in text and text.replace(line, "") == bare
        assert "Blinded\u2019s" in (minted.path / "entry_ids.json").read_text()

    def test_a_source_has_no_book_and_any_other_record_must(self, data):
        source = record("Player Core", "e" * 32, "Sources")
        del source["sources"]
        data.write("sources/player_core.json", source)
        data.mint(6)
        assert data.rows()["sources", "e" * 32]["book"] is None
        with pytest.raises(KeyError):
            ei.update_map([], {("feats", "e" * 32): ei.Record("feats", "x", source)}, [], [], 1)

    def test_minting_again_changes_nothing(self, minted):
        before = minted.text()
        out = minted.mint(0)
        assert "0 minted, 0 moved, 0 merged, 0 retired" in out
        assert "5 rows, 0 records written" in out
        assert minted.text() == before

    def test_an_unexpected_count_lists_the_new_records(self, data):
        assert "expected 6 new entries, found 5" in refused(data, 6)
        out = refused(data, 4)
        assert "expected 4 new entries, found 5" in out
        assert f"conditions Blinded\u2019s ({'b' * 32})" in out

    def test_a_stale_checkout_is_refused(self, minted):
        minted.write("traits/player_core/cold.json", record("Cold", "e" * 32, "Traits"))
        minted.push()
        git(minted.path, "reset", "-q", "--hard", "HEAD~1")
        assert "does not contain origin/main" in refused(minted, 0)

    def test_a_failed_fetch_is_refused(self, minted):
        git(minted.path, "remote", "set-url", "origin", "/nonexistent")
        assert "exit status 128" in refused(minted, 0)

    def test_a_hung_fetch_is_given_up(self, minted):
        run = subprocess.run

        def hang(command, **kwargs):
            if "fetch" in command:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return run(command, **kwargs)

        with mock.patch.object(subprocess, "run", hang):
            assert "timed out after 300 seconds" in refused(minted, 0)

    def test_a_directory_inside_a_checkout_is_refused(self, minted):
        sub = Data(minted.path / "traits")
        assert "not the top of a git checkout" in refused(sub, 1)

    def test_a_row_published_on_main_can_not_be_dropped(self, minted):
        path = minted.path / "entry_ids.json"
        rows = [r for r in minted.read("entry_ids.json") if r["type"] != "traits"]
        for change in (lambda: path.write_text(ei.dump_map(rows)), path.unlink):
            change()
            git(minted.path, "commit", "-qam", "HEAD's map is not the published one")
            new = 5 - len(rows) if path.exists() else 5
            assert "is on origin/main but not in this map" in refused(minted, new)

    def test_map_only_leaves_the_records_alone(self, data):
        records = data.text()
        assert "5 rows, 0 records written" in data.mint(5, "--map-only")
        assert not (data.path / "entry_ids.json.tmp").exists()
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
        assert "0 merged, 1 retired" in minted.mint(0, "--retire", lost)
        assert minted.rows()["conditions", "b" * 32]["retired"] is True
        minted.run("--check")

        minted.write(
            "conditions/player_core/blinded.json", FILES["conditions/player_core/blinded.json"]
        )
        assert "has a record but a retired row" in minted.run("--check", ok=False)
        assert "0 merged, 0 retired" in minted.mint(0)
        row = minted.rows()["conditions", "b" * 32]
        assert row["entry-id"] == lost and "retired" not in row

    def test_a_published_record_can_not_be_retired(self, minted):
        for id_ in (minted.id("spells", SHARED), "nope"):
            assert "not the live row of a lost record" in refused(minted, 0, "--retire", id_)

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

    def test_a_retired_entry_that_returns_under_a_new_game_id(self, minted):
        old = minted.id("conditions", "b" * 32)
        (minted.path / "conditions/player_core/blinded.json").unlink()
        minted.mint(0, "--retire", old)
        self.rename(minted)
        assert "0 minted, 1 moved" in minted.mint(0)
        row = minted.rows()["conditions", "e" * 32]
        assert row["entry-id"] == old and "retired" not in row
        minted.run("--check")

    def test_a_new_game_id_may_be_shared_with_another_type(self, minted):
        ids = {r["entry-id"] for r in minted.rows().values()}
        self.rename(minted, new=SHARED)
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
        last = minted.id("conditions", "f" * 32)
        assert merged == dict.fromkeys((kept, dropped), last)
        minted.run("--check")

        # what they became can be lost too
        (minted.path / "conditions/player_core/stunned.json").unlink()
        minted.aliases()
        minted.mint(0, "--retire", last)
        minted.run("--check")
        minted.mint(0)

        minted.write("conditions/player_core/dazzled.json", record("D", "e" * 32, "Conditions"))
        assert "has a record but a merged row" in refused(minted, 0)

    def test_two_entries_that_become_one_new_entry(self, minted):
        minted.write("conditions/player_core/dazzled.json", record("D", "e" * 32, "Conditions"))
        minted.mint(1)
        first, second = (minted.id("conditions", c * 32) for c in "be")
        for name in ("blinded", "dazzled"):
            (minted.path / f"conditions/player_core/{name}.json").unlink()
        minted.write("conditions/player_core/new.json", record("N", "f" * 32, "Conditions"))
        to_f = [{"type": "conditions", "alias": c * 32, "game-id": "f" * 32} for c in "be"]
        minted.aliases(*to_f)
        assert "0 minted, 1 moved, 1 merged" in minted.mint(0)
        merged = minted.rows()["conditions", "e" * 32]
        assert (minted.id("conditions", "f" * 32), merged["merged_into"]) == (first, first)

        # the entry both became changes its game-id: the merged row stays as it is
        (minted.path / "conditions/player_core/new.json").unlink()
        minted.write("conditions/player_core/newer.json", record("N", "1" * 32, "Conditions"))
        minted.aliases(
            *({**a, "game-id": "1" * 32} for a in to_f),
            {**to_f[0], "alias": "f" * 32, "game-id": "1" * 32},
        )
        assert "0 minted, 1 moved, 0 merged" in minted.mint(0)
        assert minted.id("conditions", "1" * 32) == first
        assert minted.rows()["conditions", "e" * 32] == merged
        assert "not the live row" in refused(minted, 0, "--retire", second)
        minted.run("--check")

    def test_a_map_that_could_not_be_read_back_is_not_written(self):
        row = {"entry-id": "1", "type": "feats", "name": "X", "retired": True}
        with pytest.raises(ei.EntryIdError, match="more than one row"):
            ei.update_map([{**row, "game-id": "a"}, {**row, "game-id": "b"}], {}, [], [], 0)

    def test_a_retired_entry_can_be_merged(self, minted):
        lost, fire = minted.id("conditions", "b" * 32), minted.id("traits", "a" * 32)
        (minted.path / "conditions/player_core/blinded.json").unlink()
        minted.mint(0, "--retire", lost)
        minted.aliases(
            {"type": "traits", "old_type": "conditions", "alias": "b" * 32, "game-id": "a" * 32}
        )
        assert "1 merged, 0 retired" in minted.mint(0)
        row = minted.rows()["conditions", "b" * 32]
        assert row["merged_into"] == fire and "retired" not in row
        assert "0 merged, 0 retired" in minted.mint(0)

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
    @pytest.mark.parametrize(
        "game_obj,folder",
        [
            ("Actions", "actions"),
            ("ArmorGroups", "armor_groups"),
            ("MonsterAbilities", "monster_abilities"),
            ("MonsterFamilies", "monster_families"),
            ("Traits", "traits"),
            ("WeaponGroups", "weapon_groups"),
        ],
    )
    def test_each_kind_of_link(self, game_obj, folder):
        rec = ei.Record("feats", "x", record("X", "e" * 32, "Feats", t=[link("L", "1", game_obj)]))
        assert ei.stamp(rec, {("feats", "e" * 32): "me", (folder, "1"): "it"}) == []
        assert rec.obj["entry-id"] == "me" and rec.obj["t"][0]["entry-id"] == "it"

    @pytest.mark.parametrize("state", [{"retired": True}, {"merged_into": "2"}])
    def test_a_dead_row_is_not_stamped(self, state):
        rec = ei.Record("feats", "x", record("X", "a", "Feats"))
        row = {"entry-id": "1", "type": "feats", "game-id": "a", **state}
        assert ei.stamp_all([rec], [row]) == ([], [(rec, ("feats", "a"))])
        assert "entry-id" not in rec.obj

    def test_a_type_that_is_no_record_directory(self, minted):
        for type_ in ("trait", "blog_images"):
            with pytest.raises(AssertionError, match="not a record directory"):
                ei.read_records(minted.path, [type_])

    def test_a_record_without_a_game_id(self, minted):
        minted.write("traits/player_core/x.json", {"name": "X"})
        with pytest.raises(AssertionError, match="x.json has no game-id"):
            ei.read_records(minted.path, ["traits"])

    def test_one_run_at_a_time(self, minted):
        def read_map(data_dir):
            fd = os.open(data_dir, os.O_RDONLY)
            try:
                with pytest.raises(BlockingIOError):
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            finally:
                os.close(fd)

        with mock.patch.object(ei, "read_map", side_effect=read_map) as called:
            minted.run("--stamp")
        assert called.called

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

        assert "which is no row or a merged one" in self.break_map(minted, change)

    def test_a_merge_into_a_merged_row(self, minted):
        def change(rows):
            rows[0]["merged_into"] = rows[1]["entry-id"]
            rows[1]["merged_into"] = rows[2]["entry-id"]

        assert "which is no row or a merged one" in self.break_map(minted, change)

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
        git(data.path, "commit", "-qam", "REF is no longer HEAD")
        assert "ids compared in 2" in data.run("--check", "--stamp-only", "origin/main")

    @pytest.mark.parametrize(
        "name,obj,problem",
        [
            (
                "traits/player_core/fire.json",
                record("Fire!", "a" * 32, "Traits"),
                "differs from origin/main by more than new entry ids",
            ),
            (
                "traits/bestiary/fire.json",
                record("Fire", "a" * 32, "Traits"),
                "differs from origin/main by more than new entry ids",
            ),
            ("trait.schema.1.1.json", {}, "is changed but is not a record"),
        ],
    )
    def test_any_other_change_fails(self, minted, name, obj, problem):
        minted.write(name, obj)
        minted.run("--stamp")
        out = minted.run("--check", "--stamp-only", "origin/main", ok=False)
        assert f"{name} {problem}" in out

    def test_an_ignored_file_is_not_a_change_and_a_new_type_is(self, minted):
        (minted.path / ".git/info/exclude").write_text("ignored\n")
        (minted.path / "ignored").touch()
        minted.run("--check", "--stamp-only", "origin/main")
        minted.write("feats/player_core/x.json", record("X", "e" * 32, "Feats"))
        minted.mint(1)
        out = minted.run("--check", "--stamp-only", "origin/main", ok=False)
        assert "feats/player_core/x.json differs from origin/main" in out

    def test_a_stray_id_fails_and_a_stamp_removes_it(self, data):
        data.mint(5, "--map-only")
        data.push()
        data.run("--stamp")
        name = "traits/player_core/fire.json"
        good = data.read(name)
        stray = data.read(name)
        stray["sources"][0]["entry-id"] = good["entry-id"]
        data.write(name, stray)
        out = data.run("--check", "--stamp-only", "origin/main", ok=False)
        assert "fire.json: an entry id differs from the map" in out
        data.run("--stamp")
        assert data.read(name) == good

    def test_an_empty_ref_fails(self, minted):
        assert "FAILED" in minted.run("--check", "--stamp-only", "", ok=False)

    def test_a_lost_or_renamed_reprint_fails(self, minted):
        old = minted.path / "monsters/bestiary/servant.json"
        for change in (old.unlink, lambda: old.rename(old.with_name("renamed.json"))):
            change()
            git(minted.path, "add", "-A")
            out = minted.run("--check", "--stamp-only", "origin/main", ok=False)
            assert "monsters/bestiary/servant.json is changed but is not a record" in out
            git(minted.path, "reset", "-q", "--hard")

    def test_a_reformatted_record_fails(self, data):
        data.mint(5, "--map-only")
        data.push()
        data.run("--stamp")
        data.run("--check", "--stamp-only", "origin/main")
        path = data.path / "traits/player_core/fire.json"
        path.write_text(json.dumps(json.loads(path.read_text()), indent=4, sort_keys=True))
        out = data.run("--check", "--stamp-only", "origin/main", ok=False)
        assert "fire.json differs from origin/main by more than new entry ids" in out

    def test_a_changed_record_must_have_the_maps_id(self, data):
        data.mint(5, "--map-only")
        data.push()
        wrong = {**FILES["traits/player_core/fire.json"], "entry-id": "made up"}
        data.write("traits/player_core/fire.json", wrong)
        out = data.run("--check", "--stamp-only", "origin/main", ok=False)
        assert "fire.json: an entry id differs from the map" in out


@pytest.mark.parametrize(
    "args",
    [
        ("--mint",),
        ("--mint", "traits", "--expect-new", "0"),
        ("--mint", "--expect-new", "0", "--stamp-only", "HEAD"),
        ("--check", "--expect-new", "0"),
        ("--check", "traits"),
        ("--stamp", "--retire", "x"),
        ("--stamp", "--map-only"),
        ("--stamp", "--stamp-only", ""),
        ("--stamp", "--mint"),
    ],
)
def test_arguments_that_do_not_go_together(minted, args):
    before = minted.text()
    assert "usage:" in minted.run(*args, ok=False)
    assert minted.text() == before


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
                if entry_id in properties:
                    assert properties[entry_id] == {"type": "string", "format": "uuid"}, name
                    checked += 1
        assert "entry-id" not in schema.get("required", []), name
    assert checked


def test_gear_references_get_the_entry_id_of_their_own_type():
    # Griffon Cane has an Equipment and a Weapons record under one game-id
    # (PFSRD2-Parser-ow0r): entry_type picks the row, so each gets its own id.
    cane, eq, wp = "df658279dbeabe1ecc80f772ec639ef5", str(uuid.uuid4()), str(uuid.uuid4())
    me, rune = str(uuid.uuid4()), str(uuid.uuid4())
    gear = [
        {"name": "griffon cane", "game_id": cane, "entry_type": "equipment", "qty": 1},
        {
            "name": "+1 griffon cane",
            "game_id": cane,
            "entry_type": "weapons",
            "qty": 1,
            "runes": [{"game_id": "a" * 32, "entry_type": "equipment", "grade": 2}],
            "ammunition": [{"name": "darts", "qty": 2, "game_id": cane, "entry_type": "weapons"}],
        },
    ]
    obj = record("Archer", "f" * 32, "Monsters", stat_block={"gear": gear})
    ids = {("monsters", "f" * 32): me, ("equipment", cane): eq, ("weapons", cane): wp}
    ids[("equipment", "a" * 32)] = rune
    assert ei.stamp(ei.Record("monsters", "m.json", obj), ids) == []
    assert gear[0]["entry_id"] == eq and gear[1]["entry_id"] == wp
    assert gear[1]["runes"][0]["entry_id"] == rune
    assert gear[1]["ammunition"][0]["entry_id"] == wp


def test_a_gear_material_gets_its_entry_id():
    # PFSRD2-Parser-ow0r step 2: "+1 cold iron longsword", and a piece's own material
    me, sword, iron, spikes, silver = (str(uuid.uuid4()) for _ in range(5))
    piece = {"name": "spikes", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1}
    piece["material"] = {"game_id": "d" * 32, "entry_type": "equipment"}
    gear = [{"name": "s", "game_id": "a" * 32, "entry_type": "weapons", "qty": 1}]
    gear[0]["material"] = {"game_id": "c" * 32, "entry_type": "equipment", "grade": "low"}
    gear[0]["attached"] = [piece]
    obj = record("Guard", "f" * 32, "Monsters", stat_block={"gear": gear})
    ids = {("monsters", "f" * 32): me, ("weapons", "a" * 32): sword}
    ids |= {("equipment", "c" * 32): iron, ("weapons", "b" * 32): spikes}
    ids |= {("equipment", "d" * 32): silver}
    assert ei.stamp(ei.Record("monsters", "m.json", obj), ids) == []
    assert gear[0]["material"]["entry_id"] == iron and piece["material"]["entry_id"] == silver


def test_an_attached_gear_piece_gets_its_entry_id():
    # PFSRD2-Parser-jnvc: "steel shield with +1 shield spikes"
    me, shield, spikes, rune = (str(uuid.uuid4()) for _ in range(4))
    piece = {"name": "spikes", "game_id": "b" * 32, "entry_type": "weapons", "qty": 1}
    piece["runes"] = [{"game_id": "c" * 32, "entry_type": "equipment", "grade": 2}]
    gear = [{"name": "s", "game_id": "a" * 32, "entry_type": "shields", "qty": 1}]
    gear[0]["attached"] = [piece]
    obj = record("Guard", "f" * 32, "Monsters", stat_block={"gear": gear})
    ids = {("monsters", "f" * 32): me, ("shields", "a" * 32): shield}
    ids |= {("weapons", "b" * 32): spikes, ("equipment", "c" * 32): rune}
    assert ei.stamp(ei.Record("monsters", "m.json", obj), ids) == []
    assert piece["entry_id"] == spikes and piece["runes"][0]["entry_id"] == rune
