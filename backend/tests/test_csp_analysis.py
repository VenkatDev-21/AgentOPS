"""Unit tests for directive-level Content-Security-Policy analysis.

They lock in a directive-level regression: ``'unsafe-inline'`` restricted to
``style-src`` is a low-severity CSS hardening gap, while ``'unsafe-inline'``
or ``'unsafe-eval'`` in ``script-src`` (or its ``default-src`` fallback) is
high severity and described as a script-injection weakness. Evidence must
never contain the raw header value.
"""

from __future__ import annotations

import json

from app.services.csp_analysis import (
    analyze_csp_header,
    build_csp_evidence,
    csp_false_positive_notes,
    csp_finding_text,
    csp_impact_sentence,
    csp_recommended_remediation,
    csp_root_cause_text,
    csp_test_cases,
    parse_csp_header,
    summarize_csp_evidence,
)

EXAMPLE_URL = "https://app.example.test/"
EXAMPLE_CSP = (
    "default-src 'self'; base-uri 'self'; object-src 'none'; "
    "script-src 'self' https://www.googletagmanager.com; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://www.google-analytics.com https://*.google-analytics.com; "
    "font-src 'self'; "
    "connect-src 'self' https://www.google-analytics.com https://*.google-analytics.com "
    "https://*.analytics.google.com https://www.googletagmanager.com; "
    "form-action 'self'; frame-ancestors 'none'"
)
EXAMPLE_COMMIT = "abc123def4567890abc123def4567890abc123de"
EXAMPLE_VERIFICATION = {
    "file_path": "web/vercel.json",
    "start_line": 40,
    "commit_sha": EXAMPLE_COMMIT,
    "affected_directives": ["style-src"],
    "token": "'unsafe-inline'",
    "script_execution_relaxed": False,
    "current_line": "current",
    "recommended_line": "recommended",
}


def test_parse_csp_header_splits_directives_and_keeps_first_occurrence():
    parsed = parse_csp_header(
        "Default-Src 'self'; SCRIPT-SRC 'self' 'unsafe-inline'; "
        "script-src 'none'; ; 123bad x; img-src data:"
    )
    assert list(parsed) == ["default-src", "script-src", "img-src"]
    assert parsed["default-src"] == ["'self'"]
    assert parsed["script-src"] == ["'self'", "'unsafe-inline'"]
    assert parsed["img-src"] == ["data:"]
    assert parse_csp_header("") == {}


def test_style_only_unsafe_inline_is_low_severity_and_directive_specific():
    analysis = analyze_csp_header(EXAMPLE_CSP)
    assert analysis.present is True
    assert len(analysis.unsafe) == 1
    use = analysis.unsafe[0]
    assert use.directive == "style-src"
    assert use.token == "'unsafe-inline'"
    assert use.context == "style"
    assert use.explicit is True
    assert use.mitigated is False
    assert use.affects_scripts is False
    assert use.affects_styles is True
    assert analysis.script_execution_relaxed is False
    assert analysis.style_execution_relaxed is True
    assert analysis.affected_directives == ["style-src"]
    assert analysis.script_directives == []
    assert analysis.style_directives == ["style-src"]
    assert analysis.weak_tokens == ["'unsafe-inline'"]

    text = csp_finding_text(EXAMPLE_URL, analysis)
    assert text["severity"] == "low"
    assert text["title"] == "Content-Security-Policy allows unsafe inline styles"
    assert "in style-src only" in text["description"]
    assert "style-only relaxation" in text["description"]
    assert "weakens script-injection protection" not in text["description"]
    assert "Remove 'unsafe-inline' from style-src" in text["remediation"]


def test_script_src_unsafe_inline_is_high_severity():
    analysis = analyze_csp_header(
        "default-src 'self'; script-src 'self' 'unsafe-inline'"
    )
    assert analysis.script_execution_relaxed is True
    assert analysis.style_execution_relaxed is False
    assert analysis.affected_directives == ["script-src"]
    use = analysis.unsafe[0]
    assert use.directive == "script-src"
    assert use.context == "script"
    assert use.affects_scripts is True
    assert use.affects_styles is False

    text = csp_finding_text(EXAMPLE_URL, analysis)
    assert text["severity"] == "high"
    assert text["title"] == "Content-Security-Policy allows unsafe script execution"
    assert "script-src" in text["description"]
    assert "weakens script-injection (XSS) protection" in text["description"]
    assert "default-src" not in text["description"]


def test_script_and_style_unsafe_inline_are_both_reported_high():
    analysis = analyze_csp_header(
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'"
    )
    assert analysis.script_execution_relaxed is True
    assert analysis.style_execution_relaxed is True
    assert analysis.affected_directives == ["script-src", "style-src"]
    assert analysis.script_directives == ["script-src"]
    assert analysis.style_directives == ["style-src"]
    text = csp_finding_text(EXAMPLE_URL, analysis)
    assert text["severity"] == "high"
    assert text["title"] == "Content-Security-Policy allows unsafe script and style directives"
    assert "script-src" in text["description"]
    assert "style-src" in text["description"]


