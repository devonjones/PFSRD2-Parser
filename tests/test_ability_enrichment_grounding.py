"""Numbers an LLM returns must occur in the text it was given.

PFSRD2-Parser-l59s: extract_dc_llm returned "DC 30 basic Reflex" -- character for
character its own few-shot example in DC_PROMPT -- for the adamantine dragon's
Repelling Blast, whose text says only "a basic Reflex save of the same DC". The
string "DC 30" occurs nowhere on that source page. The value was indistinguishable
from real game data and took a corpus sweep to find.

The prompt ALREADY tells the model not to extract a DC that refers to another
creature's, so this is not a prompting problem and better wording will not close
it. The guard is deterministic instead: a model cannot invent a number that is
already in its input.
"""

import json

import pytest

from pfsrd2.ability_enrichment import (
    FlagTarget,
    reject_if_ungrounded,
    rejection_reason,
)
from pfsrd2.ability_enrichment import (
    a_number_the_source_never_published as ungrounded,
)

REPELLING_BLAST = (
    "The dragon expels scales from their body in a 50-foot emanation. Creatures "
    "in the area take slashing damage equal to the dragon's Avalanche Breath "
    "(with a basic Reflex save of the same DC)."
)
A_REAL_SAVE = (
    "Each creature must attempt a DC 32 Fortitude save or take 4d6+2 poison "
    "damage and 1d6 persistent fire damage."
)


class TestUngroundedNumbers:
    def test_the_l59s_case_is_caught(self):
        assert (
            ungrounded(
                [{"dc": 30, "save_type": "Ref", "text": "DC 30 basic Reflex"}],
                REPELLING_BLAST,
            )
            == "30"
        )

    def test_a_number_the_text_does_state_is_accepted(self):
        assert ungrounded([{"range": 50, "text": "50 feet"}], REPELLING_BLAST) is None
        assert ungrounded([{"dc": 32, "text": "DC 32 Fortitude"}], A_REAL_SAVE) is None

    def test_dice_are_matched_whole(self):
        # The first version of this guard split "4d6+2" into 4, 6 and 2 and then
        # looked for a bare 4. In "4d6" the digit is followed by a word
        # character, so there is no word boundary and EVERY dice formula read as
        # ungrounded.
        assert ungrounded([{"formula": "4d6+2"}], A_REAL_SAVE) is None
        assert ungrounded([{"formula": "1d6"}], A_REAL_SAVE) is None

    def test_dice_the_text_does_not_state_are_caught(self):
        assert ungrounded([{"formula": "9d6"}], A_REAL_SAVE) == "9d6"

    def test_a_bare_number_is_not_grounded_by_a_longer_one(self):
        # "5" must not be satisfied by the "50" in "50-foot emanation".
        assert ungrounded([{"dc": 5, "text": "DC 5"}], REPELLING_BLAST) == "5"

    def test_words_are_not_checked_only_digits(self):
        # A model may legitimately normalise a damage type or save name; those
        # are not what it fabricates. Only numbers are checked.
        assert ungrounded([{"formula": "4d6+2", "damage_type": "void"}], A_REAL_SAVE) is None

    def test_nothing_extracted_is_not_a_violation(self):
        assert ungrounded(None, A_REAL_SAVE) is None
        assert ungrounded([], A_REAL_SAVE) is None


_OPEN_DBS = []


def _memory_db(name):
    """An in-memory enrichment DB, closed by _close_dbs however the test ends.

    Three hand-rolled copies of this returned a connection that the test closed
    on its last line, so an assertion failure leaked it. In-memory connections
    are cheap, but a helper whose cleanup only runs on the happy path is the
    wrong shape to copy.
    """
    from pfsrd2.sql.enrichment import get_enrichment_db_connection
    from pfsrd2.sql.enrichment.queries import insert_ability_record

    conn = get_enrichment_db_connection(":memory:")
    _OPEN_DBS.append(conn)
    curs = conn.cursor()
    return conn, curs, insert_ability_record(curs, name, "hash-1", "{}")


