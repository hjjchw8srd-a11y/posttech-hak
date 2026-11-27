from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def temp_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    state_file = data_dir / "demo-state.json"
    media_dir = data_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TEST_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("STATE_FILE", str(state_file))
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("DEMO_MODE", "true")
    return data_dir


@pytest.fixture
def test_settings(temp_data_dir: Path) -> Settings:
    return Settings(
        _env_file=None,
        demo_mode=True,
        data_dir=temp_data_dir,
        state_file=temp_data_dir / "demo-state.json",
        media_dir=temp_data_dir / "media",
        test_data_dir=temp_data_dir,
    )


@pytest.fixture
def api_client(test_settings: Settings) -> Iterator[TestClient]:
    application = create_app(test_settings)
    with TestClient(application) as client:
        yield client