def test_default_src_fallback_only_applies_when_specific_directive_absent():
    fallback = analyze_csp_header("default-src 'self' 'unsafe-inline'")
    assert len(fallback.unsafe) == 1
    use = fallback.unsafe[0]
    assert use.directive == "default-src"
    assert use.context == "default"
    assert use.explicit is False
    assert use.affects_scripts is True
    assert use.affects_styles is True
    assert fallback.script_execution_relaxed is True
    text = csp_finding_text(EXAMPLE_URL, fallback)
    assert text["severity"] == "high"
    assert "default-src" in text["description"]

    # Both specific directives override the default-src fallback entirely.
    overridden = analyze_csp_header(
        "default-src 'self' 'unsafe-inline'; script-src 'self'; style-src 'self'"
    )
    assert overridden.unsafe == []
    assert overridden.script_execution_relaxed is False
    assert overridden.style_execution_relaxed is False

    # A specific script-src leaves default-src as the style fallback only.
    style_fallback = analyze_csp_header(
        "default-src 'self' 'unsafe-inline'; script-src 'self'"
    )
    assert len(style_fallback.unsafe) == 1
    assert style_fallback.unsafe[0].affects_scripts is False
    assert style_fallback.unsafe[0].affects_styles is True
    assert style_fallback.script_execution_relaxed is False
    style_text = csp_finding_text(EXAMPLE_URL, style_fallback)
    assert style_text["severity"] == "low"
    assert "default-src only" in style_text["description"]


def test_nonce_hash_and_strict_dynamic_mitigate_inline_but_not_unsafe_eval():
    for suffix in ("'nonce-abc123'", "'sha256-abc123'", "'strict-dynamic'"):
        analysis = analyze_csp_header(
            f"script-src 'self' 'unsafe-inline' {suffix}"
        )
        assert analysis.unsafe[0].mitigated is True, suffix
        assert analysis.script_execution_relaxed is False, suffix
        text = csp_finding_text(EXAMPLE_URL, analysis)
        assert text["severity"] == "low", suffix
        assert (
            text["title"]
            == "Content-Security-Policy lists unsafe script token alongside a mitigation"
        )

    # A nonce never mitigates 'unsafe-eval'.
    eval_analysis = analyze_csp_header(
        "script-src 'self' 'unsafe-eval' 'nonce-abc123'"
    )
    assert eval_analysis.unsafe[0].token == "'unsafe-eval'"
    assert eval_analysis.unsafe[0].mitigated is False
    assert eval_analysis.script_execution_relaxed is True
    eval_text = csp_finding_text(EXAMPLE_URL, eval_analysis)
    assert eval_text["severity"] == "high"
    assert eval_text["title"] == "Content-Security-Policy allows unsafe script execution"

    style_nonce = analyze_csp_header(
        "style-src 'self' 'unsafe-inline' 'nonce-abc123'"
    )
    assert style_nonce.unsafe[0].mitigated is True
    assert style_nonce.style_execution_relaxed is False
    style_text = csp_finding_text(EXAMPLE_URL, style_nonce)
    assert style_text["severity"] == "low"
    assert (
        style_text["title"]
        == "Content-Security-Policy lists unsafe style token alongside a mitigation"
    )


def test_unsafe_tokens_in_style_or_irrelevant_directives_do_not_raise_severity():
    # Browsers ignore 'unsafe-eval' in style directives.
    style_eval = analyze_csp_header("script-src 'self'; style-src 'self' 'unsafe-eval'")
    assert style_eval.unsafe == []
    assert style_eval.script_execution_relaxed is False
    assert style_eval.style_execution_relaxed is False

    # Irrelevant directives are not flagged.
    img = analyze_csp_header("script-src 'self'; img-src 'self' 'unsafe-inline'")
    assert img.unsafe == []

    # 'unsafe-inline' is still flagged in a style directive that also lists unsafe-eval.
    mixed = analyze_csp_header(
        "script-src 'self'; style-src 'self' 'unsafe-inline' 'unsafe-eval'"
    )
    assert [(use.directive, use.token) for use in mixed.unsafe] == [
        ("style-src", "'unsafe-inline'")
    ]
    assert mixed.script_execution_relaxed is False
    assert mixed.style_execution_relaxed is True


def test_evidence_is_sanitized_and_never_stores_raw_header():
    analysis = analyze_csp_header(EXAMPLE_CSP)
    evidence = build_csp_evidence(EXAMPLE_URL, analysis)
    assert evidence["url"] == EXAMPLE_URL
    assert evidence["weak_directives"] == ["'unsafe-inline'"]
    assert evidence["affected_directives"] == ["style-src"]
    assert evidence["script_execution_relaxed"] is False
    assert evidence["style_execution_relaxed"] is True
    assert evidence["header_value_stored"] is False
    assert evidence["directives_present"][:5] == [
        "default-src",
        "base-uri",
        "object-src",
        "script-src",
        "style-src",
    ]
    assert "frame-ancestors" in evidence["directives_present"]
    assert evidence["unsafe_directives"] == [
        {
            "directive": "style-src",
            "token": "'unsafe-inline'",
            "context": "style",
            "explicit": True,
            "mitigated": False,
            "affects_scripts": False,
            "affects_styles": True,
        }
    ]
    rendered = json.dumps(evidence)
    assert "googletagmanager" not in rendered
    assert "default-src 'self'" not in rendered