@pytest.fixture(autouse=True)
def _close_dbs():
    """Close every _memory_db connection, pass or fail."""
    yield
    while _OPEN_DBS:
        _OPEN_DBS.pop().close()


class TestTheRejectPathActuallyRejects:
    """The guard's *effect*, not just its predicate.

    PFSRD2-Parser-l59s. Round 3 found this branch had zero coverage: mutations
    that never rejected, that logged and then assigned anyway, and that silenced
    the warning ALL left the suite green. The predicate was tested; what the
    caller does with it was not.
    """

    UNGROUNDED = [{"dc": 30, "save_type": "Ref", "text": "DC 30 basic Reflex"}]
    SOURCE = "Creatures take slashing damage (with a basic Reflex save of the same DC)."

    def _run(self, monkeypatch, llm_result):
        """Drive _try_inline_enrich with a stubbed extractor and a fake cursor."""
        import pfsrd2.ability_enrichment as ae

        marked = []
        monkeypatch.setattr(
            ae,
            "extract_all",
            lambda j: (json.loads(j) if isinstance(j, str) else dict(j), ["dc"]),
        )
        monkeypatch.setattr(ae, "update_enriched_json", lambda *a, **k: None)
        monkeypatch.setattr(ae, "add_review_reason", lambda c, i, r, **kw: marked.append((i, r)))
        # Stub through the routing table, not a named extractor. Twice a
        # stub named the extractor production had just stopped calling (dc
        # moved to constrained decoding, then back): the stub went inert, the
        # real extractor ran, and the test passed only on a warm LLM cache.
        # Which function dc routes to is pinned by TestEachFieldUsesItsExtractor.
        monkeypatch.setattr(
            ae,
            "llm_extractors",
            lambda: {"dc": (lambda name, text, model=None: llm_result, "saving_throw")},
        )
        raw = json.dumps({"name": "Repelling Blast", "text": self.SOURCE, "type": "ability"})
        out = ae._try_inline_enrich(object(), 17662, raw)
        return json.loads(out) if out else None, marked

    def test_an_ungrounded_value_is_not_assigned(self, monkeypatch, capsys):
        result, marked = self._run(monkeypatch, self.UNGROUNDED)
        assert not (result or {}).get(
            "saving_throw"
        ), "a number absent from the ability text must not reach the record"
        assert "REJECTED" in capsys.readouterr().err
        assert marked, "the rejection must be durable, not only on stderr"
        assert "l59s" in marked[0][1]

    def test_a_grounded_value_is_assigned(self, monkeypatch):
        # Same path, a number the text does state -- proves the reject branch is
        # selective rather than always-on.
        import pfsrd2.ability_enrichment as ae

        marked = []
        monkeypatch.setattr(
            ae,
            "extract_all",
            lambda j: (json.loads(j) if isinstance(j, str) else dict(j), ["dc"]),
        )
        monkeypatch.setattr(ae, "update_enriched_json", lambda *a, **k: None)
        monkeypatch.setattr(ae, "add_review_reason", lambda c, i, r, **kw: marked.append((i, r)))
        # Through the routing table, as _run above does, so it cannot go inert.
        monkeypatch.setattr(
            ae,
            "llm_extractors",
            lambda: {
                "dc": (
                    lambda n, t, model=None: [{"dc": 25, "text": "DC 25 basic Reflex"}],
                    "saving_throw",
                )
            },
        )
        raw = json.dumps(
            {
                "name": "Fling Foe",
                "text": "The creature takes damage (DC 25 basic Fortitude save).",
                "type": "ability",
            }
        )
        out = ae._try_inline_enrich(object(), 1, raw)
        assert json.loads(out)["saving_throw"][0]["dc"] == 25
        assert marked == []


