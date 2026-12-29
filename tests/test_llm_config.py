"""The TOML config that feeds llm_extractor.

Prompts moved out of the module so wording can be tuned without a code change.
Two things can go wrong in that move and neither is loud, so both are pinned
here.
"""

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

CONFIG = Path(__file__).parent.parent / "pfsrd2" / "enrichment" / "llm_config.toml"


@pytest.fixture(scope="module")
def config():
    with open(CONFIG, "rb") as handle:
        return tomllib.load(handle)


class TestTheConfigIsUsable:
    def test_it_parses(self, config):
        assert config["model"]
        assert config["url"].startswith("http")

    def test_the_module_actually_uses_it(self, config):
        # Not a tautology: the constants could have been left behind in the
        # module, in which case editing the TOML would change nothing.
        from pfsrd2.enrichment import llm_extractor

        assert config["model"] == llm_extractor.DEFAULT_MODEL
        assert config["prompts"]["damage"] == llm_extractor.DAMAGE_PROMPT
        assert config["prompts"]["dc"] == llm_extractor.DC_PROMPT

    def test_every_extractor_prompt_is_present(self, config):
        assert set(config["prompts"]) == {
            "frequency",
            "damage",
            "area",
            "dc",
            "category",
        }


class TestPlaceholdersSurvivedTheMove:
    """Every prompt is rendered with .format(name=..., text=...).

    A prompt that lost its {text} placeholder still formats fine and still
    queries the model — it just asks about nothing, and the answer comes back
    confidently wrong rather than absent. That is the failure mode this move
    could introduce silently.
    """

    @pytest.mark.parametrize("key", ["frequency", "damage", "area", "dc"])
    def test_extraction_prompts_take_name_and_text(self, config, key):
        prompt = config["prompts"][key]
        assert "{name}" in prompt, f"{key} lost its name placeholder"
        assert "{text}" in prompt, f"{key} lost its text placeholder"

    def test_they_render_with_the_placeholders_they_declare(self, config):
        # Discovered, not assumed: the category prompt takes {action} and
        # {traits} as well, so a fixed name/text pair raises KeyError on it.
        # Rendering with exactly what each prompt asks for proves the braces
        # survived the move intact -- a stray or renamed one fails here rather
        # than at the first real extraction.
        import re

        for key, prompt in config["prompts"].items():
            fields = set(re.findall(r"\{(\w+)\}", prompt))
            assert fields, f"{key} has no placeholders at all"
            rendered = prompt.format(**{f: f"<{f}>" for f in fields})
            for field in fields:
                assert f"<{field}>" in rendered, f"{key} dropped {field}"
            assert "{" not in rendered, f"{key} has an unrendered brace"


class TestTheModelIsNotEnvironmentOverridable:
    """The host may move; the model may not, at least not from a shell.

    Every enriched record stores "llm:<model>" as its extraction_method.
    Changing the model from an environment variable would split the corpus
    across two models with nothing in the data saying which produced what.
    """

    def test_url_honours_the_env_override(self, monkeypatch):
        import importlib

        monkeypatch.setenv("PFSRD2_OLLAMA_URL", "http://example.invalid:1/api/generate")
        from pfsrd2.enrichment import llm_extractor

        reloaded = importlib.reload(llm_extractor)
        assert reloaded.OLLAMA_URL == "http://example.invalid:1/api/generate"
        monkeypatch.delenv("PFSRD2_OLLAMA_URL")
        importlib.reload(llm_extractor)

    def test_no_env_var_reads_the_model(self):
        source = (
            Path(__file__).parent.parent / "pfsrd2" / "enrichment" / "llm_extractor.py"
        ).read_text()
        model_line = [line for line in source.splitlines() if line.startswith("DEFAULT_MODEL")]
        assert model_line, "DEFAULT_MODEL should be assigned at module scope"
        assert (
            "environ" not in model_line[0]
        ), "the model must come from the config file, not the environment"


