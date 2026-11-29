from io import BytesIO
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
from tests.api.test_registry import (
    ALLOWED_ORIGIN,
    assert_matches_openapi,
    build_registry_test_app,
    login_as_role,
)

from app.config import Settings
from app.domain.common import RoleCode


def make_png_bytes(width: int = 32, height: int = 24) -> bytes:
    img = Image.new("RGBA", (width, height), (15, 76, 129, 180))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_jpeg_with_exif(secret_marker: str = "EXIF_GPS_SECRET_MARKER") -> bytes:
    img = Image.new("RGB", (40, 30), (200, 120, 40))
    exif = Image.Exif()
    exif[0x010E] = secret_marker
    exif[0x013B] = secret_marker
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    raw = buf.getvalue()
    assert secret_marker.encode("ascii") in raw
    return raw


def test_photo_upload_reencode_exif_removal_private_get_and_restart(
    test_settings: Settings,
) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    branch_id = employee.branch_ids[0]
    jpeg_with_exif = make_jpeg_with_exif()
    png_bytes = make_png_bytes()

    with TestClient(app) as mgr_client:
        login_as_role(mgr_client, uow, RoleCode.MANAGER)
        idemp_key = str(uuid4())

        upload_resp = mgr_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("../../evil_name.jpg", jpeg_with_exif, "image/jpeg")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert upload_resp.status_code == 201
        media_body = upload_resp.json()
        assert_matches_openapi("Media", media_body)
        assert upload_resp.headers["etag"] == '"1"'
        assert media_body["mime"] == "image/jpeg"
        assert "evil_name" not in media_body["filename"]
        photo_id = media_body["id"]

        replay_resp = mgr_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("other.jpg", jpeg_with_exif, "image/jpeg")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert replay_resp.status_code == 201
        assert replay_resp.json()["id"] == photo_id

        conflict_resp = mgr_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("png.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": idemp_key},
        )
        assert conflict_resp.status_code == 409

        png_upload = mgr_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("photo.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert png_upload.status_code == 201
        assert png_upload.json()["mime"] == "image/jpeg"

        raw_token = mgr_client.cookies.get(test_settings.session_cookie_name)

    restarted_app, _, _, _ = build_registry_test_app(test_settings, seed_initial=False)
    with TestClient(restarted_app) as restarted_client:
        restarted_client.cookies.set(test_settings.session_cookie_name, raw_token or "")
        get_resp = restarted_client.get(f"/api/v1/photos/{photo_id}")
        assert get_resp.status_code == 200
        assert get_resp.headers["content-type"].startswith("image/jpeg")
        assert b"EXIF_GPS_SECRET_MARKER" not in get_resp.content
        with Image.open(BytesIO(get_resp.content)) as decoded:
            assert decoded.format == "JPEG"
            assert len(decoded.getexif()) == 0

        branch_after = restarted_client.get(f"/api/v1/branches/{branch_id}").json()
        assert photo_id in branch_after["photo_ids"]
        metadata = restarted_client.get(f"/api/v1/photos/{photo_id}/metadata")
        assert metadata.status_code == 200
        assert_matches_openapi("Media", metadata.json())
        assert metadata.json()["version"] == 1
        assert metadata.headers["etag"] == '"1"'
        assert metadata.headers["cache-control"] == "private, no-store"
        assert branch_after["version"] != metadata.json()["version"]
        assert restarted_client.delete(
            f"/api/v1/photos/{photo_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": f'"{branch_after["version"]}"'},
        ).status_code == 412
        assert restarted_client.delete(
            f"/api/v1/photos/{photo_id}",
            headers={"Origin": ALLOWED_ORIGIN, "If-Match": metadata.headers["etag"]},
        ).status_code == 204
        assert restarted_client.get(f"/api/v1/photos/{photo_id}/metadata").status_code == 404
        assert restarted_client.get(f"/api/v1/photos/{photo_id}").status_code == 404
        assert photo_id not in restarted_client.get(
            f"/api/v1/branches/{branch_id}"
        ).json()["photo_ids"]


