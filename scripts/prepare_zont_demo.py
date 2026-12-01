import json
from dataclasses import replace
from pathlib import Path
from secrets import token_urlsafe

from app.api.composition import storage_for
from app.config import Settings
from app.domain.clock import SystemClock
from app.domain.common import RoleCode
from app.seed.cli import execute_seed
from app.seed.demo_users import DEMO_ENGINEER_ID, ensure_demo_engineer
from app.services.auth import internal_user_scope
from app.services.passwords import hash_password


def prepare_demo():
    directory = Path(__file__).resolve().parents[1] / "outputs" / "zont-demo"
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "zont-demo.marker"
    state = directory / "demo-state.json"
    credentials = directory / "credentials.json"
    if state.exists() and not marker.exists():
        raise RuntimeError("Каталог уже содержит посторонний снимок. Демонстрация его не изменяет.")
    execute_seed(state_file=state)
    marker.touch()
    settings = Settings(_env_file=None, test_data_dir=directory, ops_metadata_runtime=False,
                        storage_backend="json", demo_mode=True, zont_mode="demo",
                        auth_database_dsn=None, ops_database_dsn=None)
    uow = storage_for(settings, SystemClock())
    if settings.auth_database_dsn:
        uow.migrate_credentials()
    if not uow.read_snapshot().is_demo:
        raise RuntimeError("Для демонстрации требуется синтетический снимок.")
    if credentials.is_file():
        print(f"Демонстрация готова: {directory}")
        print(f"Учётные данные: {credentials}")
        return
    ensure_demo_engineer(uow, SystemClock().now())
    password = token_urlsafe(20)
    accounts = []
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        engineer = next(u for u in snapshot.users if u.id == DEMO_ENGINEER_ID and u.active)
        for role in [RoleCode.NETWORK_OWNER, RoleCode.ENGINEER, RoleCode.EMPLOYEE]:
            user = next(u for u in snapshot.users if u.role_code == role and u.active
                        and u.archived_at is None and (
                            u.primary_branch_id in engineer.branch_ids if role == RoleCode.EMPLOYEE
                            else u.id == engineer.id if role == RoleCode.ENGINEER
                            else u.network_id == engineer.network_id))
            login = "demo-" + {RoleCode.NETWORK_OWNER: "owner", RoleCode.ENGINEER: "engineer",
                               RoleCode.EMPLOYEE: "employee"}[role]
            tx.users.update(replace(user, login=login, password_hash=hash_password(password),
                                    must_change_password=False), internal_user_scope(user),
                            expected_version=user.version)
            accounts.append({"role": role.value, "login": login, "password": password})
        tx.commit()
    credentials.write_text(json.dumps(accounts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Демонстрация готова: {directory}")
    print(f"Учётные данные: {credentials}")


if __name__ == "__main__":
    prepare_demo()
