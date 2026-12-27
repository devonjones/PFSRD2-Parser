"""reconcile_books: one failing case per input and book check (l6kg.1)."""

import subprocess

import pytest

from pfsrd2 import reconcile_books as books
from pfsrd2.reconcile import _spell_block, aon_newer

B = "PZO12015"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _commit(repo, name="f"):
    (repo / name).write_text(name)
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name)


@pytest.fixture
def repo(tmp_path):
    """A checkout of main level with its origin."""
    origin, work = tmp_path / "origin", tmp_path / "work"
    work.mkdir()
    _git(work, "init", "-q", "-b", "main")
    _commit(work)
    _git(tmp_path, "clone", "-q", "--bare", str(work), str(origin))
    _git(work, "remote", "add", "origin", str(origin))
    _git(work, "fetch", "-q", "origin")
    return work, origin


def test_a_checkout_level_with_origin_main_passes(repo):
    books.check_checkout(str(repo[0]))


def test_a_feature_branch_on_current_origin_main_passes(repo):
    work, _ = repo
    _git(work, "checkout", "-q", "-b", "feature")
    _commit(work, "g")
    books.check_checkout(str(work))


def test_a_directory_that_is_not_a_checkout_is_a_bad_input(tmp_path):
    with pytest.raises(books.BadInput, match="not a git checkout"):
        books.check_checkout(str(tmp_path))


def test_a_failed_fetch_is_a_bad_input(repo):
    work, origin = repo
    _git(work, "remote", "set-url", "origin", str(origin) + ".gone")
    with pytest.raises(books.BadInput, match="fetch failed"):
        books.check_checkout(str(work))


def test_a_stale_checkout_is_a_bad_input(repo, tmp_path):
    work, origin = repo
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(origin), str(other))
    _commit(other, "newer")
    _git(other, "push", "-q", "origin", "main")
    with pytest.raises(books.BadInput, match="does not contain origin/main"):
        books.check_checkout(str(work))


def test_an_old_branch_without_origin_main_is_a_bad_input(repo):
    work, _ = repo
    _git(work, "checkout", "-q", "-b", "old")
    _git(work, "checkout", "-q", "main")
    _commit(work, "newer")
    _git(work, "push", "-q", "origin", "main")
    _git(work, "checkout", "-q", "old")
    with pytest.raises(books.BadInput, match="does not contain origin/main"):
        books.check_checkout(str(work))


def test_checked_in_files_that_differ_from_head_are_a_bad_input(repo):
    work, _ = repo
    (work / books.CHECKED_IN).mkdir()
    _commit(work, f"{books.CHECKED_IN}/x")
    books.check_checked_in(str(work))
    (work / books.CHECKED_IN / "x").write_text("edited")
    with pytest.raises(books.BadInput, match="differs from HEAD"):
        books.check_checked_in(str(work))


def test_a_printings_row_short_of_a_column_is_a_bad_input():
    with pytest.raises(books.BadInput, match="PZO1"):
        books.check_printings([{"code": "PZO1", "aon_source": "X", "pdf_vs_aon_errata": None}])


def test_an_alias_listed_twice_is_a_bad_input():
    rows = [{"alias": "a", "game-id": "x"}, {"alias": "a", "game-id": "y"}]
    with pytest.raises(books.BadInput, match="listed twice"):
        books.check_aliases(rows)


@pytest.mark.parametrize(
    "side, key",
    [("aon", "corpus"), ("aon", "entry-id"), ("corpus", "aonid"), ("corpus", "entry-id")],
)
def test_a_layer_record_carrying_another_side_s_identity_is_a_bad_input(side, key):
    with pytest.raises(books.BadInput, match=key):
        books.check_layer_record(side, "monsters/x.json", {"game-id": "g", key: 1})


def _unmatched(reason, name="Lone"):
    return {"book": B, "creature": name, "reason": reason}


@pytest.mark.parametrize("entries", [[], [_unmatched("aon_title")]])
def test_a_corpus_record_with_no_twin_and_no_no_pair_entry_fails(entries):
    assert list(books.pairing([(B, "Lone", "g")], entries)) == [B]