class TestTheRejectionCanBeRequeued:
    """A flagged record is re-queued by substring-matching its review_reason
    against run_llm's --llm-type. A reason that does not contain the type is a
    record nothing will ever pick up again -- and because the row is also
    cached, nothing will re-derive it either. Nine real saving_throw rows were
    parked exactly that way.
    """

    def test_a_field_whose_type_is_spelled_differently_still_names_the_type(self):
        reason = rejection_reason("saving_throw", "DC 20")
        assert "dc" in reason
        assert "saving_throw" in reason

    def test_every_extractor_field_produces_a_requeueable_reason(self):
        # Three of the four rows used to be unfalsifiable: the field name is
        # already in the reason, so for damage/area/frequency the assertion
        # held no matter what the map said. Checking the "--llm-type <x>"
        # marker instead makes every row depend on the mapping.
        for field, llm_type in (
            ("damage", "damage"),
            ("saving_throw", "dc"),
            ("area", "area"),
            ("frequency", "frequency"),
        ):
            assert f"--llm-type {llm_type}" in rejection_reason(field, "9d9")

    def test_the_map_is_derived_from_one_table_not_retyped(self):
        # A fifth extractor added without a mapping would park its rejections
        # forever, so the two directions must come from one source. They used
        # to be three hand-written copies that agreed by coincidence: dc fills
        # saving_throw, and the other three are spelled the same on both sides,
        # so a wrong entry would only ever show up as a stuck record.
        from pfsrd2.ability_enrichment import _LLM_TYPE_OF_FIELD, LLM_TYPE_FIELDS

        assert {f: t for t, f in LLM_TYPE_FIELDS.items()} == _LLM_TYPE_OF_FIELD
        assert LLM_TYPE_FIELDS["dc"] == "saving_throw"


class TestTheNumberIsMatchedWhole:
    """Both boundaries and the sign normalisation, each pinned separately.

    Every one of these was a real bug in the first version of the guard, found
    by measuring the corpus rather than by reading the regex: without them the
    guard either rejected every dice formula it saw or accepted numbers the
    source never wrote.
    """

    def test_a_number_is_not_grounded_by_a_longer_one_ending_in_it(self):
        # "20" occurs inside "120", but the source never says 20.
        assert ungrounded({"dc": 20}, "a cone 120 feet long") == "20"

    def test_a_number_is_not_grounded_by_a_longer_one_starting_with_it(self):
        assert ungrounded({"dc": 20}, "a cone 201 feet long") == "20"

    def test_a_dice_formula_is_not_grounded_by_a_longer_one(self):
        assert ungrounded({"damage": "1d6"}, "takes 11d6 fire damage") == "1d6"

    def test_spacing_around_a_sign_does_not_make_a_formula_ungrounded(self):
        # The source pretty-prints "4d6 + 2"; the extractor returns "4d6+2".
        # Without normalising the source, every signed formula read as
        # invented and the guard rejected real data.
        assert ungrounded({"damage": "4d6+2"}, "takes 4d6 + 2 slashing") is None

    def test_an_en_dash_penalty_grounds_its_ascii_formula(self):
        assert ungrounded({"damage": "1d10-1"}, "Damage 1d10\u20131 piercing") is None

    def test_a_non_ascii_character_is_not_read_as_digits(self):
        # json.dumps escapes non-ASCII unless ensure_ascii=False, and an en-dash
        # becomes \u2013 -- whose digits the number regex then reads as "20132",
        # a value no source could ever contain. Every record with a dash in its
        # extracted text would be rejected as fabricated. This was found by
        # measurement, not by reading the line.
        assert ungrounded({"damage": "1\u20132 fire"}, "takes 1-2 fire damage") is None

    def test_a_grounded_formula_passes(self):
        assert ungrounded({"damage": "2d10+9"}, "takes 2d10+9 piercing") is None

    def test_the_d_in_the_lookbehind_is_load_bearing(self):
        # The lookbehind excludes a preceding "d" as well as a digit. Without
        # it, the bare number 6 would be grounded by the "6" inside "1d6" --
        # which is how a fabricated DC 6 could read as published.
        assert ungrounded({"dc": 6}, "takes 1d6 fire damage") == "6"

    def test_a_negative_modifier_is_normalised_too(self):
        # The sign normalisation strips spaces around BOTH signs. Only "+" was
        # pinned, so dropping "-" from the character class cost nothing.
        assert ungrounded({"damage": "4d6-1"}, "takes 4d6 - 1 slashing") is None


