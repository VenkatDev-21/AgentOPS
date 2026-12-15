"""Docker Compose health checks: the API is probed over HTTP, the worker by process.

``backend/Dockerfile`` ships exactly one ``HEALTHCHECK`` -- an HTTP probe against
``http://127.0.0.1:$PORT/health`` (8000 when ``PORT`` is unset, as in Compose).
The worker runs that same image but never serves HTTP, so inheriting the probe
marked a perfectly healthy worker ``unhealthy`` forever. ``docker-compose.yml``
must therefore override the worker's health check with a process check, while
leaving the backend on the image's HTTP probe.

These tests read the YAML as text so they need no extra dependency, and they
skip when the repository root is not available (the Docker build context only
contains ``backend/``).
"""

from __future__ import annotations

from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
COMPOSE_FILE = BACKEND_DIR.parent / "docker-compose.yml"
DOCKERFILE = BACKEND_DIR / "Dockerfile"

HTTP_PROBE_PATH = "127.0.0.1:'+p+'/health"
PORT_LOOKUP = "os.environ.get('PORT','8000')"
WORKER_MARKER = "app.worker.scan_worker"


def service_block(service: str) -> str:
    """Return one service's YAML with comment lines removed."""
    if not COMPOSE_FILE.is_file():
        pytest.skip(f"{COMPOSE_FILE} is not present")

    lines = COMPOSE_FILE.read_text(encoding="utf-8").splitlines()
    try:
        start = lines.index(f"  {service}:")
    except ValueError:  # pragma: no cover - guards an unexpected file shape
        pytest.skip(f"{COMPOSE_FILE} declares no {service} service")

    block: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith("    "):
            break
        block.append(line)
    return "\n".join(line for line in block if not line.lstrip().startswith("#"))


def test_backend_image_keeps_its_http_health_check() -> None:
    """The API is still probed over HTTP; that check is the one to preserve."""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")

    assert "HEALTHCHECK" in dockerfile
    # The probe must follow the port the server actually listens on. A hardcoded
    # 8000 marks the container unhealthy wherever the platform assigns another
    # port (Render's default is 10000).
    assert PORT_LOOKUP in dockerfile
    assert HTTP_PROBE_PATH in dockerfile


def test_backend_service_does_not_override_health_check() -> None:
    """The backend keeps inheriting the image probe rather than redefining it."""
    assert "healthcheck:" not in service_block("backend")


def test_worker_does_not_use_an_http_health_check() -> None:
    """The worker serves no HTTP, so any http probe here would be untestable."""
    assert "http" not in service_block("worker").lower()


def test_worker_health_check_is_a_process_check() -> None:
    """Overridden, not disabled: it must inspect the worker process itself."""
    block = service_block("worker")
    items = [line.strip() for line in block.splitlines()]

    assert "healthcheck:" in block
    assert not any(item.startswith("disable") for item in items)
    assert "- CMD" in items
    assert "- python" in items
    assert "- -c" in items
    assert any("/proc/1/cmdline" in item for item in items)
    assert any(WORKER_MARKER in item for item in items)


def test_worker_entrypoint_keeps_the_worker_at_pid_1() -> None:
    """The /proc/1 check is only valid while PID 1 is the worker.

    Wrapping the entrypoint in a shell (``sh -c ...``) would make PID 1 the
    shell instead, so the health check would report unhealthy for a live worker.
    """
    block = service_block("worker")
    entrypoint = next(
        line.strip() for line in block.splitlines() if line.strip().startswith("entrypoint:")
    )

    assert entrypoint.startswith('entrypoint: ["python"'), entrypoint
    assert WORKER_MARKER in entrypoint, entrypoint