def test_a_corpus_record_explained_as_not_on_aon_passes_pairing():
    assert books.pairing([(B, "Lone", "g")], [_unmatched("not_on_aon")]) == {}


@pytest.mark.parametrize(
    "now, checked",
    [({"g": "a"}, None), ({"g": "a", "h": "unmatched"}, {"g": "a"}), ({}, {"g": "a"})],
)
def test_a_record_set_missing_or_with_a_new_or_lost_entry_fails(now, checked):
    assert list(books.record_set(B, now, checked)) == [B]


def test_a_matching_record_set_passes():
    assert books.record_set(B, {"g": "a"}, {"g": "a"}) == {}


_ROW = ["g", "text", "a", "b", "corpus", "real_difference"]


@pytest.mark.parametrize("now, checked", [([_ROW], None), ([_ROW, _ROW], [_ROW]), ([], [_ROW])])
def test_a_report_missing_or_with_a_new_or_lost_row_fails(now, checked):
    assert list(books.ratchet(B, now, checked)) == [B]


def test_a_report_tuple_is_the_ratcheted_fields():
    keys = ("game-id", "path", "aon", "corpus", "chosen", "class")
    row = dict(zip(keys, _ROW, strict=True), rule=6)
    assert books.report_tuples([dict(row, ruling=None)]) == [_ROW]


def test_a_ruling_value_over_the_cap_fails_its_book():
    long = {"id": "r", "book": B, "aon": "x" * books.RULING_CAP, "corpus": "y"}
    assert books.ruling_size({1: dict(long, aon="x" * (books.RULING_CAP - 2))}) == {}
    assert list(books.ruling_size({1: long})) == [B]  # 333 characters plus its quotes


def _row(source="Player Core", errata="AoN lists no errata"):
    return {"code": B, "aon_source": source, "pdf_vs_aon_errata": errata}


@pytest.mark.parametrize(
    "row, has_pair, name",
    [
        (None, False, None),
        (_row(source="not in pfsrd2-data sources", errata=""), True, None),
        (_row(errata="unknown: no PDF date"), True, "Player Core"),
        (_row(errata=""), True, "Player Core"),
    ],
)
def test_a_bad_printings_row_fails_its_book(row, has_pair, name):
    assert list(books.printings(B, row, has_pair, name, aon_newer)) == [B]


def test_a_source_file_without_a_name_is_a_bad_input(tmp_path):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "player_core.json").write_text('{"title": "Player Core"}')
    with pytest.raises(books.BadInput, match="player_core.json: no name"):
        books.source_names(str(tmp_path), {B: _row(source="player_core")})


def test_a_printings_row_with_an_empty_errata_cell_is_read():
    row = dict(_TSV_ROW, pdf_vs_aon_errata="")
    assert books.check_printings([row]) == {"PZO1": row}


def test_a_sentinel_row_passes_for_a_book_with_no_pair():
    row = _row(source="not in pfsrd2-data sources", errata="")
    assert books.printings(B, row, False, None, aon_newer) == {}


def test_source_names_read_the_aon_layer_s_source_files(tmp_path):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "player_core.json").write_text('{"name": "Player Core"}')
    rows = {B: _row(source="player_core"), "PZO3": _row(source="not in pfsrd2-data sources")}
    assert books.source_names(str(tmp_path), rows) == {B: "Player Core"}


def test_every_aon_source_that_names_no_source_is_a_bad_input_named_at_once(tmp_path):
    (tmp_path / "sources").mkdir()
    rows = {"PZO2": _row(source="player_core_3"), "PZO3": _row(source="")}
    with pytest.raises(books.BadInput, match="PZO2 'player_core_3', PZO3 ''$"):
        books.source_names(str(tmp_path), rows)


@pytest.mark.parametrize(
    "form",
    [
        "PDF last modified 2024-01-01 after AoN errata 2023-01-01",
        "PDF last modified 2024-01-01 after AoN errata 2023-01-01 (that errata is for the legacy book)",
    ],
)
def test_the_after_forms_are_accepted(form):
    assert aon_newer(form) is False


