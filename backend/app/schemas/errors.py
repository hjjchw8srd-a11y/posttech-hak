from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ErrorDetailDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    message: str


class ErrorBodyDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: list[ErrorDetailDTO]
    request_id: UUID


class ErrorEnvelopeDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBodyDTO
