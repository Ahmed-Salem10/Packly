"""File storage: private tenant documents (rolled-back transaction; the
storage root is a per-test temporary directory)."""

import hashlib
import uuid
from pathlib import Path
from urllib.parse import quote

import pytest
from sqlalchemy import select

from packly.core import user_limits as ul
from packly.core.audit import AuditEvents
from packly.core.config import get_settings
from packly.core.middleware import BodySizeLimitMiddleware
from packly.core.redis import redis_client
from packly.core.storage import (
    InvalidKey,
    LocalFileStorage,
    ObjectTooLarge,
    object_key,
    set_storage,
)
from packly.modules.files.models import Files
from packly.modules.files.router import FILE_UPLOAD, UPLOAD_PATH_PATTERN
from tests import test_organizations
from tests.test_organizations import _headers

world = test_organizations.world

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\n%%EOF\n"


@pytest.fixture
def storage(tmp_path):
    root = tmp_path / "files"
    backend = LocalFileStorage(root)
    set_storage(backend)
    yield backend
    set_storage(None)


@pytest.fixture(autouse=True)
async def _clean_quota(world):
    yield
    keys = [
        k
        for org in (world.org_a, world.org_b)
        for k in ul.keys_for("file_upload", org, FILE_UPLOAD)
    ]
    await redis_client.delete(*keys)


def _url(org, suffix=""):
    return f"/v1/organizations/{org}/files{suffix}"


async def _upload(client, w, actor="member", name="scan.png", body=PNG, org=None):
    return await client.post(
        _url(org or w.org_a),
        content=body,
        headers={
            **_headers(w, actor),
            "Content-Type": "application/octet-stream",
            "X-File-Name": quote(name, safe=""),
        },
    )


def _stored(storage: LocalFileStorage) -> list[Path]:
    return (
        [p for p in storage.root.rglob("*") if p.is_file()]
        if storage.root.exists()
        else []
    )


# ───────────────────────── upload and download ─────────────────────────
async def test_member_uploads_and_a_viewer_downloads_privately(
    client, db_session, world, storage
):
    response = await _upload(client, world)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["content_type"] == "image/png" and body["size_bytes"] == len(PNG)
    assert body["filename"] == "scan.png"
    assert "url" not in response.text and "storage" not in response.text

    record = await db_session.get(Files, uuid.UUID(body["id"]))
    assert record is not None and record.sha256 == hashlib.sha256(PNG).hexdigest()
    [path] = _stored(storage)
    assert path.read_bytes() == PNG
    assert path.relative_to(storage.root).as_posix() == object_key(
        world.org_a, record.id
    )

    download = await client.get(
        _url(world.org_a, f"/{body['id']}/content"), headers=_headers(world, "viewer")
    )
    assert download.status_code == 200
    assert download.content == PNG
    assert download.headers["content-type"] == "image/png"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in download.headers["content-security-policy"]
    assert download.headers["cache-control"] == "private, no-store"

    listed = (
        await client.get(_url(world.org_a), headers=_headers(world, "viewer"))
    ).json()
    assert [i["id"] for i in listed["items"]] == [body["id"]]
    event = await db_session.scalar(
        select(AuditEvents).where(AuditEvents.target_id == record.id)
    )
    assert (
        event is not None
        and event.action == "file.uploaded"
        and event.event_metadata == {"type": "png"}
    )


async def test_viewers_and_anonymous_cannot_upload(client, world, storage):
    assert (await _upload(client, world, actor="viewer")).status_code == 403
    anonymous = await client.post(
        _url(world.org_a), headers={"X-File-Name": "a.png"}, content=PNG
    )
    assert anonymous.status_code == 401
    assert _stored(storage) == []


async def test_type_comes_from_the_content_not_the_header(client, world, storage):
    response = await client.post(
        _url(world.org_a),
        content=JPEG,
        headers={
            **_headers(world, "member"),
            "Content-Type": "text/html",
            "X-File-Name": "photo.jpg",
        },
    )
    assert response.status_code == 201
    assert response.json()["content_type"] == "image/jpeg"


# ───────────────────────── malicious content and names ─────────────────────────
@pytest.mark.parametrize(
    ("name", "body", "code"),
    [
        ("page.html", b"<script>alert(1)</script>", "file_type_not_allowed"),
        ("image.png", b"<svg onload=alert(1)>", "file_type_not_allowed"),
        ("tool.exe", b"MZ\x90\x00", "file_type_not_allowed"),
        ("doc.png", PDF, "file_type_mismatch"),  # a PDF disguised as an image
        ("photo.pdf", PNG, "file_type_mismatch"),
        ("empty.png", b"", "file_empty"),
        (
            "macro.pdf",
            b"%PDF-1.4\n<< /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >>",
            "file_content_rejected",
        ),
        (
            "launch.pdf",
            b"%PDF-1.4\n<< /S /Launch /F (cmd.exe) >>",
            "file_content_rejected",
        ),
        ("noext", PNG, "file_name_invalid"),
    ],
)
async def test_malicious_or_mismatched_uploads_are_refused_and_leave_nothing(
    client, world, storage, name, body, code
):
    response = await _upload(client, world, name=name, body=body)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == code
    assert _stored(storage) == []