def test_an_after_form_with_another_note_is_refused():
    with pytest.raises(ValueError):
        aon_newer("PDF last modified 2024-01-01 after AoN errata 2023-01-01 (see notes)")


def test_an_unknown_row_fails_its_book():
    assert list(books.unknown_rows(B, [{"class": "unknown"}])) == [B]
    assert books.unknown_rows(B, [{"class": "real_difference"}]) == {}


def _spells(*blocks):
    lists = [{"level": lv, "spells": [{"name": n} for n in names]} for lv, names in blocks]
    return {"offense": {"spells": [{"name": "Occult Innate Spells", "spell_list": lists}]}}


def test_a_spell_published_at_two_levels_fails_its_book():  # Sprilbrahn
    merged = _spells((4, ["fly"]), (9, ["fly"]))
    out = books.extra_spells(
        B, "g", merged, (_spells((4, ["fly"])), _spells((9, ["fly"]))), _spell_block
    )
    assert list(out) == [B] and any("its sources 1 and 1" in w for w in out[B])


def test_a_spell_published_under_both_names_fails_its_book():  # Pech
    merged = _spells((4, ["shape stone", "stone shape"]))
    aon, corpus = _spells((4, ["shape stone"])), _spells((4, ["stone shape"]))
    out = books.extra_spells(B, "g", merged, (aon, corpus), _spell_block)
    assert list(out) == [B] and "has 2 spells, its sources 1 and 1" in out[B][0]


def test_a_spell_published_twice_in_one_block_fails_its_book():  # Summer Hora Queen
    one = _spells((2, ["speak with animals"]))
    twice = _spells((2, ["speak with animals", "speak with animals"]))
    assert list(books.extra_spells(B, "g", twice, (one, one), _spell_block)) == [B]


def test_a_spell_aon_itself_repeats_passes():  # Ujdavipr's invisibility
    both = _spells((4, ["invisibility"]), (2, ["invisibility"]))
    one = _spells((2, ["invisibility"]))
    assert books.extra_spells(B, "g", both, (both, one), _spell_block) == {}


def _page(web, aonid, title, kind="Monsters"):
    root = web / kind
    root.mkdir(parents=True, exist_ok=True)
    html = f"<html><title>{title} - {kind} - Archives of Nethys</title></html>"
    (root / f"{kind}.aspx.ID_{aonid}.html").write_text(html)


def test_a_not_on_aon_entry_with_an_unparsed_aon_page_fails_its_book(tmp_path):
    _page(tmp_path, 5064, "Spring-heeled Jack")
    pages = books.missing_pages(str(tmp_path), "monsters", {1})
    entry = _unmatched("not_on_aon", name="Spring-Heeled Jack")
    assert list(books.not_on_aon(B, [entry], pages)) == [B]


def test_a_parsed_aon_page_is_not_missing(tmp_path):
    _page(tmp_path, 5064, "Spring-heeled Jack")
    assert books.missing_pages(str(tmp_path), "monsters", {5064}) == {}


def test_b9_reads_hazard_pages(tmp_path):
    _page(tmp_path, 5, "Pit", kind="Hazards")
    assert books.missing_pages(str(tmp_path), "hazards", set()) == {"pit": 5}


def test_missing_pfsrd2_web_pages_are_a_bad_input(tmp_path):
    with pytest.raises(books.BadInput, match="no pfsrd2-web pages"):
        books.missing_pages(str(tmp_path), "npcs", set())


# --- round 1: input checks ---


def test_an_untracked_or_ignored_checked_in_file_is_a_bad_input(repo):
    work, _ = repo
    _git(work, "config", "status.showUntrackedFiles", "no")  # a user config can't hide it
    (work / books.CHECKED_IN / B).mkdir(parents=True)
    (work / books.CHECKED_IN / B / books.RECORD_SET).write_text("{}")
    with pytest.raises(books.BadInput, match="differs from HEAD"):
        books.check_checked_in(str(work))
    (work / ".gitignore").write_text(f"{books.CHECKED_IN}/\n")
    with pytest.raises(books.BadInput, match="differs from HEAD"):
        books.check_checked_in(str(work))