class TestStructuredDamageExtraction:
    """The constrained-decoding path (PFSRD2-Parser-4k8b).

    Network-free: _query_ollama_structured is replaced, so these pin the
    normalisation around the model call rather than the model itself.
    """

    def _extract(self, monkeypatch, payload, text=None):
        """text must print the formulas the payload claims -- _dice_in drops
        any the source never published, so a paraphrased fixture would test
        the filter instead of the normalisation these cases are about."""
        from pfsrd2.enrichment import llm_extractor

        if text is None:
            text = (
                " ".join(
                    e["formula"] for e in (payload or {}).get("damage", []) if e.get("formula")
                )
                or "deals 2d6 damage"
            )
        monkeypatch.setattr(llm_extractor, "_query_ollama_structured", lambda *a, **k: payload)
        return llm_extractor.extract_damage_structured("X", text)

    def test_it_shapes_entries_like_the_rest_of_the_pipeline(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "2d6", "damage_type": "Fire"}]},
            text="deals 2d6 fire damage",
        )
        assert got == [
            {
                "type": "stat_block_section",
                "subtype": "attack_damage",
                "formula": "2d6",
                "damage_type": "fire",
            }
        ]

    def test_persistent_in_the_type_field_becomes_the_flag(self, monkeypatch):
        # The model reliably writes "persistent bleed" into damage_type rather
        # than setting the boolean. Both spellings mean the same thing and only
        # one matches what the rest of the pipeline emits.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "1d4", "damage_type": "persistent bleed"}]},
            text="1d4 persistent bleed damage",
        )
        assert got[0]["damage_type"] == "bleed"
        assert got[0]["persistent"] is True

    def test_persistent_needs_the_word_in_the_text(self, monkeypatch):
        # Squirming Embrace (PFSRD2-Parser-axyg).
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "1d8", "damage_type": "piercing", "persistent": True}]},
            text="deals piercing damage equal to 1d8 plus an additional 1d8 for every 3 levels",
        )
        assert "persistent" not in got[0]

    @pytest.mark.parametrize(
        "text",
        [
            # Tearing Clutch: "persistent" is a sentence before the 1d4.
            "the target takes 1 persistent bleed damage. This bleed damage "
            "increases to 1d4 on a critical hit.",
            "Persistent bleed damage of 1d4 applies on a critical hit.",
        ],
    )
    def test_persistent_printed_elsewhere_in_the_text_is_kept(self, monkeypatch, text):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "1d4", "damage_type": "bleed", "persistent": True}]},
            text=text,
        )
        assert got[0]["persistent"] is True

    def test_duplicates_are_dropped(self, monkeypatch):
        # One ability came back with the same formula four times. Harmless in
        # itself, and it must not reach the data.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "3d10"}] * 4},
        )
        assert len(got) == 1

    def test_a_formula_the_source_never_printed_is_dropped(self, monkeypatch):
        # Real case: "a 30-foot cone" came back as 30d6 alongside the real 9d6.
        # reject_if_ungrounded discards the whole field, so keeping the pair
        # would have cost the 9d6 too.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "9d6"}, {"formula": "30d6"}]},
            text="a 30-foot cone dealing 9d6 fire damage",
        )
        assert [e["formula"] for e in got] == ["9d6"]

    def test_all_ungrounded_returns_none_not_an_empty_list(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "30d6"}]},
            text="a 30-foot cone dealing 9d6 poison damage",
        )
        assert got is None

    @pytest.mark.parametrize(
        "text",
        [
            "the zombie deals damage equal to its jaws, fist, or claw damage.",  # Feast
            "regains 2d8 Hit Points and deals damage equal to its level",
        ],
    )
    def test_a_text_without_damage_dice_is_never_asked_about(self, monkeypatch, text):
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "_structured", lambda *a: pytest.fail("asked"))
        monkeypatch.setattr(llm_extractor, "_critique", lambda *a: pytest.fail("asked"))
        assert llm_extractor.extract_damage_structured("X", text) is None

    def test_an_empty_list_is_not_an_error(self, monkeypatch):
        # "no damage here" and "the request failed" must stay distinguishable:
        # both return None from this function, but only one of them should
        # ever have been asked for. The empty case must not raise.
        assert self._extract(monkeypatch, {"damage": []}) is None

    def test_a_failed_request_returns_none(self, monkeypatch):
        assert self._extract(monkeypatch, None) is None

    # PFSRD2-Parser-4pw0: the type was passed through unchecked, and these
    # real model outputs failed the creature schema at parse time.
    @pytest.mark.parametrize(
        "junk,formula,text",
        [
            ("qi blast", "16d6", "a qi blast dealing 16d6 damage"),
            ("healing", "4d6", "deals 4d6 damage to each living creature"),
            ("unspecified", "1d10", "takes 1d10 damage"),
        ],
    )
    def test_a_type_that_is_not_a_damage_type_is_dropped(self, monkeypatch, junk, formula, text):
        got = self._extract(
            monkeypatch, {"damage": [{"formula": formula, "damage_type": junk}]}, text=text
        )
        assert got[0]["formula"] == formula
        assert "damage_type" not in got[0]

    def test_a_rejected_type_falls_back_to_the_type_the_source_prints(self, monkeypatch):
        # Real case: the model wrote "falchion damage" for Power Dive, whose
        # text prints the type. Rejecting the junk must not lose "slashing".
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "2d10+7", "damage_type": "falchion damage"}]},
            text="swoops down with its falchion, dealing 2d10+7 slashing damage",
        )
        assert got[0]["damage_type"] == "slashing"

    def test_a_missing_type_falls_back_to_the_type_the_source_prints(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "8d6"}]},
            text="breathes a line that deals 8d6 electricity damage",
        )
        assert got[0]["damage_type"] == "electricity"

    def test_a_formula_printed_twice_keeps_both_types(self, monkeypatch):
        # One fallback type per formula let the last one win, so the fire
        # entry came back cold and de-duped away.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "2d6"}, {"formula": "2d6"}]},
            text="deals 2d6 fire damage, then the aura deals 2d6 cold damage",
        )
        assert [e["damage_type"] for e in got] == ["fire", "cold"]

    def test_more_entries_than_printed_types_adds_no_untyped_entry(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "2d6"}] * 3},
            text="deals 2d6 fire damage, then the aura deals 2d6 cold damage",
        )
        assert [e.get("damage_type") for e in got] == ["fire", "cold"]

    def test_a_trailing_energy_word_is_tolerated(self, monkeypatch):
        # Real case: Essence Drain and Vordakai's Consume Memories. The model
        # wrote "negative energy" and the type was lost.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "6d6", "damage_type": "negative energy"}]},
            text="if he hits, he deals 6d6 negative energy damage",
        )
        assert got[0]["damage_type"] == "negative"

    def test_a_real_type_the_source_never_names_is_dropped(self, monkeypatch):
        # An enum was measured instead and coerced junk into types like these;
        # the filter must not accept a valid type the text does not support.
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "1d10", "damage_type": "unholy"}]},
            text="takes 1d10 damage",
        )
        assert "damage_type" not in got[0]

    def test_a_trailing_damage_word_is_tolerated(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"damage": [{"formula": "2d6", "damage_type": "spirit damage"}]},
            text="deals 2d6 spirit damage",
        )
        assert got[0]["damage_type"] == "spirit"