class TestRejectIfUngrounded:
    """The single shared copy of the guard, which both LLM paths now call.

    Driven against a real in-memory enrichment DB rather than a stub cursor:
    the behaviour that matters here is what lands in review_reason, and a stub
    that just records calls cannot see it.
    """

    def _db(self):
        return _memory_db("Test Ability")

    def _reason(self, curs, ability_id):
        curs.execute(
            "SELECT review_reason FROM ability_records WHERE ability_id = ?",
            (ability_id,),
        )
        row = curs.fetchone()
        return row["review_reason"] if isinstance(row, dict) else row[0]

    def test_an_invented_number_is_rejected_and_flagged(self, capsys):
        conn, curs, aid = self._db()
        assert reject_if_ungrounded(
            {"dc": 30}, "a basic Reflex save", "saving_throw", FlagTarget(curs, aid, "X")
        )
        assert "dc" in self._reason(curs, aid)
        assert "REJECTED" in capsys.readouterr().err

    def test_a_grounded_number_is_not_rejected_and_nothing_is_flagged(self, capsys):
        conn, curs, aid = self._db()
        assert not reject_if_ungrounded(
            {"damage": "2d6"}, "takes 2d6 fire", "damage", FlagTarget(curs, aid, "X")
        )
        assert self._reason(curs, aid) is None
        assert capsys.readouterr().err == ""

    def test_a_dry_run_warns_without_writing(self, capsys):
        # The CLI passes mark=not args.dry_run. A dry run that wrote to the DB
        # would be the opposite of what the flag promises.
        conn, curs, aid = self._db()
        assert reject_if_ungrounded(
            {"dc": 30},
            "a basic Reflex save",
            "saving_throw",
            FlagTarget(curs, aid, "X"),
            mark=False,
        )
        assert self._reason(curs, aid) is None
        assert "REJECTED" in capsys.readouterr().err

    def test_a_second_rejection_does_not_de_queue_the_first(self):
        # The bug this replaced. mark_needs_review REPLACES review_reason, and
        # bin/pf2_enrich_abilities selects records by substring-matching that
        # reason against --llm-type. So a record rejected for damage and then
        # for dc kept only the dc reason and silently fell out of the damage
        # queue -- with its damage value already cleared, nothing would ever
        # re-derive it.
        conn, curs, aid = self._db()
        reject_if_ungrounded(
            {"damage": "9d9"}, "no dice here", "damage", FlagTarget(curs, aid, "X")
        )
        reject_if_ungrounded({"dc": 30}, "no dice here", "saving_throw", FlagTarget(curs, aid, "X"))
        reason = self._reason(curs, aid)
        assert "damage" in reason
        assert "dc" in reason

    def test_the_same_rejection_twice_does_not_grow_the_reason(self):
        conn, curs, aid = self._db()
        reject_if_ungrounded(
            {"damage": "9d9"}, "no dice here", "damage", FlagTarget(curs, aid, "X")
        )
        once = self._reason(curs, aid)
        reject_if_ungrounded(
            {"damage": "9d9"}, "no dice here", "damage", FlagTarget(curs, aid, "X")
        )
        assert self._reason(curs, aid) == once


class TestReasonsSurviveOtherPasses:
    """A reason is the queue. Anything that rewrites it can de-queue a record.

    The l59s rejection reason is what makes a cleared record selectable again,
    so every other pass that touches review_reason has to leave it alone. Two
    did not: the regex pass replaced the whole string, and the resolve path
    rebuilt it from the "unextracted:" clause only.
    """

    def _db(self):
        return _memory_db("A")

    def _reason(self, curs, aid):
        curs.execute("SELECT review_reason FROM ability_records WHERE ability_id = ?", (aid,))
        return curs.fetchone()["review_reason"]

    def test_a_later_flag_does_not_replace_an_l59s_reason(self):
        from pfsrd2.sql.enrichment.queries import add_review_reason

        conn, curs, aid = self._db()
        add_review_reason(curs, aid, rejection_reason("damage", "9d9"))
        add_review_reason(curs, aid, "unextracted: dc(1)")
        reason = self._reason(curs, aid)
        assert "--llm-type damage" in reason, "the l59s reason must survive"
        assert "unextracted: dc(1)" in reason


