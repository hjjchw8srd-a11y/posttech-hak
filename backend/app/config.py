from ipaddress import ip_address
from pathlib import Path
from typing import Self

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    demo_mode: bool = True
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_origin: str = "http://127.0.0.1:5173"
    data_dir: Path = Path("data")
    state_file: Path | None = None
    media_dir: Path | None = None
    test_data_dir: Path | None = None
    session_cookie_name: str = "postcode_session"
    session_ttl_hours: int = 8
    ml_demo_mode: bool = False
    ml_demo_state_file: Path | None = None
    ml_demo_bundle_dir: Path = Path(__file__).resolve().parents[2] / "heat_results/heat_norm"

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
        base_dir = self.test_data_dir if self.test_data_dir is not None else self.data_dir
        self.data_dir = base_dir
        if self.test_data_dir is not None:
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

    @model_validator(mode="after")
    def validate_ml_demo_paths(self) -> Self:
        if self.ml_demo_mode:
            if not self.demo_mode or self.ml_demo_state_file is None:
                raise ValueError("ML demo requires DEMO_MODE and ML_DEMO_STATE_FILE")
            if self.state_file is not None:
                state = self.state_file.resolve()
                backup = state.with_name(f"{state.stem}.backup.json")
                if self.ml_demo_state_file.resolve() in (state, backup):
                    raise ValueError("ML demo requires a separate snapshot")
        return self


def build_settings() -> Settings:
    return Settings()