class TestTheSchemaConstrainsTheFormula:
    def test_the_formula_pattern_accepts_real_dice_and_rejects_prose(self, config):
        import re

        pattern = config["schemas"]["damage"]["properties"]["damage"]["items"]["properties"][
            "formula"
        ]["pattern"]
        rx = re.compile(pattern)
        for good in ("2d6", "4d8+10", "1d4", "2d10-1", "12d12+14"):
            assert rx.match(good), good
        # Every one of these was actually emitted into the formula field before
        # the pattern was added.
        for bad in ("3d6 bludgeoning damage", "longsword damage", "36", "3", ""):
            assert not rx.match(bad), bad


class TestStructuredArraysAreBounded:
    def test_the_dc_array_has_a_cap(self, config):
        # Unbounded, the model looped on Sea Serpent's Capsize until the 120s
        # timeout and stopped a full rebuild (PFSRD2-Parser-4pw0).
        assert 3 <= config["schemas"]["dc"]["properties"]["saves"]["maxItems"] <= 8


class TestOptionsArePassedThrough:
    """Anything ollama accepts can be set in [options] without a code change.

    temperature is the one that matters today: ollama defaults to 0.7, and at
    0.7 the same prompt returns different answers on different runs -- so the
    cache memoises a coin flip and no regression test over this pipeline can be
    trusted.
    """

    def test_temperature_is_pinned_to_zero(self, config):
        assert config["options"]["temperature"] == 0, (
            "extraction must be deterministic; 0.7 is ollama's default and is "
            "wrong for this task"
        )

    def test_options_reach_the_request_body(self):
        from pfsrd2.enrichment.llm_extractor import _request

        body = _request("m", "p")
        assert body["options"]["temperature"] == 0

    def test_an_arbitrary_option_would_also_reach_it(self, monkeypatch):
        # The point of the passthrough: seed, top_p, num_ctx and anything else
        # ollama grows should work without touching this module.
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "OPTIONS", {"seed": 42, "top_p": 0.1})
        body = llm_extractor._request("m", "p")
        assert body["options"] == {"seed": 42, "top_p": 0.1}

    def test_options_are_part_of_the_cache_key(self, monkeypatch):
        # Options change the answer, so a cached response from different
        # options must not be served. Same argument as prompt and schema.
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "OPTIONS", {"temperature": 0})
        cold = llm_extractor._options_key()
        monkeypatch.setattr(llm_extractor, "OPTIONS", {"temperature": 1})
        assert llm_extractor._options_key() != cold

    def test_no_options_leaves_old_cache_entries_reachable(self, monkeypatch):
        # Entries written before options existed hashed the bare prompt. An
        # empty options table must render to nothing so those still hit.
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "OPTIONS", {})
        assert llm_extractor._options_key() == ""
        assert "options" not in llm_extractor._request("m", "p")