def test_a_dirty_file_outside_the_checked_in_files_passes(repo):
    work, _ = repo
    (work / "f").write_text("edited")
    (work / "new.json").write_text("{}")
    books.check_checked_in(str(work))


def test_a_failing_git_status_is_a_bad_input_with_git_s_message(repo):
    work, _ = repo
    (work / ".git" / "index").write_text("not an index")
    with pytest.raises(books.BadInput, match="git status failed: .*index"):
        books.check_checked_in(str(work))


def test_a_failed_fetch_names_git_s_reason(repo):
    work, origin = repo
    _git(work, "remote", "set-url", "origin", str(origin) + ".gone")
    with pytest.raises(books.BadInput, match="fetch failed: .*gone"):
        books.check_checkout(str(work))


def test_a_layer_inside_another_checkout_is_not_a_checkout(repo):
    work, _ = repo
    (work / "layer").mkdir()
    with pytest.raises(books.BadInput, match="not a git checkout"):
        books.check_checkout(str(work / "layer"))


def test_a_git_call_that_does_not_answer_is_a_bad_input(repo, monkeypatch):
    work, _ = repo
    monkeypatch.setattr(books, "GIT_TIMEOUT", 0.001)
    _git(work, "config", "core.sshCommand", "sleep 5;:")
    _git(work, "remote", "set-url", "origin", "ssh://nowhere.invalid/x")
    with pytest.raises(books.BadInput, match="no answer in"):
        books.check_checkout(str(work))


_TSV_ROW = {"code": "PZO1", "aon_source": "x", "pdf_vs_aon_errata": "AoN lists no errata"}


@pytest.mark.parametrize("column", ["code", "aon_source", "pdf_vs_aon_errata"])
def test_a_printings_row_without_a_column_is_a_bad_input(column):
    row = {k: v for k, v in _TSV_ROW.items() if k != column}
    with pytest.raises(books.BadInput, match=column):
        books.check_printings([row])


def test_a_printings_row_with_extra_columns_is_a_bad_input():
    with pytest.raises(books.BadInput, match="columns"):
        books.check_printings([{**_TSV_ROW, None: ["stray"]}])


def test_a_printings_code_listed_twice_is_a_bad_input():
    with pytest.raises(books.BadInput, match="listed twice"):
        books.check_printings([_TSV_ROW, {**_TSV_ROW, "aon_source": "y"}])


@pytest.mark.parametrize(
    "aliases",
    [
        {},
        {"alias": "a"},
        [{"alias": "a"}],
        [{"game-id": "g"}],
        ["a"],
        [{"alias": ""}],
        [{"alias": ["a"], "game-id": "g"}],
        [{"alias": "a", "game-id": ["g"]}],
    ],
)
def test_an_alias_file_not_of_alias_rows_is_a_bad_input(aliases):
    with pytest.raises(books.BadInput, match="not an alias row"):
        books.check_aliases(aliases)


@pytest.mark.parametrize("ledger", [{}, [], {"entries": {}}, {"entries": ["x"]}])
def test_a_ledger_without_a_list_of_entries_is_a_bad_input(ledger):
    with pytest.raises(books.BadInput, match="no list of entries"):
        books.check_ledger(ledger)


@pytest.mark.parametrize("key", ["book", "creature", "reason"])
def test_an_unmatched_entry_short_of_a_key_is_a_bad_input(key):
    entry = {"id": "u", "field": "identity.unmatched", **_unmatched("not_on_aon")}
    del entry[key]
    with pytest.raises(books.BadInput, match="needs book, creature and reason"):
        books.check_ledger({"entries": [entry]})


@pytest.mark.parametrize(
    "corpus",
    [None, {}, {"book": ""}, {"book": 1}, "PZO12015", ["x"], {"book": "../x"}, {"book": "a\0b"}],
)
def test_a_corpus_record_without_its_book_is_a_bad_input(corpus):
    record = {"game-id": "g", "name": "N"}
    if corpus is not None:
        record["corpus"] = corpus
    with pytest.raises(books.BadInput, match="no corpus.book"):
        books.check_layer_record("corpus", "monsters/x.json", record)