def test_photo_limits_invalid_types_and_max_count(test_settings: Settings) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    branch_id = snap.branches[0].id
    png_bytes = make_png_bytes()
    oversize_bytes = b"x" * (5 * 1024 * 1024 + 1)

    gif_buf = BytesIO()
    Image.new("RGB", (10, 10), (0, 0, 0)).save(gif_buf, format="GIF")
    gif_bytes = gif_buf.getvalue()

    huge_pixel_buf = BytesIO()
    Image.new("1", (5000, 5000), 0).save(huge_pixel_buf, format="PNG")
    huge_pixel_bytes = huge_pixel_buf.getvalue()

    with TestClient(app) as admin_client:
        login_as_role(admin_client, uow, RoleCode.ADMIN)

        assert (
            admin_client.post(
                f"/api/v1/branches/{branch_id}/photos",
                files={"file": ("fake.jpg", b"not-an-image", "image/jpeg")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 415
        )
        assert (
            admin_client.post(
                f"/api/v1/branches/{branch_id}/photos",
                files={"file": ("anim.gif", gif_bytes, "image/gif")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 415
        )
        assert (
            admin_client.post(
                f"/api/v1/branches/{branch_id}/photos",
                files={"file": ("big.jpg", oversize_bytes, "image/jpeg")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 413
        )
        assert (
            admin_client.post(
                f"/api/v1/branches/{branch_id}/photos",
                files={"file": ("huge.png", huge_pixel_bytes, "image/png")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 413
        )

        uploaded_ids: list[str] = []
        for _ in range(5):
            ok_resp = admin_client.post(
                f"/api/v1/branches/{branch_id}/photos",
                files={"file": ("ok.png", png_bytes, "image/png")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            )
            assert ok_resp.status_code == 201
            uploaded_ids.append(ok_resp.json()["id"])

        sixth_resp = admin_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("sixth.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert sixth_resp.status_code == 409

        assert (
            admin_client.delete(
                f"/api/v1/photos/{uploaded_ids[0]}",
                headers={"Origin": ALLOWED_ORIGIN},
            ).status_code
            == 428
        )
        assert (
            admin_client.delete(
                f"/api/v1/photos/{uploaded_ids[0]}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"99"'},
            ).status_code
            == 412
        )
        assert (
            admin_client.delete(
                f"/api/v1/photos/{uploaded_ids[0]}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 204
        )
        assert admin_client.get(f"/api/v1/photos/{uploaded_ids[0]}").status_code == 404

        replacement = admin_client.post(
            f"/api/v1/branches/{branch_id}/photos",
            files={"file": ("replacement.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        )
        assert replacement.status_code == 201


def test_photo_rbac_and_scope_isolation_404(test_settings: Settings) -> None:
    app, _, uow, _ = build_registry_test_app(test_settings)
    snap = uow.read_snapshot()
    employee = next(u for u in snap.users if u.role_code == RoleCode.EMPLOYEE)
    reg_mgr = next(u for u in snap.users if u.role_code == RoleCode.REGIONAL_MANAGER)
    own_branch_id = employee.branch_ids[0]
    foreign_branch_id = next(
        b.id
        for b in snap.branches
        if b.id != own_branch_id
        and any(
            s.id == b.settlement_id and s.region_id not in set(reg_mgr.region_ids)
            for s in snap.settlements
        )
    )
    png_bytes = make_png_bytes()

    with (
        TestClient(app) as anon_client,
        TestClient(app) as emp_client,
        TestClient(app) as maint_client,
        TestClient(app) as reg_client,
        TestClient(app) as mgr_client,
    ):
        login_as_role(emp_client, uow, RoleCode.EMPLOYEE)
        login_as_role(maint_client, uow, RoleCode.MAINTENANCE)
        login_as_role(reg_client, uow, RoleCode.REGIONAL_MANAGER)
        login_as_role(mgr_client, uow, RoleCode.MANAGER)

        own_photo = mgr_client.post(
            f"/api/v1/branches/{own_branch_id}/photos",
            files={"file": ("own.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        ).json()["id"]
        foreign_photo = mgr_client.post(
            f"/api/v1/branches/{foreign_branch_id}/photos",
            files={"file": ("foreign.png", png_bytes, "image/png")},
            headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
        ).json()["id"]

        assert anon_client.get(f"/api/v1/photos/{own_photo}").status_code == 401
        assert emp_client.get(f"/api/v1/photos/{own_photo}").status_code == 200
        assert emp_client.get(f"/api/v1/photos/{foreign_photo}").status_code == 404
        assert (
            emp_client.post(
                f"/api/v1/branches/{own_branch_id}/photos",
                files={"file": ("emp.png", png_bytes, "image/png")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )
        assert (
            maint_client.post(
                f"/api/v1/branches/{own_branch_id}/photos",
                files={"file": ("maint.png", png_bytes, "image/png")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 403
        )
        assert (
            maint_client.delete(
                f"/api/v1/photos/{own_photo}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 403
        )
        assert reg_client.get(f"/api/v1/photos/{foreign_photo}").status_code == 404
        assert anon_client.get(f"/api/v1/photos/{own_photo}/metadata").status_code == 401
        assert emp_client.get(f"/api/v1/photos/{own_photo}/metadata").status_code == 200
        assert emp_client.get(f"/api/v1/photos/{foreign_photo}/metadata").status_code == 404
        assert reg_client.get(f"/api/v1/photos/{foreign_photo}/metadata").status_code == 404
        assert (
            reg_client.post(
                f"/api/v1/branches/{foreign_branch_id}/photos",
                files={"file": ("reg.png", png_bytes, "image/png")},
                headers={"Origin": ALLOWED_ORIGIN, "Idempotency-Key": str(uuid4())},
            ).status_code
            == 404
        )
        assert (
            reg_client.delete(
                f"/api/v1/photos/{foreign_photo}",
                headers={"Origin": ALLOWED_ORIGIN, "If-Match": '"1"'},
            ).status_code
            == 404
        )
