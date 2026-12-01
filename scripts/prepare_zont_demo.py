import json
from pathlib import Path

from app.api.composition import storage_for
from app.config import Settings
from app.domain.clock import SystemClock
from app.seed.cli import execute_seed
from app.seed.demo_users import DEMO_PASSWORD, ensure_demo_engineer, sync_demo_credentials


def prepare_demo(directory: Path):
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
    clock = SystemClock()
    uow = storage_for(settings, clock)
    if not uow.read_snapshot().is_demo:
        raise RuntimeError("Для демонстрации требуется синтетический снимок.")
    ensure_demo_engineer(uow, clock.now())
    accounts = [
        {"role": user.role_code.value, "login": user.login, "password": DEMO_PASSWORD}
        for user in sync_demo_credentials(uow, initialize=True)
    ]
    payload = json.dumps(accounts, ensure_ascii=False, indent=2) + "\n"
    if not credentials.is_file() or credentials.read_text(encoding="utf-8") != payload:
        credentials.write_text(payload, encoding="utf-8")
    print(f"Демонстрация готова: {directory}")
    print(f"Учётные данные: {credentials}")


if __name__ == "__main__":
    prepare_demo(Path(__file__).resolve().parents[1] / "outputs" / "zont-demo")