@pytest.mark.parametrize(
    "sources", [None, [], [{}], [{"name": None}], ["Player Core"], "x", {}, [{"name": ["n"]}]]
)
def test_an_aon_record_without_its_source_is_a_bad_input(sources):
    record = {"game-id": "g", "type": "creature"}
    if sources is not None:
        record["sources"] = sources
    with pytest.raises(books.BadInput, match="no sources"):
        books.check_layer_record("aon", "monsters/x.json", record)


@pytest.mark.parametrize("side", ["aon", "corpus"])
@pytest.mark.parametrize("gid", [None, "", ["g"]])
def test_a_layer_record_whose_game_id_is_not_a_name_is_a_bad_input(side, gid):
    record = {
        "type": "source",
        "game-id": gid,
        **({"corpus": {"book": B}} if side == "corpus" else {}),
    }
    with pytest.raises(books.BadInput, match="game-id is not a name"):
        books.check_layer_record(side, "sources/x.json", record)


def test_an_aon_source_record_needs_no_sources():
    books.check_layer_record("aon", "sources/x.json", {"game-id": "g", "type": "source"})


@pytest.mark.parametrize(
    "report, record_set",
    [({}, None), (None, []), ([], []), (None, {"c": ["g"]}), (None, {"c": ""})],
)
def test_checked_in_files_of_the_wrong_shape_are_a_bad_input(report, record_set):
    with pytest.raises(books.BadInput, match="not a"):
        books.check_checked_in_files(B, report, record_set)


# --- round 1: book checks ---


def test_another_book_s_unmatched_entry_does_not_excuse_a_record():
    entry = {**_unmatched("not_on_aon"), "book": "PZO99999"}
    assert list(books.pairing([(B, "Lone", "g")], [entry])) == [B]


def test_a_pair_becoming_unmatched_fails_the_record_set():
    out = books.record_set(B, {"g": books.UNMATCHED}, {"g": "g"})
    assert out == {B: ['record set: new ["g", "unmatched"]', 'record set: lost ["g", "g"]']}


def _ruling_of(side, value):
    other = "aon" if side == "corpus" else "corpus"
    return {("g", "p"): {"id": "r", "book": B, side: value, other: "short"}}


@pytest.mark.parametrize("side", ["aon", "corpus"])
def test_an_over_long_ruling_value_on_either_side_fails(side):
    assert list(books.ruling_size(_ruling_of(side, "x" * books.RULING_CAP))) == [B]


_LONG = "x" * books.RULING_CAP


_HASH = {"sha256": books._digest(_LONG)}


def test_a_long_value_is_ruled_by_its_hash_and_passes_the_size_check():
    assert books.ruling_size(_ruling_of("aon", _HASH)) == {}


def test_a_hash_is_the_sha256_of_compact_sorted_unescaped_json():
    assert books._digest({"b": 1, "a": "é"}) == (
        "aa58fba8483623bed37c1b02edfccbdd9a53123837c20bfa4cb4049993a2872e"
    )


def test_a_hash_matches_its_value_exactly():
    stored = _HASH
    assert books.ruling_value_matches(stored, _LONG)
    assert not books.ruling_value_matches(stored, _LONG[:-1] + "y")
    assert books.ruling_value_matches("short", "short")
    assert not books.ruling_value_matches("short", {"sha256": "short"})


def test_a_hash_is_of_canonical_json_so_key_order_does_not_matter():
    value = {"name": "Wild Gaze", "text": _LONG}
    assert books._digest(value) == books._digest(dict(reversed(list(value.items()))))


@pytest.mark.parametrize(
    "stored",
    [
        {"sha256": "ab"},
        {"sha256": "A" * 64},
        {**_HASH, "note": "x"},
        {"sha256": None},
    ],
)
def test_a_malformed_hash_fails_its_book(stored):
    assert list(books.ruling_size(_ruling_of("corpus", stored))) == [B]
    assert not books.ruling_value_matches(stored, _LONG)


