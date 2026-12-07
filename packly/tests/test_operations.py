"""Phase 3, Step 3.7: /v1/operations (API rules, rolled-back transaction)."""

import uuid

import pytest
from sqlalchemy import delete, select, update

from packly.core.audit import AuditEvents
from packly.modules.identity.models import Memberships
from packly.runtime.jobs.enqueue import enqueue
from packly.runtime.jobs.models import Jobs
from packly.runtime.jobs.registry import REGISTRY, JobPayload, job_kind
from tests import test_organizations
from tests.test_organizations import _headers

world = test_organizations.world
URL = "/v1/operations/{id}"


class Work(JobPayload):
    secret_marker: str = "payload-must-not-leak"


async def _noop(ctx, payload):
    return {"rows": 3}


if "test.operation" not in REGISTRY:
    job_kind("test.operation", Work, operation=True, cancellable=True)(_noop)
    job_kind("test.report", Work, operation=True)(_noop)  # not cancellable
    job_kind("test.internal", Work)(_noop)  # not an operation


async def _job(db_session, org_id, kind="test.operation", **values) -> uuid.UUID:
    job_id = await enqueue(db_session, kind, {}, organization_id=org_id)
    if values:
        await db_session.execute(update(Jobs).where(Jobs.id == job_id).values(**values))
    await db_session.commit()
    return job_id


async def test_a_member_reads_the_operation_without_internals(
    client, db_session, world
):
    job_id = await _job(db_session, world.org_a)
    response = await client.get(
        URL.format(id=job_id), headers=_headers(world, "viewer")
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "queued" and body["kind"] == "test.operation"
    assert body["cancellable"] is False  # viewers cannot cancel
    assert (
        body["result"] is None
        and body["progress"] is None
        and body["error_code"] is None
    )
    text = response.text
    for leaked in (
        "payload-must-not-leak",
        "locked_by",
        "correlation",
        "payload",
        "lease",
    ):
        assert leaked not in text
    assert response.headers["Cache-Control"] == "no-store"
    owner = (
        await client.get(URL.format(id=job_id), headers=_headers(world, "owner"))
    ).json()
    assert owner["cancellable"] is True


@pytest.mark.parametrize("actor", ["outsider", "staff"])
async def test_other_tenants_get_the_same_404_as_an_unknown_id(
    client, db_session, world, actor
):
    job_id = await _job(db_session, world.org_a)
    foreign = await client.get(URL.format(id=job_id), headers=_headers(world, actor))
    unknown = await client.get(
        URL.format(id=uuid.uuid4()), headers=_headers(world, actor)
    )
    assert foreign.status_code == unknown.status_code == 404
    strip = lambda r: {k: v for k, v in r.json().items() if k != "request_id"}
    assert strip(foreign) == strip(unknown)
    assert strip(foreign)["code"] == "operation_not_found"


async def test_non_operation_and_system_jobs_are_never_visible(
    client, db_session, world
):
    internal = await _job(db_session, world.org_a, kind="test.internal")
    system = await _job(db_session, None)
    for job_id in (internal, system):
        response = await client.get(
            URL.format(id=job_id), headers=_headers(world, "owner")
        )
        assert response.status_code == 404


async def test_anonymous_is_refused(client, db_session, world):
    job_id = await _job(db_session, world.org_a)
    assert (await client.get(URL.format(id=job_id))).status_code == 401
    assert (await client.post(URL.format(id=job_id) + "/cancel")).status_code == 401


async def test_a_former_member_loses_access(client, db_session, world):
    job_id = await _job(db_session, world.org_a)
    await db_session.execute(
        delete(Memberships).where(
            Memberships.user_id == world.users["member"],
            Memberships.organization_id == world.org_a,
        )
    )
    await db_session.commit()
    response = await client.get(
        URL.format(id=job_id), headers=_headers(world, "member")
    )
    assert response.status_code == 404


async def test_results_and_classified_errors(client, db_session, world):
    done = await _job(
        db_session,
        world.org_a,
        status="succeeded",
        result={"rows": 3},
        finished_at=_now(),
        progress={"done": 3, "total": 3, "stage": "write"},
    )
    body = (
        await client.get(URL.format(id=done), headers=_headers(world, "member"))
    ).json()
    assert body["status"] == "succeeded" and body["result"] == {"rows": 3}
    assert body["progress"] == {"done": 3, "total": 3, "stage": "write"}

    for code, shown in (
        ("provider_503", "provider_503"),
        ("unhandled:KeyError", "internal_error"),
    ):
        dead = await _job(
            db_session,
            world.org_a,
            status="dead",
            last_error_code=code,
            finished_at=_now(),
        )
        body = (
            await client.get(URL.format(id=dead), headers=_headers(world, "member"))
        ).json()
        assert (body["status"], body["error_code"], body["result"]) == (
            "failed",
            shown,
            None,
        )


# ───────────────────────── cancel ─────────────────────────
async def test_only_owners_cancel(client, db_session, world):
    job_id = await _job(db_session, world.org_a)
    response = await client.post(
        URL.format(id=job_id) + "/cancel", headers=_headers(world, "member")
    )
    assert response.status_code == 403
    assert (
        await db_session.get(Jobs, job_id, populate_existing=True)
    ).status == "queued"  # type: ignore[union-attr]


async def test_owner_cancels_a_queued_operation_once_and_it_is_audited(
    client, db_session, world
):
    job_id = await _job(db_session, world.org_a)
    response = await client.post(
        URL.format(id=job_id) + "/cancel", headers=_headers(world, "owner")
    )
    assert response.status_code == 202
    assert (
        response.json()["status"] == "cancelled"
        and response.json()["cancellable"] is False
    )
    again = await client.post(
        URL.format(id=job_id) + "/cancel", headers=_headers(world, "owner")
    )
    assert (
        again.status_code == 409 and again.json()["code"] == "operation_not_cancellable"
    )
    event = await db_session.scalar(
        select(AuditEvents).where(AuditEvents.target_id == job_id)
    )
    assert event is not None and event.action == "job.cancelled"
    assert (
        event.actor_user_id == world.users["owner"]
        and event.organization_id == world.org_a
    )


async def test_a_running_operation_gets_a_cancel_request(client, db_session, world):
    job_id = await _job(
        db_session,
        world.org_a,
        status="running",
        attempts=1,
        locked_by="w",
        lease_until=_later(),
    )
    response = await client.post(
        URL.format(id=job_id) + "/cancel", headers=_headers(world, "owner")
    )
    assert response.status_code == 202
    body = response.json()
    assert (body["status"], body["cancel_requested"], body["cancellable"]) == (
        "running",
        True,
        False,
    )


async def test_non_cancellable_kinds_and_finished_operations_refuse(
    client, db_session, world
):
    report = await _job(db_session, world.org_a, kind="test.report")
    finished = await _job(
        db_session, world.org_a, status="succeeded", finished_at=_now()
    )
    for job_id in (report, finished):
        response = await client.post(
            URL.format(id=job_id) + "/cancel", headers=_headers(world, "owner")
        )
        assert response.status_code == 409


async def test_cancel_of_another_tenants_operation_is_a_404(client, db_session, world):
    job_id = await _job(db_session, world.org_a)
    response = await client.post(
        URL.format(id=job_id) + "/cancel", headers=_headers(world, "outsider")
    )
    assert response.status_code == 404
    assert (
        await db_session.get(Jobs, job_id, populate_existing=True)
    ).cancel_requested is False  # type: ignore[union-attr]


def _now():
    from sqlalchemy import func

    return func.now()


def _later():
    from sqlalchemy import text

    return text("now() + interval '1 minute'")
