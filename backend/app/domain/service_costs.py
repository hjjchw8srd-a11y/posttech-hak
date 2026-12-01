from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from app.domain.common import AnalyticKind, ResourceTypeRecord, ResourceUnit

WORK_SERVICES_ID = uuid5(NAMESPACE_URL, "postcode:work-services")
WORK_SERVICES_CODE = "work_services"


def ensure_work_services_resource(tx, snapshot, scope, now):
    existing = next((item for item in snapshot.resource_types if item.id == WORK_SERVICES_ID), None)
    if existing is not None:
        return existing
    record = ResourceTypeRecord(
        WORK_SERVICES_ID,
        1,
        now,
        now,
        None,
        WORK_SERVICES_CODE,
        "Услуги по работам",
        ResourceUnit.CUSTOM,
        "₽",
        AnalyticKind.CUSTOM,
        True,
    )
    return tx.resource_types.add(record, scope)


def service_expenses(snapshot, branch_id, month):
    receipts = [
        item.data.get("expense")
        for item in snapshot.service_requests
        if item.branch_id == branch_id
        and item.archived_at is None
        and item.data.get("expense")
        and str(item.data["expense"].get("paid_on", "")).startswith(month)
    ]
    return sum((Decimal(str(receipt["amount_rub"])) for receipt in receipts), Decimal("0.00")), len(
        receipts
    )
