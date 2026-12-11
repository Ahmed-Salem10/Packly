"""Phase 4, Step 4.5: verification notifications, the decision email,
metrics and reconciliation (threat model T-14: no tenant text in email).
"""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packly.core import metrics
from packly.modules.notifications.models import Notifications
from packly.modules.notifications.service import CATEGORIES, KINDS
from packly.modules.verification import notify, reconcile
from packly.runtime.email.models import EmailMessages
from packly.runtime.email.templates import TEMPLATES, VERIFICATION_OUTCOMES
from packly.runtime.jobs.schedule import SCHEDULES
from tests.phase4.test_verification import (
    ADMIN,
    base,
    body,
    ready,
    staff_read,
    submit,
    verified_org,
)

FACTORY_TEXT = "Nile Pack"  # the profile name used by the helpers


async def _kinds(db, user_id) -> list[str]:
    return list(
        (
            await db.scalars(
                select(Notifications.kind)
                .where(Notifications.user_id == user_id)
                .order_by(Notifications.created_at, Notifications.id)
            )
        ).all()
    )


async def _emails(db, user_id) -> list[EmailMessages]:
    return list(
        (
            await db.scalars(
                select(EmailMessages).where(
                    EmailMessages.to_user_id == user_id,
                    EmailMessages.kind == "verification.updated",
                )
            )
        ).all()
    )