def test_a_hash_for_a_value_under_the_cap_is_needless():
    assert books.needless_hash(_HASH, "short")
    assert books.needless_hash(_HASH, _LONG[:-2])  # exactly at the cap, quotes included
    assert not books.needless_hash(_HASH, _LONG[:-1])
    assert not books.needless_hash(_HASH, _LONG)
    assert not books.needless_hash("short", "short")


def test_the_ruling_cap_counts_characters_not_escapes():
    # RULING_CAP - 2 curly quotes, plus the JSON string's two quote marks, is at the cap
    assert books.ruling_size(_ruling_of("corpus", "\u201c" * (books.RULING_CAP - 2))) == {}


def _holders(*holders):
    return {
        "offense": [
            {"name": n, "spell_list": [{"level": lv, "spells": [{"name": s} for s in ss]}]}
            for n, lv, ss in holders
        ]
    }


def test_each_spell_holder_is_counted_on_its_own():
    aon = _holders(("Arcane Prepared Spells", 1, ["a"]), ("Rituals", 1, ["b", "c"]))
    corpus = _holders(("Arcane Prepared Spells", 1, ["a"]), ("Rituals", 1, ["b", "c"]))
    merged = _holders(("Arcane Prepared Spells", 1, ["a", "c"]), ("Rituals", 1, ["b"]))
    out = books.extra_spells(B, "g", merged, (aon, corpus), _spell_block)
    assert out == {B: ["g: 'Arcane Prepared Spells' (1, '') has 2 spells, its sources 1 and 1"]}


def test_a_repeat_split_over_two_blocks_of_one_key_fails():
    one = _holders(("Rituals", 2, ["a"]))
    split = {"offense": [*one["offense"], *_holders(("Rituals", 2, ["a"]))["offense"]]}
    assert list(books.extra_spells(B, "g", split, (one, one), _spell_block)) == [B]


def test_a_block_where_print_has_more_spells_than_aon_passes():
    aon, corpus = _holders(("Rituals", 2, ["a"])), _holders(("Rituals", 2, ["a", "b"]))
    assert books.extra_spells(B, "g", corpus, (aon, corpus), _spell_block) == {}


def test_spell_holders_whose_names_differ_only_by_quotes_are_one():
    aon = _holders(("Champion's Focus Spells", 1, ["x"]))
    corpus = _holders(("Champion\u2019s Focus Spells", 1, ["x", "y"]))
    published = _holders(("Champion's Focus Spells", 1, ["x", "y"]))
    assert books.extra_spells(B, "g", published, (aon, corpus), _spell_block) == {}


@pytest.mark.parametrize(
    "title, name",
    [
        ("Will-o&rsquo;-Wisp", "Will-O'-Wisp"),
        ("H&#257;rakasura", "H\u0101rakasura"),
        ("Grace &ldquo;The Rhino&rdquo; Owano", "Grace \u201cThe Rhino\u201d Owano"),
        ("Will-o\u2019-Wisp", "Will-o'-Wisp"),
        ("\n  Split\n  Name", "Split\n  Name"),
    ],
)
def test_a_page_title_matches_its_printed_name(tmp_path, title, name):
    _page(tmp_path, 7, title)
    found = books.missing_pages(str(tmp_path), "monsters", set())
    assert list(books.not_on_aon(B, [{"creature": name}], found)) == [B]


def test_a_page_with_no_title_is_a_bad_input(tmp_path):
    root = tmp_path / "Monsters"
    root.mkdir()
    (root / "Monsters.aspx.ID_7.html").write_text("<html>no title</html>")
    with pytest.raises(books.BadInput, match="no '<title>Name - '"):
        books.missing_pages(str(tmp_path), "monsters", set())


def test_a_page_with_a_stray_byte_is_still_read(tmp_path):
    root = tmp_path / "Monsters"
    root.mkdir()
    (root / "Monsters.aspx.ID_7.html").write_bytes(b"<title>Lone \xff - Monsters</title>")
    assert books.missing_pages(str(tmp_path), "monsters", set()) == {"lone \ufffd": 7}