async def test_active_content_split_across_chunks_is_found(client, world, storage):
    padding = b"%PDF-1.4\n" + b"%" * (64 * 1024 - 12)
    body = padding + b"/JavaScript (x)"  # the marker straddles the 64 KiB boundary

    async def chunks():
        yield body[: 64 * 1024]
        yield body[64 * 1024 :]

    response = await client.post(
        _url(world.org_a),
        content=chunks(),
        headers={**_headers(world, "member"), "X-File-Name": "big.pdf"},
    )
    assert (
        response.status_code == 422
        and response.json()["code"] == "file_content_rejected"
    )
    assert _stored(storage) == []


@pytest.mark.parametrize(
    "raw",
    [
        "../../../etc/passwd.png",
        "..\\..\\windows\\win.png",
        "/abs/path.png",
        "a/b/../../c.png",
    ],
)
async def test_path_traversal_names_only_change_the_display_name(
    client, world, storage, raw
):
    response = await _upload(client, world, name=raw)
    assert response.status_code == 201
    name = response.json()["filename"]
    assert "/" not in name and "\\" not in name and not name.startswith(".")
    [path] = _stored(storage)
    assert storage.root in path.resolve().parents


async def test_control_and_bidi_characters_are_removed_from_names(
    client, world, storage
):
    response = await _upload(client, world, name="invoice\u202egnp.exe\x00.png")
    assert response.status_code == 201
    name = response.json()["filename"]
    assert "\u202e" not in name and "\x00" not in name
    download = await client.get(
        _url(world.org_a, f"/{response.json()['id']}/content"),
        headers=_headers(world, "member"),
    )
    disposition = download.headers["content-disposition"]
    assert (
        "\u202e" not in disposition
        and "\r" not in disposition
        and "\n" not in disposition
    )


def test_storage_keys_cannot_leave_the_root(tmp_path):
    backend = LocalFileStorage(tmp_path)
    for key in (
        "../x",
        "..",
        "a/b",
        f"{'a' * 32}/../{'b' * 32}",
        f"{'A' * 32}/{'b' * 32}",
        "",
    ):
        with pytest.raises(InvalidKey):
            backend._path(key)


async def test_storage_refuses_objects_over_the_limit_without_leftovers(tmp_path):
    backend = LocalFileStorage(tmp_path)

    async def chunks():
        for _ in range(4):
            yield b"x" * 1000

    with pytest.raises(ObjectTooLarge):
        await backend.put(object_key(uuid.uuid4(), uuid.uuid4()), chunks(), 3000)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_the_upload_route_has_its_own_body_limit():
    middleware = BodySizeLimitMiddleware(
        None, 1000, {UPLOAD_PATH_PATTERN: 5000, "/v1/other": 2000}
    )
    org = uuid.uuid4()
    assert middleware.limit_for(f"/v1/organizations/{org}/files") == 5000
    assert middleware.limit_for(f"/v1/organizations/{org}/files/{uuid.uuid4()}") == 1000
    assert middleware.limit_for(f"/v1/organizations/{org}/members") == 1000
    assert middleware.limit_for("/v1/other/x") == 2000


async def test_storage_quota_is_enforced(client, world, storage, monkeypatch):
    monkeypatch.setattr(get_settings(), "org_storage_quota_bytes", len(PNG) + 10)
    assert (await _upload(client, world)).status_code == 201
    refused = await _upload(client, world)
    assert (
        refused.status_code == 409
        and refused.json()["code"] == "storage_quota_exceeded"
    )
    assert len(_stored(storage)) == 1


# ───────────────────────── isolation ─────────────────────────
async def test_other_tenants_and_unknown_ids_get_the_same_404(client, world, storage):
    file_id = (await _upload(client, world)).json()["id"]
    unknown = str(uuid.uuid4())
    strip = lambda r: {k: v for k, v in r.json().items() if k != "request_id"}
    for suffix in ("", "/content"):
        # The other tenant's owner, through their own organization's path.
        theirs = await client.get(
            _url(world.org_b, f"/{file_id}{suffix}"),
            headers=_headers(world, "outsider"),
        )
        missing = await client.get(
            _url(world.org_b, f"/{unknown}{suffix}"),
            headers=_headers(world, "outsider"),
        )
        assert theirs.status_code == missing.status_code == 404
        assert strip(theirs) == strip(missing)
        # Through the victim's path: not a member, so the organization is a 404.
        assert (
            await client.get(
                _url(world.org_a, f"/{file_id}{suffix}"),
                headers=_headers(world, "outsider"),
            )
        ).status_code == 404
    deleted = await client.delete(
        _url(world.org_b, f"/{file_id}"), headers=_headers(world, "outsider")
    )
    assert deleted.status_code == 404
    listed = (
        await client.get(_url(world.org_b), headers=_headers(world, "outsider"))
    ).json()
    assert listed["items"] == []
    assert (
        await client.get(
            _url(world.org_a, f"/{file_id}"), headers=_headers(world, "member")
        )
    ).status_code == 200