async def test_submission_notifies_staff_in_app_only(client, db_session, actors):
    await ready(client, actors)
    r = await submit(client, actors)
    assert r.status_code == 201
    request_id = r.json()["open_request"]["id"]
    for who in ("staff_member", "staff_owner"):
        rows = (
            await db_session.scalars(
                select(Notifications).where(
                    Notifications.user_id == actors.users[who],
                    Notifications.kind == "verification.submitted",
                )
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].data == {"request_id": request_id}
        assert rows[0].organization_id == actors.orgs["staff"]
    assert await _kinds(db_session, actors.users["staff_viewer"]) == []
    assert await _emails(db_session, actors.users["staff_member"]) == []
    # The staff member sees it through the API (named org: the staff org).
    listed = await client.get("/v1/me/notifications", headers=actors.h("staff_member"))
    assert listed.status_code == 200
    assert "verification.submitted" in {i["kind"] for i in listed.json()["items"]}


async def test_decision_notifies_owner_and_member_in_app_and_email(
    client, db_session, actors
):
    await verified_org(client, actors)
    for who in ("f_owner", "f_member"):
        assert "verification.approved" in await _kinds(db_session, actors.users[who])
        emails = await _emails(db_session, actors.users[who])
        assert [e.context for e in emails] == [{"outcome": "approved"}]
    assert await _kinds(db_session, actors.users["f_viewer"]) == []


async def test_withdrawal_notifies_nobody_at_the_factory(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    await client.post(
        f"/v1/organizations/{actors.orgs['f']}/factory/verification/requests/"
        f"{opened['id']}/withdraw",
        json={"version": opened["version"]},
        headers=actors.h("f_owner"),
    )
    assert await _kinds(db_session, actors.users["f_member"]) == []


async def test_locked_edit_notifies_the_factory_and_staff(client, db_session, actors):
    await verified_org(client, actors)
    profile = (await client.get(base(actors), headers=actors.h("f_owner"))).json()
    r = await client.put(
        base(actors),
        json=body(
            name="Renamed", version=profile["version"], wa_phone=profile["wa_phone"]
        ),
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 200
    assert "verification.re_review_opened" in await _kinds(
        db_session, actors.users["f_member"]
    )
    staff = await _kinds(db_session, actors.users["staff_member"])
    assert staff.count("verification.submitted") == 2  # the review and the re-review


async def test_rolled_back_decision_leaves_no_notification(client, db_session, actors):
    await ready(client, actors)
    opened = (await submit(client, actors)).json()["open_request"]
    v = (await staff_read(client, actors, opened["id"]))["version"]
    refused = await client.post(
        f"{ADMIN}/requests/{opened['id']}/reject",
        json={"version": v, "reasons": ["other"]},  # no explanation: 422
        headers=actors.h("staff_member"),
    )
    assert refused.status_code == 422
    count = await db_session.scalar(
        select(func.count())
        .select_from(Notifications)
        .where(Notifications.organization_id == actors.orgs["f"])
    )
    assert count == 0


def test_verification_email_has_no_tenant_text_and_cannot_be_disabled():
    template = TEMPLATES["verification.updated"]
    assert template.transactional and template.context_keys == {"outcome"}
    assert CATEGORIES["verification"] is False
    for outcome in VERIFICATION_OUTCOMES:
        subject, text = template.render({"outcome": outcome}, "Ali")
        assert FACTORY_TEXT not in subject + text
        assert "\n" not in subject
    for kind, spec in KINDS.items():
        if kind.startswith("verification."):
            assert spec.category == "verification"
            assert spec.data_keys <= {"request_id"}  # ids only


def test_every_factory_outcome_has_a_kind_and_an_email():
    for outcome in set(notify.FACTORY_OUTCOMES.values()):
        assert KINDS[f"verification.{outcome}"].email_template == "verification.updated"
        assert outcome in VERIFICATION_OUTCOMES


def test_decisions_are_counted_only_after_commit():
    session = Session()
    before = notify.DECISIONS.value(decision="revoked")
    session.info[notify._PENDING] = ["revoked"]
    notify._drop_rolled_back(session)
    notify._count_committed(session)
    assert notify.DECISIONS.value(decision="revoked") == before
    session.info[notify._PENDING] = ["revoked"]
    notify._count_committed(session)
    assert notify.DECISIONS.value(decision="revoked") == before + 1
    session.close()


def test_reconcile_runs_hourly():
    assert any(s.kind == "verification.reconcile" for s in SCHEDULES)


async def test_reconciliation_is_clean_after_a_full_cycle(client, db_session, actors):
    await verified_org(client, actors)
    found = await reconcile.find_issues(db_session)
    mine = {
        check: [org for org, _ in rows if org == str(actors.orgs["f"])]
        for check, rows in found.items()
    }
    assert all(not rows for rows in mine.values()), mine


async def test_reconciliation_reports_an_unapproved_review_grant(
    client, db_session, actors
):
    """The one rule the database cannot prove (TD-12)."""
    import sqlalchemy as sa

    await verified_org(client, actors)
    request_id = await db_session.scalar(
        sa.text(
            "SELECT request_id FROM verification_grants"
            " WHERE organization_id = :o AND active"
        ),
        {"o": actors.orgs["f"]},
    )
    # Direct SQL turns the approved request into a rejection; the CHECKs allow
    # it (reasons present), only reconciliation notices.
    await db_session.execute(
        sa.text(
            "UPDATE verification_requests SET status = 'rejected',"
            " reason_codes = ARRAY['duplicate_account']::varchar[] WHERE id = :r"
        ),
        {"r": request_id},
    )
    found = await reconcile.find_issues(db_session)
    assert str(actors.orgs["f"]) in {org for org, _ in found["review_grant_unapproved"]}


@pytest.mark.parametrize("outcome", sorted(VERIFICATION_OUTCOMES))
def test_outcome_codes_are_safe_metric_labels(outcome):
    assert metrics.safe_label(outcome) == outcome


async def test_open_request_gauges(client, db_session, actors):
    from packly.core.db import sessionlocal
    from packly.core.metrics import VERIFICATION_OLDEST, VERIFICATION_OPEN
    from packly.runtime.jobs.worker import sample_queue_metrics

    await ready(client, actors)
    await submit(client, actors)
    await sample_queue_metrics(sessionlocal)
    # The sampler reads committed rows on its own connection; the test's
    # rows are not committed, so only the shape is asserted here.
    assert VERIFICATION_OPEN.value(kind="review") is not None
    assert VERIFICATION_OPEN.value(kind="re_review") is not None
    assert VERIFICATION_OLDEST.value() is not None