def test_legacy_evidence_without_directive_is_not_guessed():
    evidence = {"url": EXAMPLE_URL, "weak_directives": ["'unsafe-inline'"]}
    summary = summarize_csp_evidence(evidence)
    assert summary["tokens"] == ["'unsafe-inline'"]
    assert summary["affected_directives"] == []
    assert summary["directive_detail_known"] is False
    assert summary["script_execution_relaxed"] is None
    assert summary["style_relaxed"] is False
    assert summary["verified"] is False

    impact = csp_impact_sentence(evidence)
    assert "does not record which directive" in impact
    assert "style-src (CSS hardening) or script-src (XSS exposure)" in impact

    root_cause = csp_root_cause_text(evidence)
    assert "does not record which directive" in root_cause
    assert "not in script-src or default-src" not in root_cause

    remediation = csp_recommended_remediation(evidence)
    assert "First confirm the exact directive" in remediation
    assert "is only in style-src" in remediation
    assert "low-severity CSS hardening gap" in remediation

    cases = csp_test_cases(evidence)
    assert cases[0].startswith("The deployed response for the target URL includes")
    assert "A fresh website audit no longer reports WEBSITE-WEAK-CSP." in cases
    assert not any("web/vercel.json" in case for case in cases)

    notes = csp_false_positive_notes(evidence)
    assert "does not record which directive" in notes[0]
    assert len(notes) == 1


def test_verification_resolves_legacy_style_only_evidence():
    evidence = {"url": EXAMPLE_URL, "weak_directives": ["'unsafe-inline'"]}
    summary = summarize_csp_evidence(evidence, EXAMPLE_VERIFICATION)
    assert summary["affected_directives"] == ["style-src"]
    assert summary["script_execution_relaxed"] is False
    assert summary["style_relaxed"] is True
    assert summary["directive_detail_known"] is True
    assert summary["verified"] is True
    assert summary["file_path"] == "web/vercel.json"
    assert summary["start_line"] == 40
    assert summary["commit_sha"] == EXAMPLE_COMMIT

    impact = csp_impact_sentence(evidence, EXAMPLE_VERIFICATION)
    assert "appears only in style-src" in impact
    assert "does not permit inline script execution" in impact

    root_cause = csp_root_cause_text(evidence, EXAMPLE_VERIFICATION)
    assert "only in style-src, not in script-src or default-src" in root_cause
    assert "rather than script injection" in root_cause
    assert "web/vercel.json:40 (commit abc123def456)" in root_cause

    remediation = csp_recommended_remediation(evidence, EXAMPLE_VERIFICATION)
    assert "Style-only CSP hardening gap" in remediation
    assert "web/vercel.json:40 (commit abc123def456)" in remediation
    assert "while script-src remains strict" in remediation
    assert "Verified target line: replace `current` with `recommended`." in remediation

    cases = csp_test_cases(evidence, EXAMPLE_VERIFICATION)
    assert (
        "The deployed Content-Security-Policy keeps style-src free of 'unsafe-inline' "
        "while script-src remains strict."
    ) in cases[0]
    assert "Key pages still render with external stylesheets" in cases[1]
    assert "A fresh website audit no longer reports WEBSITE-WEAK-CSP." in cases
    assert (
        "The configuration line at web/vercel.json:40 no longer contains the unsafe "
        "token after the change."
    ) in cases

    notes = csp_false_positive_notes(evidence, EXAMPLE_VERIFICATION)
    assert "only in style-src, not script-src" in notes[0]
    assert "web/vercel.json:40 (commit abc123def456)" in notes[1]


def test_fresh_evidence_style_only_matches_verification_interpretation():
    evidence = build_csp_evidence(EXAMPLE_URL, analyze_csp_header(EXAMPLE_CSP))
    summary = summarize_csp_evidence(evidence, EXAMPLE_VERIFICATION)
    assert summary["script_execution_relaxed"] is False
    assert summary["style_relaxed"] is True
    assert summary["affected_directives"] == ["style-src"]

    root_cause = csp_root_cause_text(evidence, EXAMPLE_VERIFICATION)
    assert "only in style-src, not in script-src or default-src" in root_cause
    assert "Human source verification confirms the responsible line is web/vercel.json:40" in root_cause

    cases = csp_test_cases(evidence, EXAMPLE_VERIFICATION)
    assert len(cases) == 4
    assert all("unsafe-eval" not in case for case in cases)
