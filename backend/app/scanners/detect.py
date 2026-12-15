"""Language and manifest detection from repository file listings.

Pure and side-effect free. Producers (the GitHub tree sync, a sandbox runner's
workspace report) hand in the paths they can actually see; this module maps
them onto languages, manifest files and registry scanner keys. A language with
no registered scanner is still reported — in ``uncovered_languages`` — instead
of being silently dropped or guessed (audit finding: honest scanner status).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.scanners.registry import registry

# (extension, language) — first match wins.
_SOURCE_EXTENSIONS: tuple[tuple[str, str], ...] = (
    (".py", "python"),
    (".ts", "typescript"),
    (".tsx", "typescript"),
    (".js", "javascript"),
    (".mjs", "javascript"),
    (".cjs", "javascript"),
    (".jsx", "javascript"),
    (".java", "java"),
    (".kt", "java"),
    (".go", "go"),
    (".rs", "rust"),
    (".rb", "ruby"),
    (".php", "php"),
)

# Manifest basenames -> (language, kind). Order matters: earlier rules win.
_MANIFESTS: tuple[tuple[str, str, str], ...] = (
    ("pyproject.toml", "python", "python-project"),
    ("requirements.txt", "python", "python-requirements"),
    ("Pipfile", "python", "python-pipenv"),
    ("poetry.lock", "python", "python-poetry"),
    ("setup.py", "python", "python-setuptools"),
    ("setup.cfg", "python", "python-setuptools"),
    ("tsconfig.json", "typescript", "typescript-config"),
    ("package.json", "javascript", "node-package"),
    ("package-lock.json", "javascript", "node-lock"),
    ("pnpm-lock.yaml", "javascript", "node-lock"),
    ("yarn.lock", "javascript", "node-lock"),
    ("pom.xml", "java", "maven"),
    ("build.gradle", "java", "gradle"),
    ("build.gradle.kts", "java", "gradle"),
    ("settings.gradle", "java", "gradle"),
    ("go.mod", "go", "go-modules"),
    ("Cargo.toml", "rust", "cargo"),
    ("Gemfile", "ruby", "bundler"),
    ("composer.json", "php", "composer"),
)

_REQUIREMENTS_PREFIX = "requirements-"


@dataclass(frozen=True, slots=True)
class DetectionResult:
    """What a file listing says about a repository.

    ``languages`` is ordered by first evidence. ``scanners`` are the registry
    keys that cover the detected languages; ``uncovered_languages`` are detected
    languages for which no scanner is registered.
    """

    languages: tuple[str, ...] = ()
    manifests: tuple[str, ...] = ()
    scanners: tuple[str, ...] = ()
    uncovered_languages: tuple[str, ...] = ()


def detect_from_paths(paths: Iterable[str]) -> DetectionResult:
    languages: list[str] = []
    manifests: list[str] = []

    def note_language(language: str) -> None:
        if language not in languages:
            languages.append(language)

    for raw in paths:
        path = str(raw).replace("\\", "/")
        if path.startswith("./"):
            path = path[2:]
        path = path.lstrip("/")
        if not path or path.endswith("/"):
            continue
        name = path.rsplit("/", 1)[-1].lower()
        for file_name, language, _kind in _MANIFESTS:
            if name == file_name.lower():
                if path not in manifests:
                    manifests.append(path)
                note_language(language)
                break
        else:
            if name.startswith(_REQUIREMENTS_PREFIX) and name.endswith(".txt"):
                if path not in manifests:
                    manifests.append(path)
                note_language("python")
        lower_path = path.lower()
        for extension, language in _SOURCE_EXTENSIONS:
            if lower_path.endswith(extension):
                note_language(language)
                break

    scanners: list[str] = []
    uncovered: list[str] = []
    for language in languages:
        matched = registry.for_language(language)
        if matched:
            for spec in matched:
                if spec.key not in scanners:
                    scanners.append(spec.key)
        else:
            uncovered.append(language)

    return DetectionResult(
        languages=tuple(languages),
        manifests=tuple(sorted(manifests)),
        scanners=tuple(scanners),
        uncovered_languages=tuple(uncovered),
    )
