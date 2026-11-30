from pydantic import BaseModel


class DatasetResourceDTO(BaseModel):
    resource: str
    unit: str
    actual: str | None
    cost_rub: str | None
    forecast: str | None
    forecast_source: str | None


class DatasetBranchDTO(BaseModel):
    branch_code: str
    dataset_version: str
    months: list[str]
    passport: dict[str, str]
    items: list[DatasetResourceDTO]
