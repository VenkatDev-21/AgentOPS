"""Regression tests for audit finding F8 (performance / pagination).

The repository-name lookup and the code summary used to load every repository
of the organization for a single page request. These tests pin the new
page-scoped lookup (``names_for``), the aggregate summary and pagination
consistency with more repositories than one page can hold.
"""

from __future__ import annotations

from sqlalchemy import select

from app.db.models.code import Repository
from app.db.session import SessionLocal
from app.repositories.code_intelligence import RepositoryRepository
from app.worker.scan_worker import run_once
from tests.conftest import auth_header, login


def _headers(client, demo_accounts, role: str = "admin") -> dict[str, str]:
    tokens = login(client, **demo_accounts[role])
    return auth_header(tokens["access_token"])


def _create_repositories(client, headers, count: int, prefix: str = "acme/repo") -> list[dict]:
    created = []
    for index in range(count):
        payload = {
            "full_name": f"{prefix}-{index:02d}",
            "description": "Synthetic repository used by the demo",
            "default_branch": "main",
            "language": "python",
            "is_demo": True,
        }
        response = client.post("/api/v1/code/repositories", json=payload, headers=headers)
        assert response.status_code == 201, response.text
        created.append(response.json())
    return created


def _queue_and_drain(client, headers, repositories) -> None:
    for repo in repositories:
        response = client.post(
            f"/api/v1/code/repositories/{repo['id']}/scans",
            json={"mode": "demo_fixture"},
            headers=headers,
        )
        assert response.status_code == 202, response.text
    with SessionLocal() as session:
        while run_once(session, "pytest-worker") is not None:
            pass


def test_names_for_returns_only_requested_repositories(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    created = _create_repositories(client, headers, 8)

    with SessionLocal() as session:
        repos = session.execute(select(Repository)).scalars().all()
        assert len(repos) == 8
        organization_id = repos[0].organization_id
        wanted = [repos[2].id, repos[5].id]
        names = RepositoryRepository(session).names_for(organization_id, wanted)

    by_id = {repo["id"]: repo["full_name"] for repo in created}
    assert set(names) == set(wanted)
    assert names[wanted[0]] == by_id[str(wanted[0])]
    assert names[wanted[1]] == by_id[str(wanted[1])]


def test_summary_built_from_aggregates_with_many_repositories(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    created = _create_repositories(client, headers, 6)
    _queue_and_drain(client, headers, created[:2])

    summary = client.get("/api/v1/code/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    payload = summary.json()
    assert payload["repositories"] == 6
    assert payload["repositories_active"] == 6
    assert payload["repositories_demo"] == 6
    assert payload["repositories_by_language"] == {"python": 6}
    assert payload["last_scan_at"] is not None
    assert payload["findings_open"] > 0


def test_findings_pages_carry_correct_repository_names(client, demo_accounts):
    headers = _headers(client, demo_accounts)
    created = _create_repositories(client, headers, 6, prefix="acme/paged")
    _queue_and_drain(client, headers, created)

    names_by_id = {repo["id"]: repo["full_name"] for repo in created}
    first = client.get("/api/v1/code/findings", params={"page": 1, "page_size": 4}, headers=headers)
    second = client.get(
        "/api/v1/code/findings", params={"page": 2, "page_size": 4}, headers=headers
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    page1, page2 = first.json(), second.json()

    # The demo fixture produces findings for every repository, so page two is
    # guaranteed to be non-empty with six repositories at page_size 4.
    assert page1["total"] >= 6
    assert page1["total"] == page2["total"]
    assert len(page1["items"]) == 4
    assert page2["items"], "second page unexpectedly empty"

    for item in page1["items"] + page2["items"]:
        assert item["repository_full_name"] == names_by_id[item["repository_id"]]
    ids_page1 = {item["id"] for item in page1["items"]}
    ids_page2 = {item["id"] for item in page2["items"]}
    assert not (ids_page1 & ids_page2)