# --- round 2 ---


def test_a_title_without_a_dash_is_a_bad_input_though_the_body_has_one(tmp_path):
    root = tmp_path / "Monsters"
    root.mkdir()
    (root / "Monsters.aspx.ID_7.html").write_text("<title>Foo</title>\n<body>AC 1 - 2</body>")
    with pytest.raises(books.BadInput, match="no '<title>Name - '"):
        books.missing_pages(str(tmp_path), "monsters", set())


@pytest.mark.parametrize("quote", ["\u2018", "\u2019"])
def test_a_not_on_aon_entry_matches_its_page_whatever_its_quotes(tmp_path, quote):
    _page(tmp_path, 7, "Ja'far")
    pages = books.missing_pages(str(tmp_path), "monsters", set())
    entry = _unmatched("not_on_aon", name=f"Ja{quote}far")
    assert list(books.not_on_aon(B, [entry], pages)) == [B]


def test_b8_lists_failing_blocks_in_key_order():
    record = {"name": "H", "spell_list": [{"k": k, "spells": [{"name": k}]} for k in "ba"]}
    whys = books.extra_spells(B, "g", record, ({}, {}), lambda h, b: (h["name"], b["k"]))[B]
    assert [w.split()[2] for w in whys[:2]] == ["('a',)", "('b',)"]


@pytest.mark.parametrize("form", ["link", "relative", "slash"])
def test_a_layer_named_through_a_link_a_relative_path_or_a_slash_passes(
    repo, tmp_path, monkeypatch, form
):
    work, _ = repo
    (tmp_path / "link").symlink_to(work)
    monkeypatch.chdir(tmp_path)
    books.check_checkout({"link": "link", "relative": "work", "slash": f"{work}/"}[form])


def test_an_inherited_git_dir_does_not_point_git_at_another_repo(repo, tmp_path, monkeypatch):
    work, _ = repo
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("GIT_DIR", str(work / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(plain))
    with pytest.raises(books.BadInput, match="not a git checkout"):
        books.check_checkout(str(plain))


def test_a_fetch_runs_with_no_prompt(repo, tmp_path):
    work, _ = repo
    seen, ssh = tmp_path / "seen", tmp_path / "ssh"
    ssh.write_text(f'#!/bin/sh\necho "prompt=$GIT_TERMINAL_PROMPT" > {seen}\nexit 1\n')
    ssh.chmod(0o755)
    _git(work, "config", "core.sshCommand", str(ssh))
    _git(work, "remote", "set-url", "origin", "ssh://nowhere.invalid/x")
    with pytest.raises(books.BadInput, match="git fetch failed"):
        books.check_checkout(str(work))
    assert seen.read_text() == "prompt=0\n"


def test_git_reads_no_stdin_and_keeps_the_caller_s_environment(repo, monkeypatch):
    # git hands ssh its own pipe, so git's stdin can't be seen from a remote
    calls, run = [], subprocess.run
    monkeypatch.setattr(books.subprocess, "run", lambda *a, **kw: calls.append(kw) or run(*a, **kw))
    monkeypatch.setenv("PFSRD2_PROBE", "kept")
    books.check_checkout(str(repo[0]))
    assert all(kw["stdin"] is subprocess.DEVNULL for kw in calls)
    assert all(kw["env"]["PFSRD2_PROBE"] == "kept" for kw in calls)


# --- round 3 ---


@pytest.mark.parametrize("name", [None, "", ["x"]])
def test_a_corpus_record_whose_name_is_not_a_name_is_a_bad_input(name):
    record = {"game-id": "g", "corpus": {"book": B}, "name": name}
    with pytest.raises(books.BadInput, match="no name"):
        books.check_layer_record("corpus", "monsters/x.json", record)


def test_a_corpus_record_needs_no_sources():
    record = {"game-id": "g", "corpus": {"book": B}, "name": "N", "sources": []}
    books.check_layer_record("corpus", "monsters/x.json", record)


@pytest.mark.parametrize(
    "ledger",
    [
        {"entries": [{}, "x"]},
        {
            "entries": [
                _unmatched("combined_block") | {"book": ["B"], "field": "identity.unmatched"}
            ]
        },
    ],
)
def test_a_ledger_with_a_bad_entry_after_a_good_one_is_a_bad_input(ledger):
    with pytest.raises(books.BadInput, match="ledger"):
        books.check_ledger(ledger)


@pytest.mark.parametrize("text", ['{"name": ["n"]}', "{"])
def test_a_source_file_with_a_bad_name_or_no_json_is_a_bad_input(tmp_path, text):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "player_core.json").write_text(text)
    with pytest.raises(books.BadInput, match="player_core.json"):
        books.source_names(str(tmp_path), {B: _row(source="player_core")})