class TestTheSystemPromptIsConfigurable:
    """/api/generate takes a system prompt separately, and we never set one.

    That is not harmless by default: whatever the model's packaged chat
    template supplies is in force instead. nuextract-tiny's ollama build
    injects "You are a helpful assistant." and it leaked into extracted output.
    """

    def test_it_is_empty_by_default(self, config):
        # Measured: the obvious extraction-flavoured system prompt scored
        # WORSE, apparently by encouraging supersets.
        # Empty until a bench says otherwise.
        assert config["system"] == ""

    def test_an_empty_system_prompt_is_omitted_from_the_request(self):
        from pfsrd2.enrichment.llm_extractor import _request

        assert "system" not in _request("m", "p")

    def test_a_set_system_prompt_reaches_the_request(self, monkeypatch):
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "SYSTEM", "be terse")
        assert llm_extractor._request("m", "p")["system"] == "be terse"

    def test_it_is_part_of_the_cache_key(self, monkeypatch):
        # A different system prompt is a different question. Serving a cached
        # answer from the old one would be the same defect as ignoring a
        # changed schema.
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "SYSTEM", "")
        bare = llm_extractor._options_key()
        monkeypatch.setattr(llm_extractor, "SYSTEM", "be terse")
        assert llm_extractor._options_key() != bare


class TestStructuredDCDoesNotFabricate:
    """A schema that REQUIRES an integer pushes the model to produce one.

    Constrained decoding makes PFSRD2-Parser-l59s MORE likely, not less: given
    "a basic Reflex save of the same DC", the free-text path returns nothing
    and the first version of the structured extractor invented DC 13. The
    text-validation that _parse_dc_response does is not optional here.
    """

    def _extract(self, monkeypatch, payload, text):
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "_structured", lambda *a, **k: payload)
        return llm_extractor.extract_dc_structured("X", text)

    def test_a_dc_the_text_never_prints_is_dropped(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"saves": [{"dc": 13, "save_type": "Ref", "basic": True}]},
            "Creatures take damage equal to the dragon's Avalanche Breath "
            "(with a basic Reflex save of the same DC).",
        )
        assert got is None, "a DC absent from the source must not be published"

    def test_a_dc_the_text_does_print_survives(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"saves": [{"dc": 25, "save_type": "Ref", "basic": True}]},
            "deals 8d6 cold damage (DC 25 basic Reflex save).",
        )
        assert got[0]["dc"] == 25
        assert got[0]["save_type"] == "Ref"
        assert got[0]["basic"] is True

    def test_the_grounding_set_reads_both_dc_spellings(self):
        from pfsrd2.enrichment.llm_extractor import _dcs_in

        assert 25 in _dcs_in("a DC 25 basic Reflex save")
        assert 30 in _dcs_in("an Athletics check with a DC of 30")
        assert _dcs_in("a save of the same DC") == set()


