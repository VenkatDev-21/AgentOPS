"""Phase 2 regression tests for GitHub installation/repository synchronization.

All GitHub calls are served by ``FakeGithubClient``; no network request is made.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.core.errors import ConflictError, NotFoundError, ServiceUnavailableError
from app.db.models.code import (
    Repository,
    RepositoryAuditEvent,
    ScanJob,
    WebhookEvent,
)
from app.db.models.enums import RepositoryStatus, ScanJobStatus
from app.services import github_service as github_service_module
from app.services.github_service import GithubApiError, GithubService
from tests.conftest import auth_header, login
from tests.github_test_utils import (
    FakeGithubClient,
    admin_user,
    configure_github,
    create_other_org_user,
    remote_repo,
    seed_installation,
    seed_repository,
    signed_webhook,
)


# ------------------------------------------------------------------ discovery
def test_discover_returns_metadata_without_persisting(db, demo_accounts, monkeypatch):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(
        [
            remote_repo(1001, "Acme/Payments-API", default_branch=None, language=None),
            remote_repo(
                1002,
                "acme/legacy-web",
                default_branch="develop",
                language="TypeScript",
                archived=True,
            ),
            {"id": None, "full_name": "invalid/ignored"},
        ]
    )
    service = GithubService(db, client=fake)

    result = service.discover(admin, installation.installation_id)

    assert result["installation_id"] == installation.installation_id
    assert result["account_login"] == "acme"
    assert result["total"] == 2
    assert fake.list_calls == [installation.installation_id]
    by_id = {item["github_repo_id"]: item for item in result["repositories"]}
    assert set(by_id) == {1001, 1002}
    assert by_id[1001]["full_name"] == "Acme/Payments-API"
    assert by_id[1001]["default_branch"] == "main"
    assert by_id[1001]["language"] is None
    assert by_id[1002]["language"] == "typescript"
    assert by_id[1002]["archived"] is True
    assert by_id[1002]["default_branch"] == "develop"

    # Discovery must never create repository rows or mark a sync.
    assert db.query(Repository).count() == 0
    db.refresh(installation)
    assert installation.last_synced_at is None


def test_discover_wraps_github_api_errors(db, demo_accounts, monkeypatch):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(list_error=GithubApiError(502, "bad gateway"))
    service = GithubService(db, client=fake)

    with pytest.raises(ServiceUnavailableError) as exc:
        service.discover(admin, installation.installation_id)
    assert exc.value.details["status"] == 502


# ----------------------------------------------------------------------- sync
def test_sync_maps_installation_metadata_and_upserts_idempotently(
    db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(
        [
            remote_repo(
                1001,
                "Acme/Payments-API",
                default_branch="develop",
                language="Python",
                description="Payments service",
            ),
            remote_repo(
                1002,
                "acme/legacy-web",
                default_branch=None,
                language="TypeScript",
                archived=True,
            ),
            {"id": None, "full_name": "invalid/ignored"},
        ]
    )
    service = GithubService(db, client=fake)

    first = service.sync_repositories(admin, installation.installation_id)

    assert first == {"added": 2, "updated": 0, "total": 2}
    assert fake.list_calls == [installation.installation_id]
    repo1 = db.execute(
        select(Repository).where(
            Repository.organization_id == admin.organization_id,
            Repository.github_repo_id == 1001,
        )
    ).scalars().one()
    assert repo1.full_name == "acme/payments-api"
    assert repo1.owner == "acme"
    assert repo1.name == "payments-api"
    assert repo1.installation_id == installation.id  # internal UUID FK
    assert repo1.installation_id != installation.installation_id
    assert repo1.default_branch == "develop"
    assert repo1.language == "python"
    assert repo1.description == "Payments service"
    assert repo1.html_url == "https://github.com/Acme/Payments-API"
    assert repo1.clone_url == "https://github.com/Acme/Payments-API.git"
    assert repo1.is_private is True
    assert repo1.is_archived is False
    assert repo1.status == RepositoryStatus.ACTIVE
    assert repo1.scan_enabled is True

    repo2 = db.execute(
        select(Repository).where(
            Repository.organization_id == admin.organization_id,
            Repository.github_repo_id == 1002,
        )
    ).scalars().one()
    assert repo2.default_branch == "main"
    assert repo2.language == "typescript"
    assert repo2.is_archived is True
    assert repo2.scan_enabled is False

    db.refresh(installation)
    first_synced = installation.last_synced_at
    assert first_synced is not None
    audits = db.execute(
        select(RepositoryAuditEvent).where(
            RepositoryAuditEvent.organization_id == admin.organization_id,
            RepositoryAuditEvent.action == "github.repositories_synced",
        )
    ).scalars().all()
    assert len(audits) == 1
    assert audits[0].data == {"added": 2, "updated": 0}

    fake.repositories[0]["description"] = "Payments service v2"
    second = service.sync_repositories(admin, installation.installation_id)

    assert second == {"added": 0, "updated": 2, "total": 2}
    db.refresh(repo1)
    assert repo1.description == "Payments service v2"
    assert db.query(Repository).count() == 2
    db.refresh(installation)
    assert installation.last_synced_at >= first_synced


def test_sync_selection_preserves_manual_scan_enabled_and_links_manual_repo(
    db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(
        [
            remote_repo(1001, "acme/payments-api"),
            remote_repo(1002, "acme/reports"),
        ]
    )
    service = GithubService(db, client=fake)
    service.sync_repositories(admin, installation.installation_id)

    repo1 = db.execute(
        select(Repository).where(Repository.github_repo_id == 1001)
    ).scalars().one()
    repo2 = db.execute(
        select(Repository).where(Repository.github_repo_id == 1002)
    ).scalars().one()
    repo1.scan_enabled = False
    db.commit()
    db.refresh(installation)
    first_synced = installation.last_synced_at

    # Update only repo 1001; touch nothing else.
    fake.repositories = [
        remote_repo(
            1001,
            "acme/payments-api",
            description="metadata refreshed",
            default_branch="release",
        )
    ]
    result = service.sync_repositories(
        admin, installation.installation_id, repo_ids=[1001]
    )

    assert result == {"added": 0, "updated": 1, "total": 1}
    db.refresh(repo1)
    db.refresh(repo2)
    assert repo1.scan_enabled is False, "sync must not re-enable a manually disabled repo"
    assert repo1.description == "metadata refreshed"
    assert repo1.default_branch == "release"
    assert repo2.description == "acme/reports repository"
    db.refresh(installation)
    assert installation.last_synced_at >= first_synced

    # A repository registered manually by full name is linked, not duplicated.
    manual = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/manual-repo",
        installation_uuid=None,
        github_repo_id=None,
        default_branch="main",
    )
    fake.repositories = [
        remote_repo(5555, "Acme/Manual-Repo", default_branch="trunk", language="Python")
    ]
    linked = service.sync_repositories(admin, installation.installation_id)
    assert linked == {"added": 0, "updated": 1, "total": 1}
    db.refresh(manual)
    assert manual.github_repo_id == 5555
    assert manual.installation_id == installation.id
    assert manual.full_name == "acme/manual-repo"
    assert manual.default_branch == "trunk"
    assert db.query(Repository).count() == 3


def test_sync_reactivates_disconnected_and_respects_archived_state(
    db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(
        [
            remote_repo(1001, "acme/payments-api"),
            remote_repo(1002, "acme/legacy", archived=True),
        ]
    )
    service = GithubService(db, client=fake)
    service.sync_repositories(admin, installation.installation_id)

    repo1 = db.execute(
        select(Repository).where(Repository.github_repo_id == 1001)
    ).scalars().one()
    repo2 = db.execute(
        select(Repository).where(Repository.github_repo_id == 1002)
    ).scalars().one()
    repo1.status = RepositoryStatus.DISCONNECTED
    repo1.scan_enabled = False
    db.commit()

    fake.repositories = [
        remote_repo(1001, "acme/payments-api"),
        remote_repo(1002, "acme/legacy", archived=False),
    ]
    service.sync_repositories(admin, installation.installation_id)

    db.refresh(repo1)
    db.refresh(repo2)
    assert repo1.status == RepositoryStatus.ACTIVE
    assert repo1.scan_enabled is True
    assert repo2.is_archived is False
    assert repo2.scan_enabled is True


# ------------------------------------------------------------- org isolation
def test_discover_and_sync_are_org_scoped_and_reject_inactive_installations(
    db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    stranger = create_other_org_user(db)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient([remote_repo(1001, "acme/payments-api")])
    service = GithubService(db, client=fake)

    with pytest.raises(NotFoundError):
        service.discover(stranger, installation.installation_id)
    with pytest.raises(NotFoundError):
        service.sync_repositories(stranger, installation.installation_id)
    assert fake.list_calls == []

    installation.status = "revoked"
    db.commit()
    with pytest.raises(ConflictError):
        service.discover(admin, installation.installation_id)
    with pytest.raises(ConflictError):
        service.sync_repositories(admin, installation.installation_id)
    assert fake.list_calls == []


def test_installation_org_mapping_prefers_active_over_newer_revoked_row(
    db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    stranger = create_other_org_user(db)
    active = seed_installation(
        db, organization_id=admin.organization_id, number=777, status="active"
    )
    revoked_other = seed_installation(
        db, organization_id=stranger.organization_id, number=777, status="revoked"
    )
    # Ensure the revoked row is newer; active ownership must still win.
    revoked_other.created_at = datetime(2030, 1, 1, tzinfo=UTC)
    active.created_at = datetime(2026, 1, 1, tzinfo=UTC)
    db.commit()
    service = GithubService(db, client=FakeGithubClient())

    assert service._org_for_installation(777) == admin.organization_id
    assert service._org_for_installation(999999) is None


# ---------------------------------------------------------- webhook branches
def test_install_repositories_webhook_adds_removes_and_retains_history(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    historical_audit = RepositoryAuditEvent(
        organization_id=admin.organization_id,
        repository_id=repo.id,
        action="scan.queued",
        entity_type="scan_job",
        entity_id=str(uuid.uuid4()),
        description="Historical scan audit",
        data={},
    )
    historical_job = ScanJob(
        organization_id=admin.organization_id,
        repository_id=repo.id,
        status=ScanJobStatus.SUCCEEDED,
        trigger="manual",
        execution_mode="demo_fixture",
        branch="main",
    )
    db.add_all([historical_audit, historical_job])
    db.commit()
    historical_job_id = historical_job.id
    historical_audit_id = historical_audit.id

    removed_payload = {
        "action": "removed",
        "installation": {"id": installation.installation_id},
        "repositories_removed": [
            {"id": 1001, "full_name": "acme/payments-api"},
            {"id": 9999, "full_name": "acme/never-registered"},
        ],
        "repositories_added": [],
    }
    body, signature = signed_webhook(removed_payload, secret)
    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-remove-1",
        payload=removed_payload,
    )

    assert str(record.status) == "processed"
    db.refresh(installation)
    assert installation.last_synced_at is not None
    db.refresh(repo)
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert repo.scan_enabled is False
    # Nothing historical is deleted.
    assert db.get(ScanJob, historical_job_id) is not None
    assert db.get(RepositoryAuditEvent, historical_audit_id) is not None
    removed_events = db.execute(
        select(RepositoryAuditEvent).where(
            RepositoryAuditEvent.action == "github.repository_removed"
        )
    ).scalars().all()
    assert len(removed_events) == 1
    assert removed_events[0].repository_id == repo.id
    assert removed_events[0].data["github_repo_id"] == 1001

    added_payload = {
        "action": "added",
        "installation": {"id": installation.installation_id},
        "repositories_added": [
            remote_repo(2002, "Acme/New-Service", default_branch="trunk")
        ],
        "repositories_removed": [],
    }
    body, signature = signed_webhook(added_payload, secret)
    added_record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-add-1",
        payload=added_payload,
    )
    assert str(added_record.status) == "processed"
    added_repo = db.execute(
        select(Repository).where(Repository.github_repo_id == 2002)
    ).scalars().one()
    assert added_repo.full_name == "acme/new-service"
    assert added_repo.installation_id == installation.id
    assert added_repo.status == RepositoryStatus.ACTIVE
    assert added_repo.scan_enabled is True
    assert added_repo.default_branch == "trunk"
    added_events = db.execute(
        select(RepositoryAuditEvent).where(
            RepositoryAuditEvent.action == "github.repository_added"
        )
    ).scalars().all()
    assert len(added_events) == 1
    assert added_events[0].repository_id == added_repo.id
    assert added_events[0].data["created"] is True


def test_install_repositories_webhook_without_credentials_notes_additions(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=False, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    payload = {
        "action": "removed",
        "installation": {"id": installation.installation_id},
        "repositories_removed": [{"id": 1001, "full_name": "acme/payments-api"}],
        "repositories_added": [remote_repo(2002, "acme/new-service")],
    }
    body, signature = signed_webhook(payload, secret)
    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-no-creds",
        payload=payload,
    )

    assert str(record.status) == "processed"
    assert record.error is not None
    assert "credential missing" in record.error
    db.refresh(repo)
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert db.execute(
        select(Repository).where(Repository.github_repo_id == 2002)
    ).scalars().first() is None


def test_install_repositories_webhook_without_credentials_removal_stamps_sync(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=False, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    assert installation.last_synced_at is None

    payload = {
        "action": "removed",
        "installation": {"id": installation.installation_id},
        "repositories_removed": [{"id": 1001, "full_name": "acme/payments-api"}],
        "repositories_added": [],
    }
    body, signature = signed_webhook(payload, secret)
    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-no-creds-removal",
        payload=payload,
    )

    assert str(record.status) == "processed"
    assert record.error is not None and "credential missing" in record.error
    db.refresh(installation)
    assert installation.last_synced_at is not None
    db.refresh(repo)
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert repo.scan_enabled is False
    # History is retained and the removal is audited exactly once.
    assert db.get(Repository, repo.id) is not None
    removed_events = db.execute(
        select(RepositoryAuditEvent).where(
            RepositoryAuditEvent.action == "github.repository_removed"
        )
    ).scalars().all()
    assert len(removed_events) == 1
    assert removed_events[0].repository_id == repo.id


def test_install_repositories_webhook_without_credentials_additions_do_not_stamp_sync(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=False, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)

    payload = {
        "action": "added",
        "installation": {"id": installation.installation_id},
        "repositories_added": [remote_repo(2002, "acme/new-service")],
        "repositories_removed": [],
    }
    body, signature = signed_webhook(payload, secret)
    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-no-creds-add-only",
        payload=payload,
    )

    assert str(record.status) == "processed"
    assert record.error is not None and "credential missing" in record.error
    db.refresh(installation)
    # Skipped additions are not a completed sync; no local state changed.
    assert installation.last_synced_at is None
    assert db.query(Repository).count() == 0
    assert db.query(RepositoryAuditEvent).count() == 0


def test_install_repositories_webhook_configured_removal_stamps_sync(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=True, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    assert installation.last_synced_at is None

    payload = {
        "action": "removed",
        "installation": {"id": installation.installation_id},
        "repositories_removed": [{"id": 1001, "full_name": "acme/payments-api"}],
        "repositories_added": [],
    }
    body, signature = signed_webhook(payload, secret)
    record = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-creds-removal",
        payload=payload,
    )

    assert str(record.status) == "processed"
    assert record.error is None
    db.refresh(installation)
    assert installation.last_synced_at is not None
    db.refresh(repo)
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert repo.scan_enabled is False
    removed_events = db.execute(
        select(RepositoryAuditEvent).where(
            RepositoryAuditEvent.action == "github.repository_removed"
        )
    ).scalars().all()
    assert len(removed_events) == 1


def test_install_repositories_webhook_duplicate_delivery_changes_nothing(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=True, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    removal_payload = {
        "action": "removed",
        "installation": {"id": installation.installation_id},
        "repositories_removed": [{"id": 1001, "full_name": "acme/payments-api"}],
        "repositories_added": [],
    }
    body, signature = signed_webhook(removal_payload, secret)
    first = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-duplicate-1",
        payload=removal_payload,
    )
    assert str(first.status) == "processed"
    db.refresh(installation)
    synced_at = installation.last_synced_at
    assert synced_at is not None

    # Redelivery with the same delivery id must be ignored even if the payload
    # differs and would otherwise add a repository or touch state.
    redelivery_payload = {
        "action": "added",
        "installation": {"id": installation.installation_id},
        "repositories_added": [remote_repo(2002, "acme/new-service")],
        "repositories_removed": [],
    }
    body, signature = signed_webhook(redelivery_payload, secret)
    duplicate = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation_repositories",
        delivery_id="delivery-duplicate-1",
        payload=redelivery_payload,
    )
    assert str(duplicate.status) == "duplicate"
    db.refresh(installation)
    assert installation.last_synced_at == synced_at
    db.refresh(repo)
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert repo.scan_enabled is False
    assert db.execute(
        select(Repository).where(Repository.github_repo_id == 2002)
    ).scalars().first() is None
    assert db.query(WebhookEvent).count() == 1
    assert db.query(RepositoryAuditEvent).filter_by(
        action="github.repository_removed"
    ).count() == 1
    assert db.query(RepositoryAuditEvent).filter_by(
        action="github.repository_added"
    ).count() == 0


def test_installation_webhook_created_missing_deleted_is_safe_and_audited(
    db, demo_accounts, monkeypatch
):
    secret = "whsec_test_only"
    configure_github(monkeypatch, configured=False, webhook_secret=secret)
    admin = admin_user(db, demo_accounts)

    missing_payload = {
        "action": "created",
        "installation": {"id": 99999},
    }
    body, signature = signed_webhook(missing_payload, secret)
    missing = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation",
        delivery_id="delivery-install-missing",
        payload=missing_payload,
    )
    assert str(missing.status) == "ignored"

    installation = seed_installation(
        db,
        organization_id=admin.organization_id,
        number=193141957,
        status="suspended",
    )
    repo = seed_repository(
        db,
        organization_id=admin.organization_id,
        full_name="acme/payments-api",
        installation_uuid=installation.id,
        github_repo_id=1001,
    )
    created_payload = {"action": "created", "installation": {"id": 193141957}}
    body, signature = signed_webhook(created_payload, secret)
    processed = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation",
        delivery_id="delivery-install-created",
        payload=created_payload,
    )
    assert str(processed.status) == "processed"
    assert processed.error is None

    deleted_payload = {"action": "deleted", "installation": {"id": 193141957}}
    body, signature = signed_webhook(deleted_payload, secret)
    deleted = GithubService(db).handle_webhook(
        body=body,
        signature=signature,
        event="installation",
        delivery_id="delivery-install-deleted",
        payload=deleted_payload,
    )
    assert str(deleted.status) == "processed"
    db.refresh(installation)
    db.refresh(repo)
    assert installation.status == "revoked"
    assert repo.status == RepositoryStatus.DISCONNECTED
    assert repo.scan_enabled is False
    assert db.get(Repository, repo.id) is not None


# ---------------------------------------------------------------- API wiring
def test_discover_and_sync_routes_use_service_mapping(
    client, db, demo_accounts, monkeypatch
):
    configure_github(monkeypatch)
    admin = admin_user(db, demo_accounts)
    installation = seed_installation(db, organization_id=admin.organization_id)
    fake = FakeGithubClient(
        [remote_repo(1001, "acme/payments-api", default_branch="develop")]
    )
    monkeypatch.setattr(
        github_service_module, "GithubAppClient", lambda: fake, raising=True
    )
    tokens = login(client, **demo_accounts["admin"])
    headers = auth_header(tokens["access_token"])

    discovered = client.get(
        f"/api/v1/code/github/installations/{installation.installation_id}/repositories",
        headers=headers,
    )
    assert discovered.status_code == 200, discovered.text
    payload = discovered.json()
    assert payload["installation_id"] == installation.installation_id
    assert payload["total"] == 1
    assert payload["repositories"][0]["default_branch"] == "develop"

    synced = client.post(
        f"/api/v1/code/github/installations/{installation.installation_id}/sync",
        json={"github_repo_ids": [1001]},
        headers=headers,
    )
    assert synced.status_code == 200, synced.text
    assert synced.json() == {"added": 1, "updated": 0, "total": 1}

    listed = client.get("/api/v1/code/repositories", headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["full_name"] == "acme/payments-api"

    detail = client.get(
        f"/api/v1/code/repositories/{items[0]['id']}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    detail_payload = detail.json()
    assert detail_payload["github_linked"] is True
    assert detail_payload["installation_id"] == str(installation.id)
    assert detail_payload["default_branch"] == "develop"
