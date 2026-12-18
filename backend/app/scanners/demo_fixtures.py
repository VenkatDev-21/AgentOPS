"""Recorded scanner payloads for clearly labelled synthetic repositories.

These are *fixtures*, not scanner runs. They exist so the queue, normalization,
deduplication, triage and patch-review paths can be exercised end to end on a
machine without a sandbox. Every row created from them carries ``is_demo=True``
and the API/UI label it as synthetic. Nothing here executes repository code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DEMO_NOTICE = (
    "Synthetic scanner output replayed from a fixture. No repository code was "
    "executed and no external scanner ran."
)


@dataclass(frozen=True, slots=True)
class DemoScanBundle:
    scanner: str
    normalizer: str
    payload: Any


_DEMO_RUFF = [
    {
        "code": "F401",
        "message": "`typing.Any` imported but unused",
        "filename": "app/payments/charge.py",
        "location": {"row": 4, "column": 1},
        "end_location": {"row": 4, "column": 20},
        "url": "https://docs.astral.sh/ruff/rules/unused-import",
        "fix": {"applicability": "safe"},
    },
    # Deliberately non-sensitive path so the synthetic F401 demo can exercise
    # deterministic patch generation, static validation and human approval.
    # Every finding from this fixture is still labelled is_demo=True.
    {
        "code": "F401",
        "message": "`os` imported but unused",
        "filename": "app/utils/helpers.py",
        "location": {"row": 2, "column": 1},
        "end_location": {"row": 2, "column": 10},
        "url": "https://docs.astral.sh/ruff/rules/unused-import",
        "fix": {"applicability": "safe"},
    },
    {
        "code": "E501",
        "message": "Line too long (128 > 100)",
        "filename": "app/payments/charge.py",
        "location": {"row": 58, "column": 101},
        "end_location": {"row": 58, "column": 128},
    },
    {
        "code": "F841",
        "message": "Local variable `retry_count` is assigned to but never used",
        "filename": "app/payments/retry.py",
        "location": {"row": 31, "column": 5},
        "end_location": {"row": 31, "column": 22},
    },
    {
        "code": "B008",
        "message": "Do not perform function call in argument defaults",
        "filename": "app/api/routes.py",
        "location": {"row": 17, "column": 30},
        "end_location": {"row": 17, "column": 46},
    },
]

_DEMO_BANDIT = {
    "results": [
        {
            "test_id": "B105",
            "test_name": "hardcoded_password_string",
            "issue_severity": "HIGH",
            "issue_confidence": "MEDIUM",
            "filename": "app/payments/gateway.py",
            "line_number": 22,
            "code": "API_TOKEN = \"sk_live_demo_do_not_use_1234\"\n",
            "issue_text": "Possible hardcoded password: 'sk_live_demo_do_not_use_1234'",
            "more_info": "https://bandit.readthedocs.io/en/latest/plugins/b105_hardcoded_password_string.html",
            "issue_cwe": {"id": 798},
        },
        {
            "test_id": "B608",
            "test_name": "hardcoded_sql_expressions",
            "issue_severity": "MEDIUM",
            "issue_confidence": "HIGH",
            "filename": "app/reports/query.py",
            "line_number": 41,
            "code": "cursor.execute(\"SELECT * FROM charges WHERE id = \" + charge_id)\n",
            "issue_text": "Possible SQL injection vector through string-based query construction.",
            "more_info": "https://bandit.readthedocs.io/en/latest/plugins/b608_hardcoded_sql_expressions.html",
            "issue_cwe": {"id": 89},
        },
    ]
}

_DEMO_ESLINT = [
    {
        "filePath": "src/payments/checkout.ts",
        "messages": [
            {
                "ruleId": "no-unused-vars",
                "severity": 2,
                "message": "'legacyToken' is assigned a value but never used.",
                "line": 12,
                "column": 7,
                "endLine": 12,
            },
            {
                "ruleId": "eqeqeq",
                "severity": 1,
                "message": "Expected '===' and instead saw '=='.",
                "line": 44,
                "column": 11,
                "endLine": 44,
            },
        ],
    },
    {
        "filePath": "src/api/client.ts",
        "messages": [
            {
                "ruleId": "@typescript-eslint/no-explicit-any",
                "severity": 1,
                "message": "Unexpected any. Specify a different type.",
                "line": 8,
                "column": 24,
                "endLine": 8,
            }
        ],
    },
]

_DEMO_NPM_AUDIT = {
    "vulnerabilities": {
        "lodash": {
            "severity": "high",
            "via": [
                {
                    "source": 1095292,
                    "title": "Prototype pollution in lodash.merge",
                    "cwe": ["CWE-1321"],
                }
            ],
            "range": "<4.17.21",
            "fixAvailable": {"name": "lodash", "version": "4.17.21"},
        },
        "axios": {
            "severity": "moderate",
            "via": [{"source": 1096123, "title": "SSRF in axios adapter", "cwe": ["CWE-918"]}],
            "range": "<1.7.4",
            "fixAvailable": True,
        },
    }
}

_DEMO_SARIF = {
    "runs": [
        {
            "tool": {
                "driver": {
                    "name": "SpotBugs",
                    "rules": [
                        {
                            "id": "SQL_INJECTION_JDBC",
                            "name": "SQL_INJECTION_JDBC",
                            "properties": {"category": "security"},
                        }
                    ],
                }
            },
            "results": [
                {
                    "ruleId": "SQL_INJECTION_JDBC",
                    "level": "error",
                    "message": {
                        "text": "Query built from user-controlled input in ChargeRepository.find()."
                    },
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {
                                    "uri": "src/main/java/com/acme/payments/ChargeRepository.java"
                                },
                                "region": {
                                    "startLine": 63,
                                    "endLine": 63,
                                    "snippet": {
                                        "text": (
                                            'statement.execute("SELECT * FROM charges '
                                            'WHERE id = " + id);'
                                        )
                                    },
                                },
                            }
                        }
                    ],
                },
                {
                    "ruleId": "REC_CATCH_EXCEPTION",
                    "level": "warning",
                    "message": {"text": "Exception is caught but not handled."},
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {
                                    "uri": "src/main/java/com/acme/payments/ChargeService.java"
                                },
                                "region": {"startLine": 88, "endLine": 90},
                            }
                        }
                    ],
                },
            ],
        }
    ]
}


DEMO_BUNDLES: dict[str, tuple[DemoScanBundle, ...]] = {
    "python": (
        DemoScanBundle(scanner="ruff", normalizer="ruff", payload=_DEMO_RUFF),
        DemoScanBundle(scanner="bandit", normalizer="bandit", payload=_DEMO_BANDIT),
    ),
    "javascript": (
        DemoScanBundle(scanner="eslint", normalizer="eslint", payload=_DEMO_ESLINT),
        DemoScanBundle(scanner="npm-audit", normalizer="npm-audit", payload=_DEMO_NPM_AUDIT),
    ),
    "typescript": (
        DemoScanBundle(scanner="eslint", normalizer="eslint", payload=_DEMO_ESLINT),
        DemoScanBundle(scanner="npm-audit", normalizer="npm-audit", payload=_DEMO_NPM_AUDIT),
    ),
    "java": (DemoScanBundle(scanner="spotbugs", normalizer="sarif", payload=_DEMO_SARIF),),
    "unknown": (DemoScanBundle(scanner="ruff", normalizer="ruff", payload=_DEMO_RUFF),),
}


def bundles_for(language: str) -> tuple[DemoScanBundle, ...]:
    return DEMO_BUNDLES.get(language, DEMO_BUNDLES["unknown"])
