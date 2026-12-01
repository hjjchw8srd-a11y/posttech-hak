from ipaddress import ip_address
from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: str = "development"
    demo_mode: bool = True
    zont_mode: str = "demo"
    zont_token: SecretStr | None = None
    zont_client: str = ""
    zont_network_id: str = ""
    zont_sync_seconds: int = Field(default=900, ge=60, le=86400)
    zont_analysis_seconds: int = Field(default=86400, ge=60, le=604800)
    zont_request_seconds: float = Field(default=1, ge=0.1, le=60)
    zont_scheduler_enabled: bool = True
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_origin: str = "http://127.0.0.1:5173"
    data_dir: Path = Path("data")
    state_file: Path | None = None
    dataset_index: Path | None = None
    forecast_python: Path | None = None
    forecast_features_dir: Path | None = None
    forecast_demo_file: Path | None = None
    receipt_tesseract: Path | None = None
    receipt_tessdata: Path | None = None
    ops_metadata_runtime: bool = False
    ops_metadata_dsn: SecretStr | None = None
    auth_database_dsn: SecretStr | None = None
    ops_database_dsn: SecretStr | None = None
    storage_backend: str = "auto"
    media_dir: Path | None = None
    test_data_dir: Path | None = None
    session_cookie_name: str = "postcode_session"
    session_ttl_hours: int = 8

    @field_validator("zont_mode")
    @classmethod
    def validate_zont_mode(cls, value: str) -> str:
        if value not in {"demo", "real"}:
            raise ValueError("ZONT_MODE должен быть demo или real")
        return value

    @field_validator("backend_host")
    @classmethod
    def validate_loopback_host(cls, value: str) -> str:
        if value == "localhost":
            return value
        try:
            parsed = ip_address(value)
        except ValueError as exc:
            raise ValueError("Разрешён только локальный loopback-адрес") from exc
        if not parsed.is_loopback:
            raise ValueError("Разрешён только локальный loopback-адрес")
        return value

    @model_validator(mode="after")
    def resolve_storage_paths(self) -> Self:
        if self.storage_backend == "auto":
            self.storage_backend = "json" if self.demo_mode or self.test_data_dir else "postgres"
        if self.storage_backend not in {"json", "postgres"}:
            raise ValueError("STORAGE_BACKEND должен быть json или postgres.")
        if self.storage_backend == "postgres":
            if self.zont_mode != ("demo" if self.demo_mode else "real"):
                raise ValueError("DEMO_MODE должен соответствовать ZONT_MODE.")
            if not self.auth_database_dsn or not self.ops_database_dsn:
                raise ValueError("Задайте AUTH_DATABASE_DSN и OPS_DATABASE_DSN.")
            from psycopg.conninfo import conninfo_to_dict

            try:
                auth = conninfo_to_dict(self.auth_database_dsn.get_secret_value())
                ops = conninfo_to_dict(self.ops_database_dsn.get_secret_value())
            except Exception:
                raise ValueError("Неверный формат подключения PostgreSQL.") from None
            if auth.get("dbname") == ops.get("dbname") or any(
                auth.get(key, default) != ops.get(key, default)
                for key, default in (("host", "localhost"), ("port", "5432"))
            ):
                raise ValueError("Нужны две разные базы на одном сервере PostgreSQL.")
            if self.ops_metadata_runtime:
                raise ValueError("Отключите устаревший OPS_METADATA_RUNTIME.")
        if self.ops_metadata_runtime and (
            self.ops_metadata_dsn is None or not self.ops_metadata_dsn.get_secret_value().strip()
        ):
            raise ValueError("Для PostgreSQL требуется OPS_METADATA_DSN.")
        base_dir = self.test_data_dir if self.test_data_dir is not None else self.data_dir
        self.data_dir = base_dir
        if self.test_data_dir is not None:
            if self.dataset_index is not None and not self.dataset_index.is_relative_to(base_dir):
                self.dataset_index = None
            if self.state_file is None or not self.state_file.is_relative_to(base_dir):
                self.state_file = base_dir / "demo-state.json"
            if self.media_dir is None or not self.media_dir.is_relative_to(base_dir):
                self.media_dir = base_dir / "media"
            return self
        if self.state_file is None:
            self.state_file = base_dir / "demo-state.json"
        if self.media_dir is None:
            self.media_dir = base_dir / "media"
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [self.frontend_origin.rstrip("/")]


def build_settings() -> Settings:
    return Settings()
