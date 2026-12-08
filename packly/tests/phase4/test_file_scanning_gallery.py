"""Phase 4, Step 4.3: upload purpose, the fail-closed scan pipeline (T-6,
T-7, T-16) and the factory gallery (R-GAL).

The scanner is replaced per test (``set_scanner``) by a stub that returns a
chosen result, so the pipeline is tested without ClamAV; the clamd client
itself is tested in ``tests/test_scanner.py``. With a real scanner (a stub
whose ``marks_scanned`` is True) every stored file carries ``scanned_at``;
nothing that is infected or unscanned is ever stored under a final key.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import quote

import pytest
from sqlalchemy import func, select

from packly.core import user_limits as ul
from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.redis import redis_client
from packly.core.storage import LocalFileStorage, set_storage
from packly.modules.catalog.models import FactoryGallery
from packly.modules.files.models import Files
from packly.modules.files.router import FILE_UPLOAD
from packly.modules.files.scanning import (
    Clean,
    Infected,
    ScanResult,
    Unavailable,
    set_scanner,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


class StubScanner:
    def __init__(self, result: ScanResult, marks_scanned: bool = True) -> None:
        self.result = result
        self.marks_scanned = marks_scanned
        self.seen = b""

    async def scan(self, chunks: AsyncIterator[bytes]) -> ScanResult:
        async for chunk in chunks:
            self.seen += chunk
        return self.result


@pytest.fixture
def storage(tmp_path):
    backend = LocalFileStorage(tmp_path / "files")
    set_storage(backend)
    yield backend
    set_storage(None)


@pytest.fixture
def scanner():
    stub = StubScanner(Clean(engine="ClamAV 1.4.1/27500"))
    set_scanner(stub)
    yield stub
    set_scanner(None)


@pytest.fixture(autouse=True)
async def _clean_quota(actors):
    yield
    keys = [
        k
        for org in (actors.orgs["f"], actors.orgs["g"])
        for k in ul.keys_for("file_upload", org, FILE_UPLOAD)
    ]
    await redis_client.delete(*keys)


def _stored(storage: LocalFileStorage) -> list[Path]:
    root = storage.root
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


async def upload(
    client, actors, *, who="f_member", org="f", name="a.png", body=PNG, purpose=None
):
    headers = actors.h(who) | {
        "Content-Type": "application/octet-stream",
        "X-File-Name": quote(name, safe=""),
    }
    if purpose:
        headers["X-File-Purpose"] = purpose
    return await client.post(
        f"/v1/organizations/{actors.orgs[org]}/files", content=body, headers=headers
    )


async def profile(client, actors, org="f", who="f_owner") -> dict:
    r = await client.put(
        f"/v1/organizations/{actors.orgs[org]}/factory",
        json={
            "name": f"Nile {uuid.uuid4().hex[:6]}",
            "governorate": "cairo",
            "wa_phone": f"010{uuid.uuid4().int % 10**8:08d}",
            "kind": "factory",
        },
        headers=actors.h(who),
    )
    assert r.status_code == 200, r.text
    return r.json()


# ───────────────────────── the pipeline ─────────────────────────


async def test_clean_upload_is_stored_scanned_with_its_purpose(
    client, db_session, actors, storage, scanner
):
    r = await upload(client, actors, purpose="verification", name="cr.pdf", body=PDF)
    assert r.status_code == 201, r.text
    assert r.json()["purpose"] == "verification" and r.json()["scanned"] is True
    row = await db_session.get(Files, uuid.UUID(r.json()["id"]))
    assert row.scan_engine == "ClamAV 1.4.1/27500" and row.scanned_at is not None
    assert scanner.seen == PDF  # the scanner saw every byte
    assert len(_stored(storage)) == 1  # the quarantine copy was moved, not kept


async def test_infected_upload_is_refused_audited_and_nothing_kept(
    client, db_session, actors, storage, scanner
):
    scanner.result = Infected("Eicar-Test-Signature")
    before = await db_session.scalar(select(func.count()).select_from(Files))
    r = await upload(client, actors)
    assert r.status_code == 422 and r.json()["code"] == "file_rejected_malware"
    assert "Eicar" not in r.text  # no engine detail to the client
    assert await db_session.scalar(select(func.count()).select_from(Files)) == before
    assert _stored(storage) == []
    event = await db_session.scalar(
        select(AuditEvents).where(
            AuditEvents.action == "file.scan_rejected",
            AuditEvents.organization_id == actors.orgs["f"],
        )
    )
    assert event is not None and event.event_metadata == {"type": "png"}


@pytest.mark.parametrize("reason", ["timeout", "unreachable", "error"])
async def test_scanner_unavailable_is_503_and_nothing_kept(
    client, db_session, actors, storage, scanner, reason
):
    scanner.result = Unavailable(reason)
    before = await db_session.scalar(select(func.count()).select_from(Files))
    r = await upload(client, actors)
    assert r.status_code == 503 and r.json()["code"] == "scanner_unavailable"
    assert await db_session.scalar(select(func.count()).select_from(Files)) == before
    assert _stored(storage) == []


async def test_refused_type_is_never_scanned(client, actors, storage, scanner):
    r = await upload(client, actors, name="a.png", body=PDF)
    assert r.status_code == 422
    assert scanner.seen == b"" and _stored(storage) == []


async def test_null_scanner_stores_unscanned(client, actors, storage):
    set_scanner(StubScanner(Clean("none"), marks_scanned=False))
    try:
        r = await upload(client, actors)
    finally:
        set_scanner(None)
    assert r.status_code == 201 and r.json()["scanned"] is False


async def test_unscanned_file_cannot_be_downloaded_when_a_scanner_is_required(
    client, db_session, actors, storage
):
    set_scanner(StubScanner(Clean("none"), marks_scanned=False))
    try:
        created = (await upload(client, actors)).json()
    finally:
        set_scanner(None)
    url = f"/v1/organizations/{actors.orgs['f']}/files/{created['id']}/content"
    assert (await client.get(url, headers=actors.h("f_viewer"))).status_code == 200
    set_scanner(StubScanner(Clean("ClamAV")))
    try:
        refused = await client.get(url, headers=actors.h("f_viewer"))
    finally:
        set_scanner(None)
    assert refused.status_code == 409 and refused.json()["code"] == "file_not_scanned"


async def test_gallery_purpose_requires_an_image(client, actors, storage, scanner):
    r = await upload(client, actors, purpose="gallery", name="a.pdf", body=PDF)
    assert r.status_code == 422 and r.json()["code"] == "file_purpose_mismatch"
    assert scanner.seen == b""  # refused before scanning
    bad = await upload(client, actors, purpose="poster")
    assert bad.status_code == 422


# ───────────────────────── the gallery ─────────────────────────


async def test_gallery_round_trip_order_version_and_audit(
    client, db_session, actors, storage, scanner
):
    created = await profile(client, actors)
    ids = [
        (await upload(client, actors, purpose="gallery", name=f"{n}.png")).json()["id"]
        for n in range(3)
    ]
    url = f"/v1/organizations/{actors.orgs['f']}/factory/gallery"
    put = await client.put(
        url,
        json={"version": created["version"], "file_ids": [ids[2], ids[0], ids[1]]},
        headers=actors.h("f_member"),
    )
    assert put.status_code == 200, put.text
    assert [i["file_id"] for i in put.json()["items"]] == [ids[2], ids[0], ids[1]]
    assert put.json()["version"] == created["version"] + 1
    stale = await client.put(
        url,
        json={"version": created["version"], "file_ids": []},
        headers=actors.h("f_member"),
    )
    assert stale.status_code == 409 and stale.json()["code"] == "version_mismatch"
    read = await client.get(url, headers=actors.h("f_viewer"))
    assert [i["position"] for i in read.json()["items"]] == [0, 1, 2]
    events = await db_session.scalar(
        select(func.count())
        .select_from(AuditEvents)
        .where(
            AuditEvents.action == "factory.profile_updated",
            AuditEvents.target_id == uuid.UUID(created["id"]),
        )
    )
    assert events == 1
    overview = await client.get(
        f"/v1/organizations/{actors.orgs['f']}/factory/overview",
        headers=actors.h("f_viewer"),
    )
    items = {i["item"]: i["done"] for i in overview.json()["completeness"]}
    assert items["gallery"] is True


async def test_gallery_refuses_other_orgs_wrong_purpose_and_unscanned(
    client, actors, storage, scanner
):
    created = await profile(client, actors)
    await profile(client, actors, org="g", who="g_owner")
    theirs = (
        await upload(client, actors, who="g_owner", org="g", purpose="gallery")
    ).json()["id"]
    general = (await upload(client, actors)).json()["id"]
    set_scanner(StubScanner(Clean("none"), marks_scanned=False))
    try:
        unscanned = (await upload(client, actors, purpose="gallery")).json()["id"]
    finally:
        set_scanner(scanner)
    url = f"/v1/organizations/{actors.orgs['f']}/factory/gallery"
    v = created["version"]

    other = await client.put(
        url, json={"version": v, "file_ids": [theirs]}, headers=actors.h("f_owner")
    )
    wrong = await client.put(
        url, json={"version": v, "file_ids": [general]}, headers=actors.h("f_owner")
    )
    raw = await client.put(
        url, json={"version": v, "file_ids": [unscanned]}, headers=actors.h("f_owner")
    )
    viewer = await client.put(
        url, json={"version": v, "file_ids": []}, headers=actors.h("f_viewer")
    )
    assert other.status_code == 404  # another org's file: the same not-found
    assert wrong.status_code == 422 and wrong.json()["code"] == "file_purpose_mismatch"
    assert raw.status_code == 409 and raw.json()["code"] == "file_not_scanned"
    assert viewer.status_code == 403


async def test_gallery_limit(client, actors, storage, scanner, monkeypatch):
    created = await profile(client, actors)
    monkeypatch.setattr(get_settings(), "factory_max_gallery_images", 1)
    ids = [
        (await upload(client, actors, purpose="gallery", name=f"{n}.png")).json()["id"]
        for n in range(2)
    ]
    r = await client.put(
        f"/v1/organizations/{actors.orgs['f']}/factory/gallery",
        json={"version": created["version"], "file_ids": ids},
        headers=actors.h("f_owner"),
    )
    assert r.status_code == 409 and r.json()["code"] == "gallery_limit_reached"


async def test_deleting_a_file_removes_it_from_the_gallery(
    client, db_session, actors, storage, scanner
):
    created = await profile(client, actors)
    file_id = (await upload(client, actors, purpose="gallery")).json()["id"]
    put = await client.put(
        f"/v1/organizations/{actors.orgs['f']}/factory/gallery",
        json={"version": created["version"], "file_ids": [file_id]},
        headers=actors.h("f_owner"),
    )
    assert put.status_code == 200
    deleted = await client.delete(
        f"/v1/organizations/{actors.orgs['f']}/files/{file_id}",
        headers=actors.h("f_owner"),
    )
    assert deleted.status_code == 204
    left = await db_session.scalar(
        select(func.count())
        .select_from(FactoryGallery)
        .where(FactoryGallery.file_id == uuid.UUID(file_id))
    )
    assert left == 0


async def test_database_binds_gallery_rows_to_the_factory_org(
    client, db_session, actors, storage, scanner
):
    """Direct SQL cannot put another organization's file in a gallery."""
    import sqlalchemy as sa

    created = await profile(client, actors)
    await profile(client, actors, org="g", who="g_owner")
    theirs = (
        await upload(client, actors, who="g_owner", org="g", purpose="gallery")
    ).json()["id"]
    for org in ("f", "g"):  # neither org pairing is accepted
        with pytest.raises(sa.exc.IntegrityError):
            async with db_session.begin_nested():
                db_session.add(
                    FactoryGallery(
                        factory_id=uuid.UUID(created["id"]),
                        organization_id=actors.orgs[org],
                        file_id=uuid.UUID(theirs),
                        position=0,
                    )
                )
                await db_session.flush()
