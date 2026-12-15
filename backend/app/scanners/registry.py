"""Scanner registry.

A scanner is described declaratively so the worker, the API and the docs all
agree on what a ``scanner`` key means. Adding a language means adding specs and
a normalizer; nothing else in the codebase hardcodes tool names.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ScannerSpec:
    key: str
    name: str
    languages: tuple[str, ...]
    category: str
    command: tuple[str, ...]
    config_files: tuple[str, ...] = ()
    produces: str = "json"
    # Command whose first output line reports the tool version. Real runs
    # record the version the runner observed; demo fixtures leave it NULL.
    version_command: tuple[str, ...] = ()
    requires_network: bool = False
    notes: str = ""


DEFAULT_SCANNERS: tuple[ScannerSpec, ...] = (
    ScannerSpec(
        key="ruff",
        name="Ruff",
        languages=("python",),
        category="lint",
        command=("ruff", "check", "--output-format=json", "."),
        config_files=("pyproject.toml", "ruff.toml", ".ruff.toml"),
        version_command=("ruff", "--version"),
    ),
    ScannerSpec(
        key="pyright",
        name="Pyright",
        languages=("python",),
        category="types",
        command=("pyright", "--outputjson"),
        config_files=("pyrightconfig.json", "pyproject.toml"),
        version_command=("pyright", "--version"),
    ),
    ScannerSpec(
        key="bandit",
        name="Bandit",
        languages=("python",),
        category="security",
        command=("bandit", "-r", ".", "-f", "json", "-q"),
        config_files=("pyproject.toml", ".bandit"),
        version_command=("bandit", "--version"),
    ),
    ScannerSpec(
        key="pytest",
        name="pytest",
        languages=("python",),
        category="tests",
        command=("pytest", "-q", "--junitxml=report.xml"),
        config_files=("pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini"),
        version_command=("pytest", "--version"),
        produces="junit",
    ),
    ScannerSpec(
        key="pip-audit",
        name="pip-audit",
        languages=("python",),
        category="dependencies",
        command=("pip-audit", "-f", "json"),
        requires_network=True,
        version_command=("pip-audit", "--version"),
        notes="Needs an advisory database; sandbox network policy must allow it.",
    ),
    ScannerSpec(
        key="eslint",
        name="ESLint",
        languages=("javascript", "typescript"),
        category="lint",
        command=("npx", "--no-install", "eslint", ".", "-f", "json"),
        config_files=(".eslintrc", ".eslintrc.json", ".eslintrc.js", "eslint.config.js"),
        version_command=("npx", "--no-install", "eslint", "--version"),
    ),
    ScannerSpec(
        key="tsc",
        name="TypeScript compiler",
        languages=("typescript",),
        category="types",
        command=("npx", "--no-install", "tsc", "--noEmit", "--pretty", "false"),
        config_files=("tsconfig.json",),
        version_command=("npx", "--no-install", "tsc", "--version"),
        produces="text",
    ),
    ScannerSpec(
        key="vitest",
        name="Vitest",
        languages=("javascript", "typescript"),
        category="tests",
        command=("npx", "--no-install", "vitest", "run", "--reporter=json"),
        config_files=("vitest.config.ts", "vite.config.ts"),
        version_command=("npx", "--no-install", "vitest", "--version"),
    ),
    ScannerSpec(
        key="npm-audit",
        name="npm audit",
        languages=("javascript", "typescript"),
        category="dependencies",
        command=("npm", "audit", "--json", "--omit=dev"),
        config_files=("package-lock.json", "npm-shrinkwrap.json"),
        requires_network=True,
        version_command=("npm", "--version"),
        notes="npm audit has no own version flag; the npm runtime version is probed instead.",
    ),
    ScannerSpec(
        key="maven-test",
        name="Maven tests",
        languages=("java",),
        category="tests",
        command=("mvn", "-q", "-B", "test"),
        config_files=("pom.xml",),
        version_command=("mvn", "--version"),
        produces="junit",
    ),
    ScannerSpec(
        key="gradle-test",
        name="Gradle tests",
        languages=("java",),
        category="tests",
        command=("gradle", "test", "--console=plain"),
        config_files=("build.gradle", "build.gradle.kts"),
        version_command=("gradle", "--version"),
        produces="junit",
    ),
    ScannerSpec(
        key="checkstyle",
        name="Checkstyle",
        languages=("java",),
        category="lint",
        command=("checkstyle", "-c", "/opt/checkstyle.xml", "-f", "sarif", "."),
        config_files=("checkstyle.xml",),
        version_command=("checkstyle", "--version"),
        produces="sarif",
    ),
    ScannerSpec(
        key="spotbugs",
        name="SpotBugs",
        languages=("java",),
        category="security",
        command=("spotbugs", "-sarif", "-output", "spotbugs.sarif", "."),
        config_files=("spotbugs-exclude.xml",),
        version_command=("spotbugs", "--version"),
        produces="sarif",
    ),
    ScannerSpec(
        key="pmd",
        name="PMD",
        languages=("java",),
        category="quality",
        command=("pmd", "check", "-f", "sarif", "-R", "category/java/bestpractices.xml", "."),
        config_files=("pmd.xml",),
        version_command=("pmd", "--version"),
        produces="sarif",
    ),
)


@dataclass(slots=True)
class ScannerRegistry:
    _specs: dict[str, ScannerSpec] = field(default_factory=dict)

    def register(self, spec: ScannerSpec) -> None:
        if spec.key in self._specs:
            raise ValueError(f"Scanner '{spec.key}' is already registered.")
        self._specs[spec.key] = spec

    def register_many(self, specs: tuple[ScannerSpec, ...]) -> None:
        for spec in specs:
            self.register(spec)

    def get(self, key: str) -> ScannerSpec | None:
        return self._specs.get(key)

    def require(self, key: str) -> ScannerSpec:
        spec = self.get(key)
        if spec is None:
            raise KeyError(f"Unknown scanner '{key}'.")
        return spec

    def for_language(self, language: str) -> list[ScannerSpec]:
        return [spec for spec in self._specs.values() if language in spec.languages]

    def all(self) -> list[ScannerSpec]:
        return sorted(self._specs.values(), key=lambda spec: (spec.languages, spec.key))

    def keys(self) -> set[str]:
        return set(self._specs)


registry = ScannerRegistry()
registry.register_many(DEFAULT_SCANNERS)