class TestStructuredDCDoesNotInventSaveTypes:
    """Requiring save_type in the schema made the model invent one.

    "a basic save of a type indicated below" became Ref; "an Athletics check
    with a DC of 30" -- a skill check, not a save -- became Fort AND Ref AND
    Will. An absent save type is a real answer, and the cached data had it
    right where this did not.
    """

    def _extract(self, monkeypatch, payload, text):
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "_structured", lambda *a, **k: payload)
        return llm_extractor.extract_dc_structured("X", text)

    def test_a_save_type_the_text_never_names_is_dropped(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"saves": [{"dc": 26, "save_type": "Ref", "basic": True}]},
            "deals 9d6 damage to all creatures in the area "
            "(DC 26 basic save of a type indicated below).",
        )
        assert got[0]["dc"] == 26, "the DC is published, so it stays"
        assert "save_type" not in got[0], "the type is not named, so it must not"
        assert got[0]["text"] == "DC 26 basic"

    def test_a_named_save_type_survives(self, monkeypatch):
        got = self._extract(
            monkeypatch,
            {"saves": [{"dc": 25, "save_type": "Ref", "basic": True}]},
            "deals 8d6 cold damage (DC 25 basic Reflex save).",
        )
        assert got[0]["save_type"] == "Ref"

    def test_save_types_are_read_from_the_text(self):
        from pfsrd2.enrichment.llm_extractor import _save_types_in

        assert _save_types_in("a DC 25 basic Reflex save") == {"Ref"}
        assert _save_types_in("a Fortitude save or a Will save") == {"Fort", "Will"}
        assert _save_types_in("attempt a flat check") == {"Flat Check"}
        assert _save_types_in("an Athletics check with a DC of 30") == set()


class TestTheCritic:
    """A second pass that checks the first against the rules.

    It recovers values the extractor missed and removes some it invented, but
    invents its own too. Fabrication-neutral,
    net positive on recall, and only safe because the grounding guard
    downstream catches what it invents.
    """

    def test_it_is_off_by_default(self, config):
        # It doubles the calls and loads a second model, on a small bench of
        # evidence. Off until a larger sample justifies the cost.
        assert config["critic"]["enabled"] is False

    def test_the_critic_model_differs_from_the_extractor(self, config):
        # The load-bearing part. qwen2.5:7b reviewing its own output invented
        # damage for an ability whose text contains no dice at all -- handed an
        # empty list, it produced one rather than agree with nothing.
        assert config["critic"]["model"] != config["model"]

    def test_disabled_means_no_second_call(self, monkeypatch):
        from pfsrd2.enrichment import llm_extractor

        calls = []
        monkeypatch.setattr(llm_extractor, "CRITIC", {"enabled": False})
        monkeypatch.setattr(
            llm_extractor,
            "_query_ollama_structured",
            lambda *a, **k: calls.append(a) or {"damage": [{"formula": "2d6"}]},
        )
        llm_extractor.extract_damage_structured("X", "takes 2d6 fire damage")
        assert len(calls) == 1, "the critic must not run when disabled"

    def test_enabled_replaces_the_extraction_but_keeps_types(self, monkeypatch):
        # The critic is asked about dice, not damage types. Rebuilding an entry
        # from a bare formula would throw the type away.
        from pfsrd2.enrichment import llm_extractor

        responses = [
            {
                "damage": [
                    {"formula": "2d6", "damage_type": "fire"},
                    {"formula": "9d9", "damage_type": "cold"},
                ]
            },
            {"damage": [{"formula": "2d6"}]},
        ]
        monkeypatch.setattr(
            llm_extractor,
            "CRITIC",
            {"enabled": True, "model": "other", "prompt": "{name}{text}{proposed}"},
        )
        monkeypatch.setattr(
            llm_extractor, "_query_ollama_structured", lambda *a, **k: responses.pop(0)
        )
        got = llm_extractor.extract_damage_structured("X", "takes 2d6 fire damage")
        assert [d["formula"] for d in got] == ["2d6"], "the critic's list wins"
        assert got[0]["damage_type"] == "fire", "the first pass's type survives"