def test_a_git_work_tree_set_alone_does_not_move_git(repo, tmp_path, monkeypatch):
    work, _ = repo
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    books.check_checkout(str(work))


def test_an_inherited_index_file_does_not_dirty_a_clean_checkout(repo, tmp_path, monkeypatch):
    work, _ = repo
    (work / "reconcile").mkdir()
    _commit(work, "reconcile/r.json")
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "other-index"))
    books.check_checked_in(str(work))


def test_git_s_own_local_env_list_is_dropped():
    found = subprocess.run(
        ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True
    )
    assert set(found.stdout.split()) <= books._GIT_LOCAL_ENV


def test_a_difference_in_key_order_alone_is_no_difference():
    assert books.ratchet(B, [[{"a": 1, "b": 2}]], [[{"b": 2, "a": 1}]]) == {}


def test_differences_are_listed_in_order_and_each_repeat_counts():
    now, then = [["b"], ["a"], ["a"]], [["d"], ["c"], ["c"]]
    assert books.ratchet(B, now, then)[B] == [
        'report: new ["a"]',
        'report: new ["a"]',
        'report: new ["b"]',
        'report: lost ["c"]',
        'report: lost ["c"]',
        'report: lost ["d"]',
    ]


def test_report_tuples_are_sorted():
    keys = ("game-id", "path", "aon", "corpus", "chosen", "class")
    rows = [dict.fromkeys(keys, v) for v in ("b", "a")]
    assert books.report_tuples(rows) == [["a"] * 6, ["b"] * 6]
    rows = [dict(rows[0], corpus=v) for v in ("x", None)]  # None and a str don't compare
    assert [t[3] for t in books.report_tuples(rows)] == ["x", None]


def test_b8_lists_failing_blocks_by_key_repr_and_states_the_totals():
    record = {"name": "H", "spell_list": [{"k": k, "spells": [{"name": "s"}]} for k in (2, 10)]}
    a = {"name": "H", "spell_list": [{"k": 99, "spells": [{"name": "s"}]}]}
    whys = books.extra_spells(B, "g", record, (a, {}), lambda h, b: (h["name"], b["k"]))[B]
    assert whys == [
        "g: 'H' (10,) has 1 spells, its sources 0 and 0",
        "g: 'H' (2,) has 1 spells, its sources 0 and 0",
        "g: 2 spells published, its sources 1 and 0",
    ]


def test_a_web_file_that_is_not_a_page_is_skipped(tmp_path):
    _page(tmp_path, 7, "Lone")
    (tmp_path / "Monsters" / "Monsters.aspx.Letter_A.html").write_text("<title>A - x</title>")
    assert books.missing_pages(str(tmp_path), "monsters", set()) == {"lone": 7}


def test_b9_for_a_type_it_has_no_pages_for_is_a_bad_input(tmp_path):
    with pytest.raises(books.BadInput, match="no pfsrd2-web pages for afflictions"):
        books.missing_pages(str(tmp_path), "afflictions", set())


def test_a_spell_block_with_null_spells_counts_none():
    record = {"name": "H", "spell_list": [{"k": 1, "spells": None}]}
    assert books.extra_spells(B, "g", record, (record, record), lambda h, b: (b["k"],)) == {}
