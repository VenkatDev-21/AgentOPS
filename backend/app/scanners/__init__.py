"""Scanner registry, normalizers and synthetic fixtures."""

from app.scanners.demo_fixtures import DEMO_NOTICE, bundles_for
from app.scanners.detect import DetectionResult, detect_from_paths
from app.scanners.ingest import compute_fingerprint, ingest_findings
from app.scanners.normalizers import (
    NORMALIZERS,
    NormalizedFinding,
    normalize_bandit,
    normalize_eslint,
    normalize_npm_audit,
    normalize_pytest,
    normalize_ruff,
    normalize_sarif,
    normalizer_for,
)
from app.scanners.registry import DEFAULT_SCANNERS, ScannerRegistry, ScannerSpec, registry

__all__ = [
    "DEFAULT_SCANNERS",
    "DEMO_NOTICE",
    "DetectionResult",
    "NORMALIZERS",
    "NormalizedFinding",
    "ScannerRegistry",
    "ScannerSpec",
    "bundles_for",
    "compute_fingerprint",
    "detect_from_paths",
    "ingest_findings",
    "normalize_bandit",
    "normalize_eslint",
    "normalize_npm_audit",
    "normalize_pytest",
    "normalize_ruff",
    "normalize_sarif",
    "normalizer_for",
    "registry",
]
