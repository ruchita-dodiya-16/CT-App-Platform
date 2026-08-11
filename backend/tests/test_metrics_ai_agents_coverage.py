"""
Comprehensive unit tests to achieve 100% coverage for AI agent modules.

Targets:
  - services/metrics/recommendation_agent.py
  - services/metrics/report_narrative_agent.py
  - services/metrics/feature_tag_agent.py   (lines 46-132, 160-224)
  - services/metrics/prompt_classifier.py   (lines 119-148, 163-186, 213-306)

All LLM calls go through `metrics_intelligence.sdk_runner.run_json_agent`,
which is mocked via sys.modules patching so no real LLM is invoked.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

# ─── Shared helpers ──────────────────────────────────────────────────────────


def _make_run_json_agent(return_value=None, side_effect=None):
    """Return a MagicMock suitable for run_json_agent."""
    return MagicMock(return_value=return_value or {}, side_effect=side_effect)


def _patch_sdk(run_json_agent_mock):
    """
    Patch sys.modules so that inside-function imports of the form
      ``from metrics_intelligence.sdk_runner import run_json_agent``
    pick up the mock instead of failing with ModuleNotFoundError.
    """
    sdk_module = MagicMock()
    sdk_module.run_json_agent = run_json_agent_mock
    return patch.dict(
        "sys.modules",
        {
            "metrics_intelligence": MagicMock(),
            "metrics_intelligence.sdk_runner": sdk_module,
        },
    )


# =============================================================================
# recommendation_agent.py
# =============================================================================


class TestGenericRecommendation:
    """Tests for _generic_recommendation (line 115-119)."""

    def test_returns_string(self):
        from services.metrics.recommendation_agent import _generic_recommendation

        result = _generic_recommendation("my_pattern")
        assert isinstance(result, str)

    def test_contains_pattern_name(self):
        from services.metrics.recommendation_agent import _generic_recommendation

        result = _generic_recommendation("weird_custom_pattern")
        assert "weird_custom_pattern" in result

    def test_mentions_token_consumption(self):
        from services.metrics.recommendation_agent import _generic_recommendation

        result = _generic_recommendation("x")
        assert "token" in result.lower()


class TestGenerateRecommendations:
    """Tests for generate_recommendations (lines 30-112)."""

    # ── zero-item path ────────────────────────────────────────────────────

    def test_empty_patterns_list_returns_empty(self):
        from services.metrics.recommendation_agent import generate_recommendations

        assert generate_recommendations([]) == []

    # ── rule-based paths (no LLM call) ───────────────────────────────────

    def test_low_severity_uses_rule_based(self):
        from services.metrics.recommendation_agent import generate_recommendations

        patterns = [{"pattern_name": "context_overload", "severity": "low"}]
        result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"
        assert result[0]["pattern_name"] == "context_overload"

    def test_medium_severity_uses_rule_based(self):
        from services.metrics.recommendation_agent import generate_recommendations

        patterns = [{"pattern_name": "retry_storm", "severity": "medium"}]
        result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    def test_missing_severity_defaults_to_low_rule_based(self):
        from services.metrics.recommendation_agent import generate_recommendations

        patterns = [{"pattern_name": "idle_session"}]
        result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    def test_unknown_pattern_name_uses_generic_rec(self):
        from services.metrics.recommendation_agent import generate_recommendations

        patterns = [{"pattern_name": "novel_pattern_xyz", "severity": "low"}]
        result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"
        assert "novel_pattern_xyz" in result[0]["recommendation"]

    def test_all_rule_based_patterns_have_known_rec(self):
        from services.metrics.recommendation_agent import _RULE_BASED, generate_recommendations

        for name, expected_rec in _RULE_BASED.items():
            patterns = [{"pattern_name": name, "severity": "low"}]
            result = generate_recommendations(patterns)
            assert result[0]["recommendation"] == expected_rec

    def test_pattern_missing_keys_uses_defaults(self):
        from services.metrics.recommendation_agent import generate_recommendations

        result = generate_recommendations([{}])
        assert result[0]["pattern_name"] == "unknown"
        assert result[0]["source"] == "rule_based"

    # ── LLM success paths ─────────────────────────────────────────────────

    def test_llm_success_via_recommendation_key(self):
        rec_text = "Use smaller context windows to reduce token usage and improve response speed."
        run_mock = _make_run_json_agent({"recommendation": rec_text})
        patterns = [{"pattern_name": "context_overload", "severity": "high", "estimated_waste_usd": 10.0}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns, org_id="org-1")
        assert result[0]["source"] == "ai"
        assert result[0]["recommendation"] == rec_text.strip()
        run_mock.assert_called_once()

    def test_llm_success_via_text_key(self):
        rec_text = "Route expensive tasks to cheaper models for significant cost savings here."
        run_mock = _make_run_json_agent({"text": rec_text})
        patterns = [{"pattern_name": "expensive_model_overuse", "severity": "critical"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["source"] == "ai"

    def test_llm_result_stripped_of_whitespace(self):
        rec_text = "   Review prompts to reduce token waste and improve response quality here.   "
        run_mock = _make_run_json_agent({"recommendation": rec_text})
        patterns = [{"pattern_name": "retry_storm", "severity": "high"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["recommendation"] == rec_text.strip()

    # ── LLM invalid / fallback paths ──────────────────────────────────────

    def test_llm_word_count_too_short_falls_back(self):
        run_mock = _make_run_json_agent({"recommendation": "Too short."})
        patterns = [{"pattern_name": "idle_session", "severity": "high"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    def test_llm_word_count_too_long_falls_back(self):
        long_text = " ".join(["word"] * 51)
        run_mock = _make_run_json_agent({"recommendation": long_text})
        patterns = [{"pattern_name": "low_acceptance", "severity": "high"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    def test_llm_empty_recommendation_falls_back(self):
        run_mock = _make_run_json_agent({"recommendation": ""})
        patterns = [{"pattern_name": "retry_storm", "severity": "critical"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    def test_llm_exception_falls_back_to_rule_based(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM error"))
        patterns = [{"pattern_name": "idle_session", "severity": "critical"}]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert result[0]["source"] == "rule_based"

    # ── MAX_LLM_CALLS cap ─────────────────────────────────────────────────

    def test_cap_at_max_8_llm_calls(self):
        rec = "Use smaller models for routine coding tasks to reduce overall costs efficiently."
        run_mock = _make_run_json_agent({"recommendation": rec})
        # 9 high-severity patterns; only 8 should trigger LLM
        patterns = [{"pattern_name": "context_overload", "severity": "high"} for _ in range(9)]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert run_mock.call_count == 8
        ai_count = sum(1 for r in result if r["source"] == "ai")
        rule_count = sum(1 for r in result if r["source"] == "rule_based")
        assert ai_count == 8
        assert rule_count == 1

    def test_mixed_severities_only_high_critical_get_llm(self):
        rec = "Review the session configuration to minimize unnecessary token usage now."
        run_mock = _make_run_json_agent({"recommendation": rec})
        patterns = [
            {"pattern_name": "context_overload", "severity": "low"},
            {"pattern_name": "retry_storm", "severity": "medium"},
            {"pattern_name": "idle_session", "severity": "high"},
            {"pattern_name": "low_acceptance", "severity": "critical"},
        ]
        with _patch_sdk(run_mock):
            from services.metrics.recommendation_agent import generate_recommendations

            result = generate_recommendations(patterns)
        assert run_mock.call_count == 2
        assert result[0]["source"] == "rule_based"
        assert result[1]["source"] == "rule_based"
        assert result[2]["source"] == "ai"
        assert result[3]["source"] == "ai"


# =============================================================================
# report_narrative_agent.py
# =============================================================================


def _make_metric_data(**overrides):
    data = {
        "impact": {"total_traces": 100, "prs_ai_assisted": 5},
        "spend": {"total_cost_usd": 50.0},
        "acceptance": {"ide_acceptance_rate": 0.75},
        "waste": {
            "patterns": [{"pattern_name": "context_overload"}],
            "total_estimated_waste_usd": 8.5,
        },
        "period": "last 7 days",
        "top_recommendation": "Review your AI usage.",
    }
    data.update(overrides)
    return data


class TestRenderTemplate:
    """Tests for _render_template (lines 83-112)."""

    def test_includes_period(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "last 7 days" in result

    def test_includes_total_traces(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "100" in result

    def test_includes_cost(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "50.00" in result

    def test_includes_acceptance_rate(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "75%" in result

    def test_no_waste_patterns_shows_none_detected(self):
        from services.metrics.report_narrative_agent import _render_template

        data = _make_metric_data()
        data["waste"]["patterns"] = []
        result = _render_template(data)
        assert "none detected" in result

    def test_with_waste_patterns_shows_top_pattern_name(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "context_overload" in result

    def test_includes_recommendation_text(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template(_make_metric_data())
        assert "Review your AI usage." in result

    def test_defaults_for_empty_data(self):
        from services.metrics.report_narrative_agent import _render_template

        result = _render_template({})
        assert "last 30 days" in result  # default period

    def test_default_recommendation_when_missing(self):
        from services.metrics.report_narrative_agent import _render_template

        data = _make_metric_data()
        del data["top_recommendation"]
        result = _render_template(data)
        assert "Review AI usage patterns" in result


class TestSanitizeForLlm:
    """Tests for _sanitize_for_llm (lines 115-127)."""

    def test_max_depth_zero_returns_empty(self):
        from services.metrics.report_narrative_agent import _sanitize_for_llm

        assert _sanitize_for_llm({"a": 1}, max_depth=0) == {}

    def test_truncates_list_to_5_items(self):
        from services.metrics.report_narrative_agent import _sanitize_for_llm

        result = _sanitize_for_llm({"items": [1, 2, 3, 4, 5, 6, 7]})
        assert result["items"] == [1, 2, 3, 4, 5]

    def test_passes_through_scalars(self):
        from services.metrics.report_narrative_agent import _sanitize_for_llm

        result = _sanitize_for_llm({"num": 42, "text": "hello"})
        assert result["num"] == 42
        assert result["text"] == "hello"

    def test_recursively_processes_nested_dicts(self):
        from services.metrics.report_narrative_agent import _sanitize_for_llm

        data = {"outer": {"inner": [1, 2, 3, 4, 5, 6]}}
        result = _sanitize_for_llm(data)
        assert result["outer"]["inner"] == [1, 2, 3, 4, 5]

    def test_nested_dict_at_depth_limit_returns_empty(self):
        from services.metrics.report_narrative_agent import _sanitize_for_llm

        # depth 3: a→2, b→1, c→0 → {}
        data = {"a": {"b": {"c": {"d": "too deep"}}}}
        result = _sanitize_for_llm(data, max_depth=3)
        assert result["a"]["b"]["c"] == {}


class TestGenerateNarrative:
    """Tests for generate_narrative (lines 32-80)."""

    def test_llm_success_via_narrative_key(self):
        narrative = (
            "During this period the team used AI extensively and achieved high acceptance "
            "rates with optimised costs and reduced waste patterns across all major projects effectively. "
            "Token consumption dropped by twenty percent while PR merge rates improved significantly."
        )
        run_mock = _make_run_json_agent({"narrative": narrative})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data(), org_id="org-1")
        assert result["source"] == "ai"
        assert result["narrative"] == narrative.strip()

    def test_llm_success_via_summary_key(self):
        narrative = (
            "The AI usage summary shows teams achieved strong productivity improvements this period "
            "with fewer context overloads and better acceptance rates tracked across the whole team. "
            "Waste patterns were reduced and overall spend came in under the monthly budget target."
        )
        run_mock = _make_run_json_agent({"summary": narrative})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert result["source"] == "ai"

    def test_llm_output_too_short_uses_template(self):
        run_mock = _make_run_json_agent({"narrative": "Short."})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert result["source"] == "template"

    def test_llm_output_too_long_uses_template(self):
        long_narrative = " ".join(["word"] * 301)
        run_mock = _make_run_json_agent({"narrative": long_narrative})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert result["source"] == "template"

    def test_llm_exception_uses_template(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM error"))
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert result["source"] == "template"
        assert isinstance(result["narrative"], str)

    def test_template_fallback_contains_period(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM down"))
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert "last 7 days" in result["narrative"]

    def test_max_tokens_param_forwarded(self):
        narrative = (
            "AI teams reduced token waste significantly this period by optimising model selection "
            "and session management, achieving higher acceptance rates with lower overall cost."
        )
        run_mock = _make_run_json_agent({"narrative": narrative})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            generate_narrative(_make_metric_data(), max_tokens=250)
        _, call_kwargs = run_mock.call_args
        assert call_kwargs.get("max_tokens") == 250

    def test_empty_llm_narrative_uses_template(self):
        run_mock = _make_run_json_agent({"narrative": ""})
        with _patch_sdk(run_mock):
            from services.metrics.report_narrative_agent import generate_narrative

            result = generate_narrative(_make_metric_data())
        assert result["source"] == "template"


# =============================================================================
# feature_tag_agent.py
# =============================================================================


class TestEnrichSessionWorkClassification:
    """Tests for enrich_session_work_classification (lines 23-137)."""

    _BASE_KWARGS = dict(
        conversation_id="conv-123",
        branch_name="feature/PROJ-456-auth",
        dominant_intent="feature",
        prompt_intents=["code_generation", "testing"],
        file_paths=["src/auth.py"],
        tool_names=["edit"],
        total_traces=10,
    )

    def _call(self, run_mock=None, **overrides):
        kwargs = {**self._BASE_KWARGS, **overrides}
        if run_mock is not None:
            with _patch_sdk(run_mock):
                from services.metrics.feature_tag_agent import enrich_session_work_classification

                return enrich_session_work_classification(**kwargs)
        from services.metrics.feature_tag_agent import enrich_session_work_classification

        return enrich_session_work_classification(**kwargs)

    # ── LLM success paths ─────────────────────────────────────────────────

    def test_llm_success_valid_category(self):
        run_mock = _make_run_json_agent(
            {
                "work_category": "feature",
                "work_summary": "Implemented JWT authentication.",
                "effectiveness_score": 0.85,
            }
        )
        result = self._call(run_mock=run_mock)
        assert result["source"] == "ai"
        assert result["work_category"] == "feature"
        assert result["effectiveness_score"] == 0.85
        assert result["work_summary"] == "Implemented JWT authentication."

    def test_all_valid_work_categories_accepted(self):
        valid_categories = {
            "feature",
            "bugfix",
            "refactor",
            "testing",
            "documentation",
            "infra",
            "security",
            "exploration",
            "mixed",
        }
        for cat in valid_categories:
            run_mock = _make_run_json_agent({"work_category": cat, "effectiveness_score": 0.5})
            result = self._call(run_mock=run_mock)
            assert result["work_category"] == cat, f"Category '{cat}' should be accepted"

    def test_effectiveness_score_rounded_to_2dp(self):
        run_mock = _make_run_json_agent({"work_category": "testing", "effectiveness_score": 0.8567})
        result = self._call(run_mock=run_mock)
        assert result["effectiveness_score"] == 0.86

    def test_work_summary_truncated_to_255(self):
        long_summary = "x" * 300
        run_mock = _make_run_json_agent(
            {"work_category": "refactor", "work_summary": long_summary, "effectiveness_score": 0.6}
        )
        result = self._call(run_mock=run_mock)
        assert len(result["work_summary"]) == 255

    def test_optional_params_minimal_call(self):
        run_mock = _make_run_json_agent({"work_category": "exploration"})
        with _patch_sdk(run_mock):
            from services.metrics.feature_tag_agent import enrich_session_work_classification

            result = enrich_session_work_classification(conversation_id="bare-conv")
        assert result["source"] == "ai"

    # ── LLM invalid output paths ───────────────────────────────────────────

    def test_invalid_work_category_falls_back_to_deterministic(self):
        run_mock = _make_run_json_agent(
            {
                "work_category": "invalid_category_xyz",
                "effectiveness_score": 0.7,
            }
        )
        result = self._call(run_mock=run_mock)
        assert result["source"] == "ai"
        assert result["work_category"] != "invalid_category_xyz"

    def test_invalid_effectiveness_score_above_1_becomes_none(self):
        run_mock = _make_run_json_agent({"work_category": "testing", "effectiveness_score": 1.5})
        result = self._call(run_mock=run_mock)
        assert result["effectiveness_score"] is None

    def test_invalid_effectiveness_score_below_0_becomes_none(self):
        run_mock = _make_run_json_agent({"work_category": "testing", "effectiveness_score": -0.1})
        result = self._call(run_mock=run_mock)
        assert result["effectiveness_score"] is None

    def test_non_string_work_summary_becomes_none(self):
        run_mock = _make_run_json_agent({"work_category": "bugfix", "work_summary": 12345, "effectiveness_score": 0.5})
        result = self._call(run_mock=run_mock)
        assert result["work_summary"] is None

    # ── LLM exception path ────────────────────────────────────────────────

    def test_llm_exception_returns_deterministic_fallback(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM error"))
        result = self._call(run_mock=run_mock)
        assert result["source"] == "deterministic_fallback"
        assert result["work_category"] is not None
        assert result["work_summary"] is None
        assert result["effectiveness_score"] is None


class TestEnrichFeatureTags:
    """Tests for enrich_feature_tags (lines 140-230)."""

    _BASE_KWARGS = dict(
        branch_name="feature/PROJ-123-payment",
        file_paths=["src/payment.py"],
        prompt_texts=["Implement payment gateway"],
        work_category="feature",
    )

    def _call(self, run_mock=None, **overrides):
        kwargs = {**self._BASE_KWARGS, **overrides}
        if run_mock is not None:
            with _patch_sdk(run_mock):
                from services.metrics.feature_tag_agent import enrich_feature_tags

                return enrich_feature_tags(**kwargs)
        from services.metrics.feature_tag_agent import enrich_feature_tags

        return enrich_feature_tags(**kwargs)

    # ── LLM success paths ─────────────────────────────────────────────────

    def test_llm_success_valid_feature_tags(self):
        run_mock = _make_run_json_agent(
            {
                "feature_tags": ["PROJ-123", "payment"],
                "initiative": "payments-v2",
                "tag_source": "branch",
                "confidence": 0.9,
            }
        )
        result = self._call(run_mock=run_mock)
        assert result["source"] == "ai"
        assert result["feature_tags"] == ["PROJ-123", "payment"]
        assert result["initiative"] == "payments-v2"
        assert result["tag_source"] == "branch"
        assert result["confidence"] == 0.9

    def test_feature_tags_truncated_to_255_chars(self):
        long_tag = "t" * 300
        run_mock = _make_run_json_agent({"feature_tags": [long_tag], "confidence": 0.7})
        result = self._call(run_mock=run_mock)
        assert all(len(t) <= 255 for t in result["feature_tags"])

    def test_feature_tags_limited_to_10(self):
        tags = [f"tag-{i}" for i in range(15)]
        run_mock = _make_run_json_agent({"feature_tags": tags, "confidence": 0.7})
        result = self._call(run_mock=run_mock)
        assert len(result["feature_tags"]) <= 10

    def test_confidence_rounded_to_2dp(self):
        run_mock = _make_run_json_agent({"feature_tags": ["tag"], "confidence": 0.8333})
        result = self._call(run_mock=run_mock)
        assert result["confidence"] == 0.83

    def test_pr_context_params_included_in_llm_input(self):
        run_mock = _make_run_json_agent({"feature_tags": ["payment"], "confidence": 0.8})
        with _patch_sdk(run_mock):
            from services.metrics.feature_tag_agent import enrich_feature_tags

            enrich_feature_tags(
                branch_name="feature/PROJ-123",
                pr_title="Add Stripe payment integration",
                pr_description="This PR adds Stripe.",
                commit_messages=["feat: add payment"],
                files_changed=["src/payment.py"],
            )
        call_kwargs = run_mock.call_args.kwargs
        llm_input = json.loads(call_kwargs["user_message"])
        assert llm_input["pr_title"] == "Add Stripe payment integration"
        assert llm_input["commit_messages"] == ["feat: add payment"]

    # ── LLM invalid output paths ───────────────────────────────────────────

    def test_invalid_feature_tags_not_list_falls_back_to_deterministic(self):
        run_mock = _make_run_json_agent({"feature_tags": "not_a_list", "confidence": 0.8})
        result = self._call(run_mock=run_mock)
        assert result["source"] == "ai"
        assert isinstance(result["feature_tags"], list)

    def test_invalid_confidence_string_defaults_to_zero(self):
        run_mock = _make_run_json_agent({"feature_tags": ["tag"], "confidence": "high"})
        result = self._call(run_mock=run_mock)
        assert result["confidence"] == 0.0

    def test_invalid_confidence_out_of_range_defaults_to_zero(self):
        run_mock = _make_run_json_agent({"feature_tags": ["tag"], "confidence": 1.5})
        result = self._call(run_mock=run_mock)
        assert result["confidence"] == 0.0

    # ── LLM exception path ────────────────────────────────────────────────

    def test_llm_exception_returns_deterministic_fallback(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM down"))
        result = self._call(run_mock=run_mock)
        assert result["source"] == "deterministic_fallback"
        assert isinstance(result["feature_tags"], list)

    def test_llm_exception_no_branch_returns_empty_tags_zero_confidence(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM down"))
        result = self._call(run_mock=run_mock, branch_name=None)
        assert result["source"] == "deterministic_fallback"
        assert result["feature_tags"] == []
        assert result["confidence"] == 0.0
        assert result["initiative"] is None

    def test_llm_exception_with_matching_branch_has_nonzero_confidence(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM down"))
        # feature/PROJ-123-payment matches the JIRA pattern → deterministic tag found
        result = self._call(run_mock=run_mock, branch_name="feature/PROJ-123-payment")
        assert result["source"] == "deterministic_fallback"
        assert result["confidence"] == 0.5  # deterministic_tag exists → 0.5


# =============================================================================
# prompt_classifier.py
# =============================================================================


class TestClassifyIntent:
    """Tests for classify_intent (lines 107-148)."""

    # ── no-input paths ────────────────────────────────────────────────────

    def test_all_none_returns_unknown(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None)
        assert intent == "unknown"
        assert conf == 0.0

    def test_empty_string_prompt_returns_unknown(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("", tool_name=None, file_path=None)
        assert intent == "unknown"
        assert conf == 0.0

    # ── prompt pattern matching ────────────────────────────────────────────

    def test_code_generation_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("create a new function for authentication")
        assert intent == "code_generation"
        assert conf > 0.0

    def test_debugging_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("fix the bug in the login module")
        assert intent == "debugging"
        assert conf > 0.0

    def test_testing_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("write unit tests for the payment service")
        assert intent == "testing"
        assert conf > 0.0

    def test_refactoring_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("refactor the user authentication module")
        assert intent == "refactoring"
        assert conf > 0.0

    def test_documentation_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("add docstrings to all public functions")
        assert intent == "documentation"
        assert conf > 0.0

    def test_architecture_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("design the architecture for our microservices")
        assert intent == "architecture"
        assert conf > 0.0

    def test_devops_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("set up the CI/CD pipeline for deployment")
        assert intent == "devops"
        assert conf > 0.0

    def test_security_intent(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("fix the JWT authentication and CSRF vulnerabilities")
        assert intent == "security"
        assert conf > 0.0

    # ── file_path hints ───────────────────────────────────────────────────

    def test_file_path_test_underscore_prefix_hints_testing(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, file_path="test_auth.py")
        assert intent == "testing"
        assert conf > 0.0

    def test_file_path_dot_test_hints_testing(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, file_path="auth.test.ts")
        assert intent == "testing"

    def test_file_path_dockerfile_hints_devops(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, file_path="Dockerfile")
        assert intent == "devops"

    def test_file_path_yaml_hints_devops(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, file_path="deploy.yaml")
        assert intent == "devops"
        assert conf > 0.0

    def test_file_path_md_hints_documentation(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, file_path="README.md")
        assert intent == "documentation"
        assert conf > 0.0

    # ── tool_name hints ───────────────────────────────────────────────────

    def test_tool_name_shell_hints_devops(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, tool_name="Shell")
        assert intent == "devops"
        assert conf > 0.0

    def test_tool_name_bash_hints_devops(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, tool_name="Bash")
        assert intent == "devops"
        assert conf > 0.0

    def test_tool_name_unknown_no_hint(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent(None, tool_name="UnknownTool")
        assert intent == "unknown"
        assert conf == 0.0

    # ── scoring / cap ─────────────────────────────────────────────────────

    def test_confidence_never_exceeds_1(self):
        from services.metrics.prompt_classifier import classify_intent

        # Many debugging matches → would be > 0.9 without cap
        prompt = "fix bug error debug broken failing traceback crash TypeError ValueError"
        _, conf = classify_intent(prompt)
        assert conf <= 1.0

    def test_combined_prompt_and_file_path_hint_boosts_score(self):
        from services.metrics.prompt_classifier import classify_intent

        intent, conf = classify_intent("write pytest tests", file_path="test_auth.py")
        assert intent == "testing"
        # Both pattern + file hint should produce higher confidence than either alone
        _, conf_prompt_only = classify_intent("write pytest tests")
        assert conf >= conf_prompt_only


class TestScoreComplexity:
    """Tests for score_complexity (lines 151-186)."""

    # ── architectural ─────────────────────────────────────────────────────

    def test_architectural_agent_mode_high_tokens(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(composer_mode="agent", context_tokens=50000) == "architectural"

    def test_architectural_agent_mode_many_attachments(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(composer_mode="agent", attachments_count=5) == "architectural"

    def test_not_architectural_without_agent_mode(self):
        from services.metrics.prompt_classifier import score_complexity

        # No agent mode → falls through to complex check
        result = score_complexity(composer_mode="normal", context_tokens=50000)
        assert result == "complex"

    def test_not_architectural_with_agent_mode_but_low_values(self):
        from services.metrics.prompt_classifier import score_complexity

        result = score_complexity(composer_mode="agent", context_tokens=100, attachments_count=0)
        # Does not meet architectural thresholds
        assert result in {"simple", "moderate", "complex"}

    # ── complex ───────────────────────────────────────────────────────────

    def test_complex_by_tokens(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(context_tokens=10000) == "complex"

    def test_complex_by_attachments(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(attachments_count=3) == "complex"

    def test_complex_by_prompt_length(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(prompt_length=500) == "complex"

    # ── moderate ──────────────────────────────────────────────────────────

    def test_moderate_by_tokens(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(context_tokens=2000) == "moderate"

    def test_moderate_by_attachments(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(attachments_count=1) == "moderate"

    def test_moderate_by_prompt_length(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(prompt_length=100) == "moderate"

    def test_moderate_by_file_count(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(file_count=3) == "moderate"

    # ── simple ────────────────────────────────────────────────────────────

    def test_simple_all_defaults(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity() == "simple"

    def test_simple_small_values(self):
        from services.metrics.prompt_classifier import score_complexity

        result = score_complexity(
            attachments_count=0,
            context_tokens=100,
            prompt_length=50,
            file_count=1,
        )
        assert result == "simple"

    def test_none_context_tokens_treated_as_zero(self):
        from services.metrics.prompt_classifier import score_complexity

        assert score_complexity(context_tokens=None) == "simple"


class TestClassifyIntentWithAi:
    """Tests for classify_intent_with_ai (lines 192-313)."""

    # ── short / empty prompt → deterministic only ─────────────────────────

    def test_short_prompt_returns_deterministic_source(self):
        from services.metrics.prompt_classifier import classify_intent_with_ai

        result = classify_intent_with_ai(prompt="fix")
        assert result["source"] == "deterministic"
        assert "too short" in result["reasoning"].lower()

    def test_none_prompt_returns_deterministic_source(self):
        from services.metrics.prompt_classifier import classify_intent_with_ai

        result = classify_intent_with_ai(prompt=None)
        assert result["source"] == "deterministic"

    def test_whitespace_only_prompt_returns_deterministic_source(self):
        from services.metrics.prompt_classifier import classify_intent_with_ai

        result = classify_intent_with_ai(prompt="   ")
        assert result["source"] == "deterministic"

    def test_short_prompt_result_has_all_keys(self):
        from services.metrics.prompt_classifier import classify_intent_with_ai

        result = classify_intent_with_ai(prompt="hi")
        assert "intent" in result
        assert "intent_confidence" in result
        assert "complexity" in result
        assert "work_type" in result
        assert "reasoning" in result
        assert "source" in result

    # ── LLM success paths ─────────────────────────────────────────────────

    def test_llm_success_returns_ai_result(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "debugging",
                "intent_confidence": 0.92,
                "complexity": "complex",
                "work_type": "bugfix",
                "reasoning": "Contains error-related keywords.",
            }
        )
        prompt = "Fix the AttributeError in the authentication module that is causing login failures now"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt, org_id="org-1")
        assert result["source"] == "ai"
        assert result["intent"] == "debugging"
        assert result["complexity"] == "complex"
        assert result["work_type"] == "bugfix"
        assert result["intent_confidence"] == 0.92
        run_mock.assert_called_once()

    def test_all_valid_intents_accepted_by_llm(self):
        valid_intents = [
            "code_generation",
            "debugging",
            "refactoring",
            "testing",
            "documentation",
            "architecture",
            "devops",
            "security",
            "code_review",
            "learning",
            "unknown",
        ]
        prompt = "Fix the issue in authentication module that is causing login to fail now"
        for intent in valid_intents:
            run_mock = _make_run_json_agent({"intent": intent, "intent_confidence": 0.7, "complexity": "simple"})
            with _patch_sdk(run_mock):
                from services.metrics.prompt_classifier import classify_intent_with_ai

                result = classify_intent_with_ai(prompt=prompt)
            assert result["intent"] == intent, f"Intent '{intent}' should be accepted"

    def test_llm_passes_all_params(self):
        run_mock = _make_run_json_agent({"intent": "devops", "intent_confidence": 0.85, "complexity": "complex"})
        prompt = "Deploy the authentication service to production using Kubernetes cluster now"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            classify_intent_with_ai(
                prompt=prompt,
                tool_name="Shell",
                file_path="deploy.yaml",
                attachments_count=2,
                composer_mode="agent",
                event_type="completion",
                context_tokens=5000,
                branch_name="main",
                org_id="org-1",
            )
        call_kwargs = run_mock.call_args.kwargs
        llm_input = json.loads(call_kwargs["user_message"])
        assert llm_input["tool_name"] == "Shell"
        assert llm_input["branch_name"] == "main"
        assert llm_input["attachments_count"] == 2

    # ── LLM invalid output → fallback values ──────────────────────────────

    def test_invalid_intent_falls_back_to_deterministic_intent(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "totally_invalid_xyz",
                "intent_confidence": 0.8,
                "complexity": "moderate",
            }
        )
        prompt = "Fix the bug in authentication module that is breaking login flow completely"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert result["source"] == "ai"
        assert result["intent"] != "totally_invalid_xyz"

    def test_invalid_complexity_falls_back_to_deterministic_complexity(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "debugging",
                "intent_confidence": 0.8,
                "complexity": "super_duper_complex",
            }
        )
        prompt = "Fix the bug in authentication module that is breaking login flow completely"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert result["complexity"] in {"simple", "moderate", "complex", "architectural"}
        assert result["complexity"] != "super_duper_complex"

    def test_invalid_confidence_above_range_falls_back(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "debugging",
                "intent_confidence": 2.5,
                "complexity": "simple",
            }
        )
        prompt = "Fix the crash in authentication module that is breaking login flow now"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert 0.0 <= result["intent_confidence"] <= 1.0

    def test_invalid_confidence_negative_falls_back(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "debugging",
                "intent_confidence": -0.5,
                "complexity": "simple",
            }
        )
        prompt = "Fix the crash in authentication module that is breaking login flow here"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert 0.0 <= result["intent_confidence"] <= 1.0

    def test_non_numeric_confidence_falls_back(self):
        run_mock = _make_run_json_agent(
            {
                "intent": "debugging",
                "intent_confidence": "high",
                "complexity": "simple",
            }
        )
        prompt = "Fix the crash in authentication module that breaks the login flow badly"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert 0.0 <= result["intent_confidence"] <= 1.0

    # ── LLM exception path ────────────────────────────────────────────────

    def test_llm_exception_returns_deterministic_fallback(self):
        run_mock = _make_run_json_agent(side_effect=RuntimeError("LLM unavailable"))
        prompt = "Refactor the authentication module to use dependency injection pattern"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert result["source"] == "deterministic_fallback"
        assert "LLM unavailable" in result["reasoning"]
        assert result["work_type"] is None

    def test_llm_exception_fallback_has_valid_intent(self):
        run_mock = _make_run_json_agent(side_effect=ConnectionError("timeout"))
        prompt = "Write unit tests for the payment gateway integration service module"
        with _patch_sdk(run_mock):
            from services.metrics.prompt_classifier import classify_intent_with_ai

            result = classify_intent_with_ai(prompt=prompt)
        assert result["source"] == "deterministic_fallback"
        assert result["intent"] in {
            "code_generation",
            "debugging",
            "refactoring",
            "testing",
            "documentation",
            "architecture",
            "devops",
            "security",
            "unknown",
        }
