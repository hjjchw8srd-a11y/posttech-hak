import argparse
import warnings
from dataclasses import replace
from getpass import GetPassWarning, getpass
from pathlib import Path
from uuid import UUID, uuid4

from app.api.composition import storage_for
from app.config import Settings
from app.domain.access import invalidate_user_sessions_and_previews
from app.domain.clock import SystemClock
from app.domain.common import DomainError, RoleCode
from app.domain.repository import UnitOfWork
from app.services.auth import can_sign_in, internal_user_scope
from app.services.catalogs import make_audit_record
from app.services.passwords import (
    ensure_unique_login,
    hash_password,
    validate_login,
    validate_password,
)


def configure_owner(uow: UnitOfWork, user_id: UUID, login: str, password: str) -> None:
    login = validate_login(login)
    password_hash = hash_password(validate_password(password))
    with uow.transaction() as tx:
        snapshot = tx.snapshot()
        owner = next(
            (
                user for user in snapshot.users
                if user.id == user_id and user.role_code == RoleCode.NETWORK_OWNER
            ),
            None,
        )
        if owner is None or not can_sign_in(owner, snapshot):
            raise ValueError("Активный владелец сети с таким идентификатором не найден.")
        ensure_unique_login(snapshot, login, owner.id)
        now = SystemClock().now()
        tx.users.update(
            replace(
                owner, login=login, password_hash=password_hash,
                must_change_password=False, updated_at=now,
            ),
            internal_user_scope(owner),
            expected_version=owner.version,
        )
        invalidate_user_sessions_and_previews(tx, owner.id, now)
        tx.append_audit(
            make_audit_record(
                actor_id=owner.id, action="auth.owner.credentials.configure", entity_type="user",
                entity_id=owner.id, request_id=uuid4(), now=now, before=None, after=None,
            )
        )
        tx.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description="Локальная настройка входа владельца сети")
    parser.add_argument("--data-dir", type=Path, help="Каталог с существующим снимком приложения")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-owners", help="Показать активных владельцев и их сети")
    configure = commands.add_parser("set-owner", help="Задать логин и пароль выбранного владельца")
    configure.add_argument("--user-id", type=UUID, required=True)
    configure.add_argument("--login", required=True)
    args = parser.parse_args()
    if args.data_dir is not None:
        settings = Settings(
            _env_file=None, data_dir=args.data_dir, test_data_dir=args.data_dir,
            ops_metadata_runtime=False, storage_backend="json", demo_mode=True,
            auth_database_dsn=None, ops_database_dsn=None,
        )
    else:
        settings = Settings()
    if settings.storage_backend != "postgres" and (
        settings.state_file is None or not settings.state_file.is_file()
    ):
        parser.exit(1, "Сначала подготовьте снимок приложения.\n")

    uow = storage_for(settings, SystemClock())
    if args.command == "list-owners":
        snapshot = uow.read_snapshot()
        network_names = {network.id: network.name for network in snapshot.networks}
        for owner in snapshot.users:
            if owner.role_code == RoleCode.NETWORK_OWNER and can_sign_in(owner, snapshot):
                print(f"{owner.id} | {owner.display_name} | {network_names[owner.network_id]}")
        return

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Пароль владельца (15–128 символов): ")
            confirmation = getpass("Повторите пароль: ")
        if password != confirmation:
            raise ValueError("Пароли не совпадают.")
        configure_owner(uow, args.user_id, args.login, password)
    except (ValueError, DomainError) as error:
        parser.exit(1, f"{error}\n")
    except (GetPassWarning, EOFError):
        parser.exit(1, "Запустите команду в интерактивном терминале со скрытым вводом.\n")
    print("Учётная запись владельца настроена.")


if __name__ == "__main__":
    main()
