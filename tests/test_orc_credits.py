"""ORC credits the licence store lacks come from overrides/orc_credits.json (PFSRD2-Parser-p30f)."""

import json

import pytest

import pfsrd2.license as lic

BLOG_POST = "Foolish Housekeeping and Other Articles"


@pytest.fixture
def store(tmp_path, monkeypatch):
    def make(*sections):
        path = tmp_path / "open_game_license_version_10a.json"
        path.write_text(json.dumps({"sections": list(sections)}))
        monkeypatch.setattr(lic, "get_db_path", lambda _name: str(path))

    return make


def _credits(license):
    return license["sections"][0]["sections"]


def test_an_override_fills_a_source_the_store_lacks(store, capsys):
    store({"name": "Monster Core", "type": "section", "text": "MC"})
    [credit] = _credits(lic.get_orc_license([{"name": "Feybound"}]))
    assert credit["name"] == "Feybound"
    assert credit["text"].startswith(
        "<b><i>Pathfinder Feybound</i></b> © 2026 Paizo Inc., Authors:"
    )
    assert credit["text"].endswith("and Linda Zayas-Palmer")
    assert "evidence" not in credit
    assert capsys.readouterr().out == ""


def test_the_store_wins_when_it_has_the_source(store):
    store({"name": "Feybound", "type": "section", "text": "from the store"})
    [credit] = _credits(lic.get_orc_license([{"name": "Feybound"}]))
    assert credit["text"] == "from the store"


def test_a_source_in_neither_still_warns(store, capsys):
    store()
    assert _credits(lic.get_orc_license([{"name": "No Such Book"}])) == []
    out = capsys.readouterr().out
    assert "Source not found in license: No Such Book" in out
    assert "Could not find source in license: No Such Book" in out


def test_every_credit_is_store_shaped_with_evidence():
    with open(lic.ORC_CREDITS, encoding="utf-8") as f:
        raw = json.load(f)["credits"]
    assert {c["name"] for c in raw} == {
        "Dark Archive (Remastered)",
        "Feybound",
        BLOG_POST,
        "High Seas",
        "Impossible Magic",
    }
    for c in raw:
        assert set(c) == {"name", "type", "text", "evidence"} and c["type"] == "section"
        assert lic.source_is_orc(c["name"])  # else the credit is never used
        if c["name"] == BLOG_POST:
            continue
        line = "Lost Omens " if c["name"] == "High Seas" else ""
        assert c["text"].startswith(f"<b><i>Pathfinder {line}{c['name']}</i></b> © ")
        assert "Reserved Material" not in c["text"]


def test_the_blog_post_has_the_credit_devon_decided(store):
    """It prints no ORC notice, so its credit has the form of our other blog credits."""
    store()
    [credit] = _credits(lic.get_orc_license([{"name": BLOG_POST}]))
    assert credit == {
        "name": BLOG_POST,
        "type": "section",
        "text": "<b><i>Pathfinder Blog</i></b> © 2025, Paizo Inc.; Authors: Felix Dritz,"
        " Eleanor Ferron, Ivis Flanagan, Maryssa Mari, Shay Snow.",
    }
    with open(lic.ORC_CREDITS, encoding="utf-8") as f:
        raw = json.load(f)
    [entry] = [c for c in raw["credits"] if c["name"] == BLOG_POST]
    for text in (raw["_doc"], entry["evidence"]):
        assert "bd_521Studios-dlqo9" in text