async def test_staff_have_no_access_to_tenant_files(client, world, storage):
    file_id = (await _upload(client, world)).json()["id"]
    response = await client.get(
        _url(world.org_a, f"/{file_id}/content"), headers=_headers(world, "staff")
    )
    assert response.status_code == 404


# ───────────────────────── delete ─────────────────────────
async def test_delete_rules_and_soft_delete(client, db_session, world, storage):
    file_id = (await _upload(client, world, actor="owner")).json()["id"]
    for actor in ("member", "viewer"):
        assert (
            await client.delete(
                _url(world.org_a, f"/{file_id}"), headers=_headers(world, actor)
            )
        ).status_code == 403
    mine = (await _upload(client, world, actor="member")).json()["id"]
    assert (
        await client.delete(
            _url(world.org_a, f"/{mine}"), headers=_headers(world, "member")
        )
    ).status_code == 204
    assert (
        await client.delete(
            _url(world.org_a, f"/{file_id}"), headers=_headers(world, "owner")
        )
    ).status_code == 204
    for gone in (file_id, mine):
        assert (
            await client.get(
                _url(world.org_a, f"/{gone}/content"), headers=_headers(world, "owner")
            )
        ).status_code == 404
        record = await db_session.get(Files, uuid.UUID(gone), populate_existing=True)
        assert (
            record is not None
            and record.status == "deleted"
            and record.deleted_at is not None
        )
    actions = (
        await db_session.scalars(
            select(AuditEvents.action).where(
                AuditEvents.target_id.in_([uuid.UUID(file_id), uuid.UUID(mine)])
            )
        )
    ).all()
    assert sorted(actions) == [
        "file.deleted",
        "file.deleted",
        "file.uploaded",
        "file.uploaded",
    ]


async def test_pagination_lists_every_file_once(client, world, storage):
    ids = {
        (await _upload(client, world, name=f"f{n}.png")).json()["id"] for n in range(7)
    }
    seen, cursor = [], None
    for _ in range(5):
        params = {"limit": 3, **({"after": cursor} if cursor else {})}
        page = (
            await client.get(
                _url(world.org_a), params=params, headers=_headers(world, "viewer")
            )
        ).json()
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert len(seen) == 7 and set(seen) == ids


# ───────────────────────── review fixes ─────────────────────────
@pytest.mark.parametrize(
    "body",
    [
        b"%PDF-1.4\n<< /S /J#61vaScript /JS (x) >>",  # hex-escaped name
        b"%PDF-1.4\n<< /S /#4A#53 (x) >>",  # /JS fully escaped
        b"%PDF-1.4\n<< /S /L#61unch /F (cmd) >>",
        b"%PDF-1.4\n<< /Names << /EmbeddedFiles 2 0 R >> >>",
    ],
)
async def test_escaped_active_content_names_are_found(client, world, storage, body):
    response = await _upload(client, world, name="x.pdf", body=body)
    assert response.status_code == 422
    assert response.json()["code"] == "file_content_rejected"
    assert _stored(storage) == []


async def test_an_escaped_name_split_across_chunks_is_found(client, world, storage):
    padding = b"%PDF-1.4\n" + b"%" * (64 * 1024 - 13)
    body = padding + b"/J#61vaScript (x)"

    async def chunks():
        yield body[: 64 * 1024]
        yield body[64 * 1024 :]

    response = await client.post(
        _url(world.org_a),
        content=chunks(),
        headers={**_headers(world, "member"), "X-File-Name": "big.pdf"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "file_content_rejected"


def test_benign_pdf_names_are_accepted():
    from packly.modules.files.validation import has_active_content

    assert not has_active_content(
        b"<< /Type /Catalog /JSON 1 /Javascripts 2 /XFAX 3 >>"
    )
    assert has_active_content(b"<< /AA << /O << /S /JavaScript >> >> >>")


async def test_the_name_travels_in_a_header_not_the_url(client, world, storage):
    response = await _upload(client, world, name="عقد التوريد.pdf", body=PDF)
    assert response.status_code == 201
    assert response.json()["filename"] == "عقد التوريد.pdf"
    query_only = await client.post(
        _url(world.org_a),
        params={"filename": "a.png"},
        content=PNG,
        headers=_headers(world, "member"),
    )
    assert query_only.status_code == 422  # the header is required


async def test_an_invalid_percent_encoded_name_is_refused(client, world, storage):
    response = await client.post(
        _url(world.org_a),
        content=PNG,
        headers={**_headers(world, "member"), "X-File-Name": "bad%FF%FE.png"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "file_name_invalid"
    assert _stored(storage) == []
