import hashlib
import os
import warnings
from contextlib import suppress
from dataclasses import replace
from datetime import datetime
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from app.api.errors import PayloadTooLargeError, UnsupportedMediaTypeError
from app.domain.access import PermissionAction, authorize_branch_access, authorize_role_action
from app.domain.common import (
    ConflictError,
    MediaRecord,
    NotFoundError,
    StaleVersionError,
    ValidationDomainError,
)
from app.domain.repository import UnitOfWork
from app.schemas.media import MediaDTO
from app.services.auth import AuthenticatedContext
from app.services.catalogs import (
    MutationOutcome,
    make_audit_record,
    make_idempotency_record,
)
from app.storage.json_uow import fsync_directory_if_posix, write_bytes_durably

MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_BRANCH_PHOTOS = 5
ALLOWED_IMAGE_FORMATS = frozenset({"JPEG", "PNG"})


def decode_and_reencode_jpeg(raw_bytes: bytes) -> bytes:
    if not raw_bytes:
        raise ValidationDomainError("EMPTY_FILE", "Файл изображения не может быть пустым.")
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        raise PayloadTooLargeError("FILE_TOO_LARGE", "Размер фотографии превышает 5 МБ.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw_bytes)) as opened:
                if opened.format not in ALLOWED_IMAGE_FORMATS:
                    raise UnsupportedMediaTypeError(
                        "UNSUPPORTED_MEDIA_TYPE",
                        "Допускаются только изображения в формате JPEG или PNG.",
                    )
                width, height = opened.size
                if width <= 0 or height <= 0:
                    raise UnsupportedMediaTypeError(
                        "UNSUPPORTED_MEDIA_TYPE",
                        "Некорректные размеры изображения.",
                    )
                if width * height > MAX_IMAGE_PIXELS:
                    raise PayloadTooLargeError(
                        "IMAGE_TOO_LARGE",
                        "Разрешение изображения превышает 20 мегапикселей.",
                    )
                transposed = ImageOps.exif_transpose(opened)
                rgb_image = _to_opaque_rgb(transposed)
                clean_image = Image.frombytes("RGB", rgb_image.size, rgb_image.tobytes())
                output = BytesIO()
                clean_image.save(output, format="JPEG", quality=88, optimize=True)
                return output.getvalue()
    except Image.DecompressionBombError as exc:
        raise PayloadTooLargeError(
            "IMAGE_TOO_LARGE",
            "Разрешение изображения превышает 20 мегапикселей.",
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise UnsupportedMediaTypeError(
            "UNSUPPORTED_MEDIA_TYPE",
            "Файл не является корректным изображением JPEG или PNG.",
        ) from exc


def _to_opaque_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def write_media_file_durably(media_dir: Path, filename: str, content: bytes) -> Path:
    media_dir.mkdir(parents=True, exist_ok=True)
    resolved_dir = media_dir.resolve()
    target_path = (resolved_dir / filename).resolve()
    if not target_path.is_relative_to(resolved_dir):
        raise ValidationDomainError("INVALID_MEDIA_PATH", "Недопустимый путь к медиафайлу.")
    temp_path = resolved_dir / f"{filename}.{os.getpid()}.{uuid4().hex}.tmp"
    try:
        write_bytes_durably(temp_path, content)
        os.replace(temp_path, target_path)
        fsync_directory_if_posix(resolved_dir)
    except Exception:
        if temp_path.exists():
            with suppress(OSError):
                temp_path.unlink()
        raise
    return target_path


class MediaService:
    def __init__(self, uow: UnitOfWork, media_dir: Path) -> None:
        self._uow = uow
        self._media_dir = media_dir

    def upload_branch_photo(
        self,
        auth: AuthenticatedContext,
        branch_id: UUID,
        raw_bytes: bytes,
        *,
        idempotency_key: UUID,
        route: str,
        request_id: UUID,
        now: datetime,
    ) -> MutationOutcome[MediaDTO]:
        authorize_role_action(auth.scope, PermissionAction.PHOTO_WRITE)
        authorize_branch_access(auth.scope, branch_id)

        branch_snapshot = next(
            (
                item
                for item in auth.snapshot.branches
                if item.id == branch_id and item.archived_at is None
            ),
            None,
        )
        if branch_snapshot is None:
            raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")

        request_hash = hashlib.sha256(f"{branch_id}:".encode() + raw_bytes).hexdigest()
        existing_read = next(
            (
                item
                for item in auth.snapshot.idempotency_records
                if item.principal_id == auth.user.id
                and item.route == route
                and item.key == str(idempotency_key)
                and item.expires_at > now
            ),
            None,
        )
        if existing_read is not None:
            if existing_read.request_hash != request_hash:
                raise ConflictError(
                    "IDEMPOTENCY_CONFLICT",
                    "Ключ идемпотентности уже использован с другим файлом.",
                )
            dto = MediaDTO.model_validate(dict(existing_read.response))
            return MutationOutcome(dto=dto, version=dto.version, replayed=True)

        if len(branch_snapshot.photo_ids) >= MAX_BRANCH_PHOTOS:
            raise ConflictError(
                "PHOTO_LIMIT_EXCEEDED",
                "Превышен лимит фотографий на отделение (максимум 5).",
            )

        jpeg_bytes = decode_and_reencode_jpeg(raw_bytes)
        media_id = uuid4()
        filename = f"{media_id}.jpg"
        sha256_hex = hashlib.sha256(jpeg_bytes).hexdigest()
        written_path = write_media_file_durably(self._media_dir, filename, jpeg_bytes)

        committed = False
        try:
            with self._uow.transaction() as tx:
                existing_idemp = tx.find_or_check_idempotency(
                    auth.user.id, route, str(idempotency_key), request_hash
                )
                if existing_idemp is not None:
                    with suppress(OSError):
                        written_path.unlink()
                    dto = MediaDTO.model_validate(dict(existing_idemp.response))
                    return MutationOutcome(dto=dto, version=dto.version, replayed=True)

                branch = tx.branches.get(branch_id, auth.scope, include_archived=False)
                if branch is None or not auth.scope.allows_branch_id(branch_id):
                    raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
                if len(branch.photo_ids) >= MAX_BRANCH_PHOTOS:
                    raise ConflictError(
                        "PHOTO_LIMIT_EXCEEDED",
                        "Превышен лимит фотографий на отделение (максимум 5).",
                    )

                record = MediaRecord(
                    id=media_id,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    archived_at=None,
                    branch_id=branch.id,
                    filename=filename,
                    mime="image/jpeg",
                    size=len(jpeg_bytes),
                    sha256=sha256_hex,
                )
                tx.media.add(record, auth.scope)
                tx.branches.update(
                    replace(branch, photo_ids=(*branch.photo_ids, media_id), updated_at=now),
                    auth.scope,
                    expected_version=branch.version,
                )
                dto = MediaDTO.from_record(record)
                serialized = dto.model_dump(mode="json")
                tx.append_audit(
                    make_audit_record(
                        actor_id=auth.user.id,
                        action="media.upload",
                        entity_type="media",
                        entity_id=record.id,
                        before=None,
                        after=serialized,
                        request_id=request_id,
                        now=now,
                    )
                )
                tx.save_idempotency_record(
                    make_idempotency_record(
                        principal_id=auth.user.id,
                        route=route,
                        key=idempotency_key,
                        request_hash=request_hash,
                        status_code=201,
                        response=serialized,
                        now=now,
                    )
                )
                tx.commit()
                committed = True
                return MutationOutcome(dto=dto, version=record.version)
        except Exception as exc:
            if not committed and isinstance(
                exc, (ConflictError, NotFoundError, StaleVersionError, ValidationDomainError)
            ):
                with suppress(OSError):
                    if written_path.exists():
                        written_path.unlink()
            raise

    def get_photo_metadata(self, auth: AuthenticatedContext, photo_id: UUID) -> MediaDTO:
        authorize_role_action(auth.scope, PermissionAction.PHOTO_READ)
        media = next(
            (
                item
                for item in auth.snapshot.media
                if item.id == photo_id and item.archived_at is None
            ),
            None,
        )
        if media is None or not auth.scope.allows_branch_id(media.branch_id):
            raise NotFoundError("NOT_FOUND", "Фотография не найдена или недоступна.")
        branch = next(
            (
                item
                for item in auth.snapshot.branches
                if item.id == media.branch_id and item.archived_at is None
            ),
            None,
        )
        if branch is None:
            raise NotFoundError("NOT_FOUND", "Отделение не найдено или недоступно.")
        return MediaDTO.from_record(media)

    def get_photo_bytes(self, auth: AuthenticatedContext, photo_id: UUID) -> bytes:
        media = self.get_photo_metadata(auth, photo_id)
        resolved_dir = self._media_dir.resolve()
        file_path = (resolved_dir / media.filename).resolve()
        if not file_path.is_relative_to(resolved_dir) or not file_path.is_file():
            raise NotFoundError("NOT_FOUND", "Файл фотографии не найден.")
        return file_path.read_bytes()

    def delete_photo(
        self,
        auth: AuthenticatedContext,
        photo_id: UUID,
        *,
        expected_version: int,
        request_id: UUID,
        now: datetime,
    ) -> None:
        authorize_role_action(auth.scope, PermissionAction.PHOTO_WRITE)

        with self._uow.transaction() as tx:
            existing = tx.media.get(photo_id, auth.scope, include_archived=True)
            if existing is None or not auth.scope.allows_branch_id(existing.branch_id):
                raise NotFoundError("NOT_FOUND", "Фотография не найдена или недоступна.")
            if existing.version != expected_version:
                raise StaleVersionError("STALE_VERSION", "Версия фотографии устарела.")

            before_dict = MediaDTO.from_record(existing).model_dump(mode="json")
            archived = tx.media.archive(
                photo_id,
                auth.scope,
                expected_version=expected_version,
                archived_at=now,
            )
            branch = tx.branches.get(existing.branch_id, auth.scope, include_archived=True)
            if branch is not None and photo_id in branch.photo_ids:
                tx.branches.update(
                    replace(
                        branch,
                        photo_ids=tuple(pid for pid in branch.photo_ids if pid != photo_id),
                        updated_at=now,
                    ),
                    auth.scope,
                    expected_version=branch.version,
                )
            after_dict = MediaDTO.from_record(archived).model_dump(mode="json")
            tx.append_audit(
                make_audit_record(
                    actor_id=auth.user.id,
                    action="media.delete",
                    entity_type="media",
                    entity_id=archived.id,
                    before=before_dict,
                    after=after_dict,
                    request_id=request_id,
                    now=now,
                )
            )
            tx.commit()
