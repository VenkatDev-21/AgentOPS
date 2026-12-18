"""Directive-level Content-Security-Policy analysis.

The website audit stores only sanitized facts about a CSP header: directive
names, unsafe tokens, script/style context and mitigation flags. The full
header value is never persisted because it can contain application-specific
nonces, hostnames or other values that are not needed to explain a finding.

The same helpers also interpret evidence stored by older scanner versions
(which only recorded the unsafe token) and merge in a human source
verification record, so investigations can distinguish ``style-src`` from
``script-src`` without inventing facts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SCRIPT_DIRECTIVES = frozenset({"script-src", "script-src-elem", "script-src-attr"})
STYLE_DIRECTIVES = frozenset({"style-src", "style-src-elem", "style-src-attr"})
UNSAFE_TOKENS = ("'unsafe-inline'", "'unsafe-eval'")
_DIRECTIVE_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
_MITIGATION_PREFIXES = ("'nonce-", "'sha256-", "'sha384-", "'sha512-")


@dataclass(frozen=True)
class CspUnsafeUse:
    """One unsafe token found in one parsed directive."""

    directive: str
    token: str
    context: str  # "script" | "style" | "default"
    explicit: bool
    mitigated: bool
    affects_scripts: bool
    affects_styles: bool

    def to_evidence(self) -> dict:
        return {
            "directive": self.directive,
            "token": self.token,
            "context": self.context,
            "explicit": self.explicit,
            "mitigated": self.mitigated,
            "affects_scripts": self.affects_scripts,
            "affects_styles": self.affects_styles,
        }


@dataclass
class CspAnalysis:
    present: bool
    directives: list[str]
    unsafe: list[CspUnsafeUse]
    script_execution_relaxed: bool
    style_execution_relaxed: bool

    @property
    def weak_tokens(self) -> list[str]:
        tokens: list[str] = []
        for use in self.unsafe:
            if use.token not in tokens:
                tokens.append(use.token)
        return tokens

    @property
    def affected_directives(self) -> list[str]:
        directives: list[str] = []
        for use in self.unsafe:
            if use.directive not in directives:
                directives.append(use.directive)
        return directives

    @property
    def script_directives(self) -> list[str]:
        return list(dict.fromkeys(use.directive for use in self.unsafe if use.affects_scripts))

    @property
    def style_directives(self) -> list[str]:
        return list(dict.fromkeys(use.directive for use in self.unsafe if use.affects_styles))


def parse_csp_header(header: str) -> dict[str, list[str]]:
    """Split a CSP header into ``{directive: [source expressions]}``.

    Directive names are lowercased; the first occurrence of a repeated
    directive wins, matching browser enforcement. Tokens are kept as written
    (for example ``'unsafe-inline'``) so quoted keywords stay recognisable.
    """
    directives: dict[str, list[str]] = {}
    for raw in (header or "").split(";"):
        part = raw.strip()
        if not part:
            continue
        tokens = part.split()
        name = tokens[0].lower()
        if not _DIRECTIVE_NAME.match(name) or name in directives:
            continue
        directives[name] = [token for token in tokens[1:] if token]
    return directives


def _has_nonce_or_hash(tokens: list[str]) -> bool:
    for token in tokens:
        lowered = token.lower()
        if lowered.startswith(_MITIGATION_PREFIXES):
            return True
    return False


def analyze_csp_header(header: str) -> CspAnalysis:
    """Parse a CSP header and classify every unsafe token by directive."""
    directives = parse_csp_header(header)
    if not directives:
        return CspAnalysis(
            present=bool((header or "").strip()),
            directives=[],
            unsafe=[],
            script_execution_relaxed=False,
            style_execution_relaxed=False,
        )

    unsafe: list[CspUnsafeUse] = []
    for name, values in directives.items():
        lowered = [value.lower() for value in values]
        tokens = [token for token in UNSAFE_TOKENS if token in lowered]
        if not tokens:
            continue
        has_nonce = _has_nonce_or_hash(values)
        has_strict_dynamic = "'strict-dynamic'" in lowered

        if name in SCRIPT_DIRECTIVES:
            for token in tokens:
                if token == "'unsafe-inline'":
                    mitigated = has_nonce or has_strict_dynamic
                else:
                    # Nonces, hashes and 'strict-dynamic' never mitigate 'unsafe-eval'.
                    mitigated = False
                unsafe.append(
                    CspUnsafeUse(
                        directive=name,
                        token=token,
                        context="script",
                        explicit=True,
                        mitigated=mitigated,
                        affects_scripts=True,
                        affects_styles=False,
                    )
                )
        elif name in STYLE_DIRECTIVES:
            # Browsers ignore 'unsafe-eval' in style directives, so do not report it.
            for token in tokens:
                if token != "'unsafe-inline'":
                    continue
                unsafe.append(
                    CspUnsafeUse(
                        directive=name,
                        token=token,
                        context="style",
                        explicit=True,
                        mitigated=has_nonce,
                        affects_scripts=False,
                        affects_styles=True,
                    )
                )
        elif name == "default-src":
            # default-src is a fallback: it only applies where the specific
            # directive is absent.
            script_fallback = "script-src" not in directives
            style_fallback = "style-src" not in directives
            for token in tokens:
                if token == "'unsafe-eval'":
                    if not script_fallback:
                        continue
                    unsafe.append(
                        CspUnsafeUse(
                            directive=name,
                            token=token,
                            context="default",
                            explicit=False,
                            mitigated=False,
                            affects_scripts=True,
                            affects_styles=False,
                        )
                    )
                    continue
                affects_scripts = script_fallback
                affects_styles = style_fallback
                if not affects_scripts and not affects_styles:
                    continue
                unsafe.append(
                    CspUnsafeUse(
                        directive=name,
                        token=token,
                        context="default",
                        explicit=False,
                        mitigated=has_nonce,
                        affects_scripts=affects_scripts,
                        affects_styles=affects_styles,
                    )
                )
        # Other directives (img-src, object-src, ...) ignore unsafe tokens in
        # browsers, so flagging them would be a false positive.

    script_relaxed = any(
        use.affects_scripts and not use.mitigated for use in unsafe
    )
    style_relaxed = any(
        use.affects_styles and use.token == "'unsafe-inline'" and not use.mitigated
        for use in unsafe
    )
    return CspAnalysis(
        present=True,
        directives=list(directives),
        unsafe=unsafe,
        script_execution_relaxed=script_relaxed,
        style_execution_relaxed=style_relaxed,
    )


def build_csp_evidence(url: str, analysis: CspAnalysis) -> dict:
    """Sanitized evidence for storage; the raw header is deliberately omitted."""
    return {
        "url": url,
        "weak_directives": analysis.weak_tokens,
        "affected_directives": analysis.affected_directives,
        "unsafe_directives": [use.to_evidence() for use in analysis.unsafe],
        "script_execution_relaxed": analysis.script_execution_relaxed,
        "style_execution_relaxed": analysis.style_execution_relaxed,
        "has_mitigation": any(use.mitigated for use in analysis.unsafe),
        "directives_present": analysis.directives,
        "header_value_stored": False,
    }


def _format_tokens(tokens: list[str]) -> str:
    return ", ".join(tokens) if tokens else "'unsafe-inline'"


def _format_directives(directives: list[str]) -> str:
    return ", ".join(directives) if directives else "an unknown directive"


def csp_finding_text(url: str, analysis: CspAnalysis) -> dict:
    """Accurate title, description, severity and remediation for the rule."""
    script_uses = [
        use for use in analysis.unsafe if use.affects_scripts and not use.mitigated
    ]
    style_uses = [
        use for use in analysis.unsafe if use.affects_styles and not use.mitigated
    ]
    script_tokens = list(dict.fromkeys(use.token for use in analysis.unsafe if use.affects_scripts))
    style_tokens = list(dict.fromkeys(use.token for use in analysis.unsafe if use.affects_styles))
    script_dirs = list(dict.fromkeys(use.directive for use in analysis.unsafe if use.affects_scripts))
    style_dirs = list(dict.fromkeys(use.directive for use in analysis.unsafe if use.affects_styles))

    if script_uses:
        severity = "high"
        if style_uses:
            title = "Content-Security-Policy allows unsafe script and style directives"
            description = (
                f"The Content-Security-Policy header on {url} allows {_format_tokens(script_tokens)} "
                f"in {_format_directives(script_dirs)}, which weakens script-injection protection, and "
                f"also allows {_format_tokens(style_tokens)} in {_format_directives(style_dirs)}."
            )
        else:
            title = "Content-Security-Policy allows unsafe script execution"
            description = (
                f"The Content-Security-Policy header on {url} includes "
                f"{_format_tokens(script_tokens)} in {_format_directives(script_dirs)}, which weakens "
                "script-injection (XSS) protection in browsers."
            )
        remediation = (
            "Remove 'unsafe-inline' and 'unsafe-eval' from script-executing directives: serve inline "
            "scripts with a per-response nonce or hash (or move them to external files) and keep strict "
            "sources. Update the configuration owned by the layer that serves the response (for example "
            "vercel.json or the reverse proxy), redeploy and re-run the website audit."
        )
    elif style_uses:
        severity = "low"
        title = "Content-Security-Policy allows unsafe inline styles"
        description = (
            f"The Content-Security-Policy header on {url} includes 'unsafe-inline' in "
            f"{_format_directives(style_dirs)} only. Script-executing directives do not allow unsafe "
            "inline or eval, so script execution remains restricted; this is a style-only relaxation "
            "that weakens CSS injection protection."
        )
        remediation = (
            "Remove 'unsafe-inline' from style-src and move inline style attributes/blocks to external "
            "stylesheets (or allow them with nonces/hashes where supported), keeping script-src free of "
            "unsafe tokens. Update the configuration owned by the layer that serves the response and "
            "re-run the website audit."
        )
    elif script_tokens:
        severity = "low"
        title = "Content-Security-Policy lists unsafe script token alongside a mitigation"
        description = (
            f"The Content-Security-Policy header on {url} lists {_format_tokens(script_tokens)} in "
            f"{_format_directives(script_dirs)}, but the same directive also contains a nonce/hash or "
            "'strict-dynamic', so modern browsers ignore 'unsafe-inline' for scripts. Removing the token "
            "still protects older browsers."
        )
        remediation = (
            "Remove 'unsafe-inline' from script directives once nonce/hash-based script loading is "
            "confirmed in all supported browsers, then redeploy and re-run the website audit."
        )
    elif style_tokens:
        severity = "low"
        title = "Content-Security-Policy lists unsafe style token alongside a mitigation"
        description = (
            f"The Content-Security-Policy header on {url} lists 'unsafe-inline' in "
            f"{_format_directives(style_dirs)}, but a nonce or hash is present so modern browsers ignore "
            "it. Remove the token for consistent behaviour across browsers."
        )
        remediation = (
            "Remove 'unsafe-inline' from style directives and rely on the nonce/hash already present, "
            "then redeploy and re-run the website audit."
        )
    else:
        severity = "low"
        title = "Content-Security-Policy contains an unsafe directive"
        description = (
            f"The Content-Security-Policy header on {url} contains an unsafe token in "
            f"{_format_directives(analysis.affected_directives)}."
        )
        remediation = (
            "Review the affected directives and replace unsafe tokens with nonces, hashes or external "
            "sources, then redeploy and re-run the website audit."
        )
    return {
        "title": title,
        "description": description,
        "severity": severity,
        "remediation": remediation,
        "confidence": 0.9,
    }


# ------------------------------------------------------------------ interpretation
def _normalise_tokens(value) -> list[str]:
    tokens: list[str] = []
    if not isinstance(value, (list, tuple)):
        return tokens
    for item in value:
        token = str(item or "").strip().lower()
        if token and token not in tokens:
            tokens.append(token)
    return tokens


def summarize_csp_evidence(
    evidence: dict | None, verification: dict | None = None
) -> dict:
    """Describe stored CSP evidence plus an optional source verification record.

    Returns directive facts when known and marks them ``None``/unknown rather
    than guessing for legacy evidence that only recorded the unsafe token.
    """
    evidence = evidence if isinstance(evidence, dict) else {}
    verification = verification if isinstance(verification, dict) else {}

    tokens = _normalise_tokens(evidence.get("weak_directives"))
    directives: list[str] = []
    script_relaxed: bool | None = None
    style_relaxed: bool | None = None

    unsafe = evidence.get("unsafe_directives")
    if isinstance(unsafe, list) and unsafe:
        saw_script = False
        saw_style = False
        for item in unsafe:
            if not isinstance(item, dict):
                continue
            directive = str(item.get("directive") or "").strip().lower()
            if directive and directive not in directives:
                directives.append(directive)
            token = str(item.get("token") or "").strip().lower()
            if token and token not in tokens:
                tokens.append(token)
            mitigated = bool(item.get("mitigated"))
            if item.get("affects_scripts"):
                saw_script = True
                if not mitigated:
                    script_relaxed = True
            if item.get("affects_styles"):
                saw_style = True
                if token == "'unsafe-inline'" and not mitigated:
                    style_relaxed = True
        if script_relaxed is None and saw_script:
            script_relaxed = False
        if style_relaxed is None and saw_style:
            style_relaxed = False

    if not directives:
        directives = [
            str(item).strip().lower()
            for item in (evidence.get("affected_directives") or [])
            if str(item).strip()
        ]
    if not directives:
        directives = [
            str(item).strip().lower()
            for item in (verification.get("affected_directives") or [])
            if str(item).strip()
        ]
    if not tokens:
        token = str(verification.get("token") or "").strip().lower()
        if token:
            tokens = [token]

    if script_relaxed is None:
        if isinstance(evidence.get("script_execution_relaxed"), bool):
            script_relaxed = evidence["script_execution_relaxed"]
        elif isinstance(verification.get("script_execution_relaxed"), bool):
            script_relaxed = verification["script_execution_relaxed"]
        elif directives:
            script_relaxed = any(
                directive in SCRIPT_DIRECTIVES or directive == "default-src"
                for directive in directives
            )
    if style_relaxed is None:
        if isinstance(evidence.get("style_execution_relaxed"), bool):
            style_relaxed = evidence["style_execution_relaxed"]
        elif isinstance(verification.get("style_execution_relaxed"), bool):
            style_relaxed = verification["style_execution_relaxed"]
        elif directives:
            style_relaxed = any(
                directive in STYLE_DIRECTIVES for directive in directives
            ) and bool(tokens)
        elif "'unsafe-inline'" in tokens and script_relaxed is False:
            style_relaxed = True

    script_directives = [
        directive
        for directive in directives
        if directive in SCRIPT_DIRECTIVES or directive == "default-src"
    ]
    style_directives = [
        directive for directive in directives if directive in STYLE_DIRECTIVES
    ]
    file_path = str(verification.get("file_path") or "").strip()
    start_line = verification.get("start_line")
    verified = bool(file_path and start_line)
    commit_sha = str(verification.get("commit_sha") or "").strip()
    return {
        "tokens": tokens,
        "token_phrase": _format_tokens(tokens),
        "affected_directives": directives,
        "directive_phrase": _format_directives(directives),
        "script_directives": script_directives,
        "style_directives": style_directives,
        "script_execution_relaxed": script_relaxed,
        "style_relaxed": bool(style_relaxed),
        "directive_detail_known": bool(directives),
        "verified": verified,
        "file_path": file_path,
        "start_line": start_line,
        "end_line": verification.get("end_line"),
        "commit_sha": commit_sha,
    }


def _verified_location(summary: dict) -> str:
    if not summary["verified"]:
        return ""
    end = summary["end_line"]
    location = f"{summary['file_path']}:{summary['start_line']}"
    if end and end != summary["start_line"]:
        location += f"-{end}"
    if summary["commit_sha"]:
        location += f" (commit {summary['commit_sha'][:12]})"
    return location


def csp_impact_sentence(evidence: dict | None, verification: dict | None = None) -> str:
    summary = summarize_csp_evidence(evidence, verification)
    if summary["script_execution_relaxed"] is True:
        directives = _format_directives(summary["script_directives"] or summary["affected_directives"])
        return (
            f"{summary['token_phrase']} appears in the script-executing directive(s) {directives}, "
            "which weakens the browser's main defence against Cross-Site Scripting (XSS) if any "
            "injection point exists."
        )
    if summary["script_execution_relaxed"] is False and (
        summary["style_directives"] or summary["style_relaxed"]
    ):
        style_dir = _format_directives(summary["style_directives"] or ["style-src"])
        return (
            f"'unsafe-inline' appears only in {style_dir} (not in script-src or default-src), which "
            "weakens CSS-injection protection but does not permit inline script execution; script "
            "execution remains restricted."
        )
    if summary["directive_detail_known"]:
        return (
            f"The Content-Security-Policy includes {summary['token_phrase']} in "
            f"{summary['directive_phrase']}, which weakens browser content-injection protections for "
            "that directive."
        )
    return (
        "The Content-Security-Policy includes 'unsafe-inline', which can weaken protection against "
        "content injection. The stored evidence does not record which directive contained it, so "
        "confirm whether it is style-src (CSS hardening) or script-src (XSS exposure)."
    )


def csp_root_cause_text(evidence: dict | None, verification: dict | None = None) -> str:
    summary = summarize_csp_evidence(evidence, verification)
    if summary["script_execution_relaxed"] is True:
        directives = _format_directives(summary["script_directives"] or summary["affected_directives"])
        text = (
            f"The Content-Security-Policy returned by the deployed site allows "
            f"{summary['token_phrase']} in {directives}, a script-executing directive. Inline or "
            "eval-based scripts can therefore run, undermining CSP protection against script injection."
        )
    elif summary["script_execution_relaxed"] is False and (
        summary["style_directives"] or summary["style_relaxed"]
    ):
        style_dir = _format_directives(summary["style_directives"] or ["style-src"])
        text = (
            f"The Content-Security-Policy returned by the deployed site includes "
            f"{summary['token_phrase']} only in {style_dir}, not in script-src or default-src. "
            "Script execution remains restricted; the weakness is relaxed CSS-injection protection "
            "rather than script injection."
        )
    elif summary["directive_detail_known"]:
        text = (
            f"The Content-Security-Policy returned by the deployed site includes "
            f"{summary['token_phrase']} in {summary['directive_phrase']}, which relaxes "
            "content-injection protection for that directive."
        )
    else:
        text = (
            "The Content-Security-Policy returned by the deployed site contains 'unsafe-inline' or "
            "'unsafe-eval' in a directive the audit rule treats as weak. The stored scanner evidence "
            "does not record which directive, so the exact browser impact must be confirmed from the "
            "deployed header or the configuration that sets it."
        )
    text += (
        " The header is applied by whichever layer serves the response (hosting/CDN or reverse-proxy "
        "configuration), not necessarily application code."
    )
    location = _verified_location(summary)
    if location:
        text += (
            f" Human source verification confirms the responsible line is {location}, which sets the "
            f"{', '.join(summary['affected_directives']) or 'affected'} header value."
        )
    return text[:4000]


def csp_recommended_remediation(
    evidence: dict | None, verification: dict | None = None
) -> str:
    summary = summarize_csp_evidence(evidence, verification)
    location = _verified_location(summary)
    location_phrase = f" at {location}" if location else ""
    if summary["script_execution_relaxed"] is True:
        directives = _format_directives(summary["script_directives"] or summary["affected_directives"])
        text = (
            f"Remove 'unsafe-inline' and 'unsafe-eval' from {directives}{location_phrase}. Serve "
            "inline scripts with a per-response nonce or hash (or move them to external files) and "
            "keep strict sources. Update the configuration owned by the layer that serves the "
            "response (for example vercel.json or the reverse proxy), redeploy and re-run the "
            "website audit."
        )
    elif summary["script_execution_relaxed"] is False and (
        summary["style_directives"] or summary["style_relaxed"]
    ):
        style_dir = _format_directives(summary["style_directives"] or ["style-src"])
        text = (
            f"Style-only CSP hardening gap: 'unsafe-inline' appears in {style_dir}{location_phrase}, "
            "while script-src remains strict. Remove 'unsafe-inline' from style-src (move inline "
            "style attributes/blocks to external stylesheets, or allow them with nonces/hashes where "
            "supported), keep script-src free of unsafe tokens, then redeploy and re-run the website "
            "audit."
        )
        current = str(verification.get("current_line") or "").strip() if verification else ""
        recommended = str(verification.get("recommended_line") or "").strip() if verification else ""
        if current and recommended:
            text += f" Verified target line: replace `{current}` with `{recommended}`."
    elif summary["directive_detail_known"]:
        text = (
            f"The Content-Security-Policy includes {summary['token_phrase']} in "
            f"{summary['directive_phrase']}{location_phrase}. Replace unsafe tokens with nonces, "
            "hashes or external sources for those directives, redeploy and re-run the website audit."
        )
    else:
        text = (
            "First confirm the exact directive in the deployed Content-Security-Policy header and in "
            "the source configuration that sets it (for example vercel.json or the reverse proxy). If "
            "'unsafe-inline' is only in style-src, treat it as a low-severity CSS hardening gap and "
            "remove it from style-src; if it is in script-src or default-src, remove it using "
            "nonces/hashes or external scripts. Redeploy and re-run the website audit."
        )
        if location:
            text += f" Source verification locates the responsible line at {location}."
    return text[:4000]


def csp_test_cases(
    evidence: dict | None,
    verification: dict | None = None,
    *,
    rule_id: str = "WEBSITE-WEAK-CSP",
) -> list[str]:
    summary = summarize_csp_evidence(evidence, verification)
    cases: list[str] = []
    if summary["script_execution_relaxed"] is True:
        cases.append(
            "The deployed script-src no longer contains 'unsafe-inline' or 'unsafe-eval'; inline "
            "scripts that remain use a nonce or hash and still execute correctly."
        )
    elif summary["script_execution_relaxed"] is False and (
        summary["style_directives"] or summary["style_relaxed"]
    ):
        style_dir = _format_directives(summary["style_directives"] or ["style-src"])
        cases.append(
            f"The deployed Content-Security-Policy keeps {style_dir} free of 'unsafe-inline' while "
            "script-src remains strict."
        )
        cases.append(
            "Key pages still render with external stylesheets and show no new CSP style violations "
            "(for example charts, modals and form states)."
        )
    else:
        cases.append(
            "The deployed response for the target URL includes the intended Content-Security-Policy "
            "header."
        )
        cases.append(
            "Key pages still render and function without new CSP violations after the change."
        )
    cases.append(f"A fresh website audit no longer reports {rule_id}.")
    location = _verified_location(summary)
    if location:
        cases.append(
            f"The configuration line at {summary['file_path']}:{summary['start_line']} no longer "
            "contains the unsafe token after the change."
        )
    return cases[:6]


def csp_false_positive_notes(
    evidence: dict | None, verification: dict | None = None
) -> list[str]:
    summary = summarize_csp_evidence(evidence, verification)
    notes: list[str] = []
    if summary["script_execution_relaxed"] is True:
        notes.append(
            "'unsafe-inline' or 'unsafe-eval' is recorded in a script-executing directive; verify "
            "whether a nonce, hash or 'strict-dynamic' is also present in the deployed header."
        )
    elif summary["script_execution_relaxed"] is False and (
        summary["style_directives"] or summary["style_relaxed"]
    ):
        notes.append(
            "Evidence shows 'unsafe-inline' only in style-src, not script-src: this is a CSS "
            "hardening gap rather than a script-injection weakness."
        )
    elif summary["directive_detail_known"]:
        notes.append(
            f"Unsafe tokens are recorded in {summary['directive_phrase']}; confirm the directive in "
            "the deployed header before rating the impact."
        )
    else:
        notes.append(
            "Stored scanner evidence does not record which directive contained the unsafe token; "
            "confirm whether it is style-src (lower impact) or script-src (higher impact)."
        )
    location = _verified_location(summary)
    if location:
        notes.append(
            f"Human source verification confirms the responsible line is {location}; the deployed "
            "response remains the source of truth for what browsers enforce."
        )
    return notes


__all__ = [
    "CspAnalysis",
    "CspUnsafeUse",
    "SCRIPT_DIRECTIVES",
    "STYLE_DIRECTIVES",
    "analyze_csp_header",
    "build_csp_evidence",
    "csp_false_positive_notes",
    "csp_finding_text",
    "csp_impact_sentence",
    "csp_recommended_remediation",
    "csp_root_cause_text",
    "csp_test_cases",
    "parse_csp_header",
    "summarize_csp_evidence",
]