class TestStructuredQueryFailsLoudly:
    """A failed query must raise, never return None: the caller reads an empty
    answer as "no value" and stamps the ability enriched without it."""

    @pytest.fixture
    def m(self, monkeypatch):
        from pfsrd2.enrichment import llm_extractor

        self.put = []
        monkeypatch.setattr(llm_extractor, "cache_get", lambda h, model: None)
        monkeypatch.setattr(llm_extractor, "cache_put", lambda *a: self.put.append(a))
        return llm_extractor

    def _curl(self, monkeypatch, m, stdout="", returncode=0):
        def run(cmd, **kw):
            if kw.get("check") and returncode:
                raise subprocess.CalledProcessError(returncode, cmd)
            return subprocess.CompletedProcess(cmd, returncode, stdout, "")

        monkeypatch.setattr(m.subprocess, "run", run)

    def test_a_good_response_is_parsed_and_cached(self, monkeypatch, m):
        self._curl(monkeypatch, m, json.dumps({"response": '{"damage": []}'}))
        assert m._query_ollama_structured("p", {}) == {"damage": []}
        assert len(self.put) == 1

    def test_curl_failure_raises(self, monkeypatch, m):
        self._curl(monkeypatch, m, returncode=7)
        with pytest.raises(subprocess.CalledProcessError):
            m._query_ollama_structured("p", {})

    def test_an_error_body_raises(self, monkeypatch, m):
        self._curl(monkeypatch, m, json.dumps({"error": "model not found"}))
        with pytest.raises(RuntimeError, match="model not found"):
            m._query_ollama_structured("p", {})

    def test_unparseable_output_raises_and_is_not_cached(self, monkeypatch, m):
        self._curl(monkeypatch, m, json.dumps({"response": "not json"}))
        with pytest.raises(json.JSONDecodeError):
            m._query_ollama_structured("p", {})
        assert self.put == []

    def test_a_corrupt_cache_row_raises(self, monkeypatch, m):
        monkeypatch.setattr(m, "cache_get", lambda h, model: "not json")
        with pytest.raises(json.JSONDecodeError):
            m._query_ollama_structured("p", {})

    def test_a_cache_hit_does_not_query(self, monkeypatch, m):
        monkeypatch.setattr(m, "cache_get", lambda h, model: '{"saves": []}')
        monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: pytest.fail("queried"))
        assert m._query_ollama_structured("p", {}) == {"saves": []}

    def test_the_schema_is_part_of_the_cache_key(self, monkeypatch, m):
        keys = []
        monkeypatch.setattr(m, "cache_get", lambda h, model: keys.append(h) or "{}")
        m._query_ollama_structured("p", {"type": "object"})
        m._query_ollama_structured("p", {"type": "array"})
        assert keys[0] != keys[1]

    def test_an_empty_url_variable_falls_back_to_the_config(self, monkeypatch, config):
        import importlib

        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setenv("PFSRD2_OLLAMA_URL", "")
        try:
            assert config["url"] == importlib.reload(llm_extractor).OLLAMA_URL
        finally:
            monkeypatch.undo()
            importlib.reload(llm_extractor)


class TestMissingConfigFailsLoudly:
    """A missing schema or prompt must raise, not return None.

    None reads as "the source has no value": inline enrichment would stamp the
    ability current at ENRICHMENT_VERSION with the field silently absent.
    """

    @pytest.mark.parametrize("table", ["SCHEMAS", "STRUCTURED_PROMPTS"])
    @pytest.mark.parametrize("value", [None, {}, ""])
    def test_absent_or_empty_entry_raises(self, monkeypatch, table, value):
        from pfsrd2.enrichment import llm_extractor

        entries = dict(getattr(llm_extractor, table))
        if value is None:
            entries.pop("damage")
        else:
            entries["damage"] = value
        monkeypatch.setattr(llm_extractor, table, entries)
        monkeypatch.setattr(
            llm_extractor, "_query_ollama_structured", lambda *a, **k: pytest.fail("must not query")
        )
        with pytest.raises((KeyError, AssertionError)):
            llm_extractor.extract_damage_structured("X", "takes 2d6 fire damage")

    def test_enabled_critic_without_a_prompt_raises(self, monkeypatch):
        from pfsrd2.enrichment import llm_extractor

        monkeypatch.setattr(llm_extractor, "CRITIC", {"enabled": True, "model": "other"})
        monkeypatch.setattr(
            llm_extractor,
            "_query_ollama_structured",
            lambda *a, **k: {"damage": [{"formula": "2d6"}]},
        )
        with pytest.raises(KeyError):
            llm_extractor.extract_damage_structured("X", "takes 2d6 fire damage")


