from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.custom_fields import StrictDTO

HeatAction = Literal["regulate", "measure", "inspect_building", "prepare_claim"]


class HeatWorkDTO(StrictDTO):
    id: UUID
    branch_id: UUID
    source_id: str
    month: str
    title: str
    assignee: str
    due_at: datetime
    status: str
    result: str | None


class HeatQualityCaseDTO(StrictDTO):
    contract_id: str
    episode_id: str | None
    counterparty: str
    period_start: str
    period_end: str
    hours: str | None
    hourly_rate: str | None
    claim_rub: str | None
    received_rub: str
    observation_count: int
    status: str
    draft: str | None


class HeatActionDTO(StrictDTO):
    kind: HeatAction
    episode_id: str | None = None
    title: str


class HeatBranchOperationsDTO(StrictDTO):
    payment_scheme: str
    bill_rub: str | None
    variable_savings_rub: str | None
    quality: list[HeatQualityCaseDTO]
    actions: list[HeatActionDTO]
    tasks: list[HeatWorkDTO]


class HeatNetworkMoneyDTO(StrictDTO):
    potential_claim_rub: str | None
    received_rub: str | None
    assessed_contracts: int


class HeatWorkCreateDTO(StrictDTO):
    kind: HeatAction
    episode_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")


class HeatWorkCompleteDTO(StrictDTO):
    result: str = Field(min_length=1, max_length=2000, pattern=r"\S")


class HeatPaymentDTO(StrictDTO):
    status: Literal["counterparty_confirmed", "received"]
    amount: Decimal = Field(default=Decimal(0), ge=0, max_digits=15, decimal_places=2)