class TestAddReviewReasonIsClauseWise:
    """The reason is the queue key, so how it merges is load-bearing."""

    def _db(self):
        return _memory_db("A")

    def _reason(self, curs, aid):
        curs.execute("SELECT review_reason FROM ability_records WHERE ability_id = ?", (aid,))
        return curs.fetchone()["review_reason"]

    def test_a_narrowed_reason_replaces_the_wider_one(self):
        # A reason is the CURRENT STATE of each kind of finding, not a log.
        #
        # A substring test dropped the narrowed reason and kept the stale wider
        # one. Appending instead kept both -- so the record stayed queued for a
        # type it no longer missed, forever, and the string only grew. An
        # earlier version of this test asserted the two-clause state was
        # correct, which enshrined the second bug rather than catching it.
        from pfsrd2.sql.enrichment.queries import add_review_reason

        conn, curs, aid = self._db()
        add_review_reason(curs, aid, "unextracted: dc(1), damage(2)", supersedes="unextracted:")
        add_review_reason(curs, aid, "unextracted: dc(1)", supersedes="unextracted:")
        assert self._reason(curs, aid) == "unextracted: dc(1)"

    def test_a_clause_of_a_DIFFERENT_kind_is_kept_alongside(self):
        from pfsrd2.ability_enrichment import rejection_reason
        from pfsrd2.sql.enrichment.queries import add_review_reason

        conn, curs, aid = self._db()
        from pfsrd2.ability_enrichment import rejection_supersedes

        add_review_reason(curs, aid, "unextracted: dc(1)", supersedes="unextracted:")
        add_review_reason(
            curs,
            aid,
            rejection_reason("damage", "9d9"),
            supersedes=rejection_supersedes("damage"),
        )
        add_review_reason(curs, aid, "unextracted: area(1)", supersedes="unextracted:")
        reason = self._reason(curs, aid)
        assert "--llm-type damage" in reason, "the l59s clause must survive"
        assert "area(1)" in reason
        assert "dc(1)" not in reason, "the superseded unextracted clause must go"

    def test_an_identical_clause_is_still_deduped(self):
        from pfsrd2.sql.enrichment.queries import add_review_reason

        conn, curs, aid = self._db()
        add_review_reason(curs, aid, "unextracted: dc(1)")
        add_review_reason(curs, aid, "unextracted: dc(1)")
        assert self._reason(curs, aid) == "unextracted: dc(1)"

    def test_a_missing_record_raises_rather_than_silently_doing_nothing(self):
        # A wrong ability_id used to be a no-op UPDATE: the caller believed it
        # had flagged a record and nothing was flagged.
        import pytest

        from pfsrd2.sql.enrichment.queries import add_review_reason

        conn, curs, _ = self._db()
        with pytest.raises(ValueError, match="no ability_record"):
            add_review_reason(curs, 999999, "unextracted: dc(1)")


class TestFlagTargetFieldOrder:
    """The order is not self-evident and every call site builds it positionally.

    Before add_review_reason started raising, a mis-ordered tuple was a silent
    no-op UPDATE -- the caller believed it had flagged a record and nothing was
    flagged. A swap is now loud, but only if something checks the slots.
    """

    def test_the_fields_land_in_the_documented_slots(self):
        target = FlagTarget("CURSOR", 42, "Ability Name")
        assert target.cursor == "CURSOR"
        assert target.ability_id == 42
        assert target.name == "Ability Name"

    def test_a_swapped_target_fails_loudly_rather_than_silently(self):
        conn, curs, aid = _memory_db("A")
        with pytest.raises((ValueError, TypeError)):
            reject_if_ungrounded(
                {"dc": 30},
                "a basic Reflex save",
                "saving_throw",
                FlagTarget(curs, "A", aid),  # name and ability_id transposed
            )


class TestASpelledOutNumberIsGrounded:
    """AoN writes small counts as words, and the guard reads digits.

    harrow_reader's Read the Harrow says "up to five readings per day"; the
    model answered "5 times per day" and the digits-only guard called it
    fabricated, which cost the published frequency. Found by reading the data
    diff, not by reasoning about the regex.

    Measured over all 63 recorded rejections this was the ONLY false positive
    -- 53 dice, 9 scalars genuinely absent -- so the widening has to stay
    narrow enough that the other 62 still reject.
    """

    def test_the_word_form_grounds_the_digit(self):
        assert (
            ungrounded(
                {"frequency": "5 times per day"},
                "The harrow reader can conduct up to five readings per day.",
            )
            is None
        )

    def test_once_and_twice_count_as_word_forms(self):
        assert ungrounded({"frequency": "1 per day"}, "can do this once per day") is None
        assert ungrounded({"frequency": "2 per day"}, "can do this twice per day") is None

    def test_a_word_does_not_ground_a_DIFFERENT_number(self):
        assert (
            ungrounded(
                {"frequency": "7 times per day"},
                "The harrow reader can conduct up to five readings per day.",
            )
            == "7"
        )

    def test_dice_are_never_word_grounded(self):
        # "one creature" must not ground the 1 inside 1d6 -- the source says
        # "one" constantly for unrelated reasons.
        #
        # What makes this hold is that _A_NUMBER emits a "d" only from its dice
        # branch, so "1d6" arrives whole and looks up nothing in _NUMBER_WORDS.
        # It is NOT held by an explicit dice check: one used to exist, was
        # measurably dead, and would not have fired on "1" and "6" if the
        # tokenizer ever regressed to splitting them.
        assert ungrounded({"damage": "1d6"}, "one creature takes damage") == "1d6"

    def test_no_number_word_key_contains_a_dice_marker(self):
        # The invariant the test above actually depends on. A scalar key with a
        # "d" in it would let a dice expression reach the word table.
        from pfsrd2.ability_enrichment import _NUMBER_WORDS

        assert all("d" not in key for key in _NUMBER_WORDS)

    def test_an_unlisted_number_is_not_word_grounded(self):
        # The table only covers what AoN actually spells out. Inventing
        # coverage for text that does not exist widens the guard for nothing.
        assert ungrounded({"dc": 50}, "fifty feet away") == "50"


class TestEachFieldUsesItsExtractor:
    """_EXTRACTOR_FNS is a local dict, so pin the routing by behaviour: a
    field wired to the wrong extractor passed the whole suite."""

    WIRING = {
        "frequency": "extract_frequency_llm",
        "dc": "extract_dc_llm",
        "area": "extract_area_regex",
        "damage": "extract_damage_structured",
    }

    def test_each_field_is_filled_by_its_extractor(self, monkeypatch):
        import pfsrd2.ability_enrichment as ae
        import pfsrd2.enrichment.llm_extractor as le

        for fn in self.WIRING.values():
            monkeypatch.setattr(le, fn, lambda name, text, model=None, fn=fn: [fn])
        monkeypatch.setattr(ae, "extract_all", lambda j: (json.loads(j), list(self.WIRING)))
        monkeypatch.setattr(ae, "update_enriched_json", lambda *a, **k: None)
        monkeypatch.setattr(ae, "reject_if_ungrounded", lambda *a, **k: False)
        raw = json.dumps({"name": "X", "text": "some text", "type": "ability"})
        out = json.loads(ae._try_inline_enrich(object(), 1, raw))
        assert {kw: out[field] for kw, field in ae.LLM_TYPE_FIELDS.items()} == {
            kw: [fn] for kw, fn in self.WIRING.items()
        }