class TestDiceGrounding:
    """_dice_in is the deterministic floor under damage extraction.

    Every case here is real text from the corpus that the model turned into a
    plausible-looking formula the source never printed.
    """

    def test_finds_what_the_source_prints(self):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("deals 9d6 fire damage") == {"9d6"}

    def test_normalises_spacing_around_the_modifier(self):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("3d6 + 5 slashing") == {"3d6+5"}
        assert _dice_in("3d6+5 slashing") == {"3d6+5"}

    @pytest.mark.parametrize(
        "text",
        [
            "slither up into the cultist's flesh, healing 4d6 points of damage.",
            "ends the bleed effect immediately and restores 2d6 Hit Points to the target",
            "the target gets back 3d8 HP",
            "increasing the damage die from 1d8 to 1d10 and gaining a +2 bonus",
            "increase the size of his damage die with fist attacks to 1d6. If he does so",
            "a randomly determined alchemical effect, roll 1d6 and consult the following",
            # Wallow, Defend the Friends and Power Dive (PFSRD2-Parser-axyg).
            "The war pig gains 1d8 temporary Hit Points for 1 minute",
            "Reduce the damage dealt to the animal by an amount equal to 1d10 + the "
            "animal's weakness to the effect",
            "the Strike's damage is increases by one die, such as increasing falchion "
            "damage to 2d10+7.",
        ],
    )
    def test_dice_that_are_not_damage(self, text):
        # Absorb the Bloom, Wound Thief, Calculated Reload, Brutal Brawler and
        # Alchemical Chambers: each reached the data as untyped damage
        # (PFSRD2-Parser-4pw0).
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in(text) == set()

    @pytest.mark.parametrize(
        "text,dice",
        [
            # "die" near real damage: the die-size rule must need "to"/"from".
            ("deals one extra weapon die of damage and 2d6 persistent fire damage", {"2d6"}),
            # A table roll beside real damage keeps the damage.
            ("the weapon deals an extra 2d6 damage. Roll 1d20 to determine the type", {"2d6"}),
            # Damage and healing of the same dice in one sentence.
            ("either deal 3d10 points of damage or heal 3d10 Hit Points", {"3d10"}),
            # Killing Shake: "such as" that is not an example value.
            (
                "adjacent to a solid surface, such as a stone wall, it takes an "
                "additional 2d6 bludgeoning damage",
                {"2d6"},
            ),
            ("reduce its Speed by 10 feet and it takes 2d6 fire damage", {"2d6"}),
        ],
    )
    def test_damage_beside_those_words_survives(self, text, dice):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in(text) == dice

    def test_a_typical_total_is_not_a_second_damage_entry(self):
        """Focused Flames: '(typically 6d6 extra damage)' sums the per-knife 2d6
        already listed, and was published as an extra untyped 6d6
        (PFSRD2-Parser-aiub)."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        text = (
            "plus an additional 2d6 negative damage for every black flame knife they "
            "wield beyond the first (typically 6d6 extra damage)."
        )
        assert _dice_in(text) == {"2d6"}

    def test_en_dash_penalty_is_grounded_whole(self):
        """Imp's "1d10\u20131" grounded as "1d10" and dropped the -1; Bugul Noz's
        "1d4 \u2013 1 rounds" duration slipped past the duration filter as "1d4"
        (PFSRD2-Parser-7z0t)."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("tusk +9 (finesse), <b>Damage </b>1d10\u20131 piercing") == {"1d10-1"}
        assert _dice_in("confused for 1d4 \u2013 1 rounds (minimum 1 round)") == set()

    def test_a_distance_is_not_dice(self):
        """Breath Weapon: '30-foot cone of poison' became 30d6."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("a 30-foot cone of poison (Fortitude)") == set()

    def test_a_duration_is_not_dice(self):
        """Dance of Ruin: '3 rounds in total' became 3d12."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("lasting 3 rounds in total") == set()

    def test_a_bonus_is_not_dice(self):
        """Strangle: '+2 circumstance bonus' became 2d6+6."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("a +2 circumstance bonus to the check") == set()

    def test_keeps_the_real_formula_beside_the_invented_one(self):
        """The whole point: one fabrication must not cost the real value.

        reject_if_ungrounded discards the entire field, so 9d6 would be lost
        along with the invented 30d6 if this filter did not run first.
        """
        from pfsrd2.enrichment.llm_extractor import _dice_in

        text = "a 30-foot cone dealing 9d6 fire damage"
        assert _dice_in(text) == {"9d6"}


class TestDurationDiceAreNotDamage:
    """A die followed by a unit of time is a timer, never damage.

    The prompt used to carry this as an instruction ("Do NOT include recharge
    timers"). It over-applied: given "blinded for 1d4 rounds, then deals 15d10
    fire damage" the model discarded the 15d10 as well. Deciding it here
    removes the need to ask.
    """

    def test_a_recharge_timer_is_excluded(self):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("The creature is stunned for 1d4 rounds") == set()

    def test_the_real_damage_beside_a_timer_survives(self):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        text = "blinded for 1d4 rounds, then deals 15d10 fire damage"
        assert _dice_in(text) == {"15d10"}

    def test_damage_per_round_is_still_damage(self):
        """'2d6 damage each round' must not be read as a duration."""
        from pfsrd2.enrichment.llm_extractor import _dice_in

        assert _dice_in("deals 2d6 damage each round for 1d4 rounds") == {"2d6"}

    def test_every_time_unit_counts(self):
        from pfsrd2.enrichment.llm_extractor import _dice_in

        for unit in ("rounds", "minutes", "hours", "days", "turns", "weeks"):
            assert _dice_in(f"lasts 1d4 {unit}") == set(), unit


class TestDeterministicAreaExtraction:
    """Area needs no model. Every case here is real corpus text.

    Against the cached areas it missed nothing the model found.
    """

    def _sizes(self, text):
        from pfsrd2.enrichment.llm_extractor import extract_area_regex

        return [(d["size"], d["shape"], d["unit"]) for d in (extract_area_regex("X", text) or [])]

    def test_the_ordinary_shape(self):
        assert self._sizes("all creatures in a 20-foot burst") == [(20, "burst", "feet")]

    def test_radius_is_a_burst_but_keeps_its_wording(self):
        from pfsrd2.enrichment.llm_extractor import extract_area_regex

        got = extract_area_regex("X", "a 15-foot-radius sphere")[0]
        assert (got["size"], got["shape"]) == (15, "burst")
        # The published data says "600-foot radius" with shape burst; rewriting
        # the text field to "burst" would churn every radius area in the corpus.
        assert got["text"] == "15-foot radius"

    def test_miles_are_not_feet(self):
        """A pale sovereign's demesne is a 5-mile radius."""
        assert self._sizes("a territory of a 5-mile radius") == [(5, "burst", "miles")]

    def test_a_plural_still_counts(self):
        """Hurricane Bag: 'unleashes four 20-foot bursts'."""
        assert self._sizes("unleashes four 20-foot bursts within 60 feet") == [
            (20, "burst", "feet")
        ]

    def test_a_range_is_not_an_area(self):
        """The hyphen is load-bearing. 'within 60 feet in a 20-foot burst'
        must yield the burst, not the range it is thrown across."""
        assert self._sizes("conjures spores within 60 feet in a 20-foot burst") == [
            (20, "burst", "feet")
        ]

    def test_a_bare_distance_is_not_an_area(self):
        assert self._sizes("each creature within 30 feet must save") == []

    def test_the_troop_degradation_second_area_is_kept(self):
        """The model consistently returned only the primary area. Both are
        real: the area changes as the troop loses segments."""
        text = (
            "dealing damage to creatures in a 10-foot burst; when the troop is "
            "reduced to 2 segments, this area decreases to a 5-foot burst"
        )
        assert self._sizes(text) == [(10, "burst", "feet"), (5, "burst", "feet")]

    def test_spaced_hyphens_are_tolerated(self):
        """Real corpus spellings the model failed on."""
        assert self._sizes("a 30- foot cone of flame") == [(30, "cone", "feet")]

    def test_no_area_returns_none_not_empty(self):
        from pfsrd2.enrichment.llm_extractor import extract_area_regex

        assert extract_area_regex("X", "the creature is frightened 1") is None

    def test_duplicates_collapse(self):
        assert self._sizes("a 20-foot burst and another 20-foot burst") == [(20, "burst", "feet")]
