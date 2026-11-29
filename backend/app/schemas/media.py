from typing import Literal
from uuid import UUID

from pydantic import Field

from app.domain.common import MediaRecord
from app.schemas.custom_fields import BaseEntityDTO, StrictDTO


class MediaDTO(BaseEntityDTO):
    branch_id: UUID
    filename: str = Field(max_length=2000)
    mime: Literal["image/jpeg"]
    size: int = Field(ge=0)
    sha256: str = Field(max_length=2000)

    @classmethod
    def from_record(cls, record: MediaRecord) -> "MediaDTO":
        return cls(
            id=record.id,
            version=record.version,
            created_at=record.created_at,
            updated_at=record.updated_at,
            archived_at=record.archived_at,
            branch_id=record.branch_id,
            filename=record.filename,
            mime=record.mime,
            size=record.size,
            sha256=record.sha256,
        )


class MediaListDTO(StrictDTO):
    items: list[MediaDTO]
    total: int = Field(ge=0)
    limit: int = Field(ge=0)
    offset: int = Field(ge=0)
    revision: int = Field(ge=0)
