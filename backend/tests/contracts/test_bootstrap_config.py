from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app


@pytest.mark.contract
def test_settings_derives_storage_paths_and_enforces_test_data_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    custom_data_dir = tmp_path / "custom_data"
    monkeypatch.setenv("DATA_DIR", str(custom_data_dir))
    monkeypatch.delenv("STATE_FILE", raising=False)
    monkeypatch.delenv("MEDIA_DIR", raising=False)
    monkeypatch.delenv("TEST_DATA_DIR", raising=False)

    derived = Settings(_env_file=None)
    assert derived.data_dir == custom_data_dir
    assert derived.state_file == custom_data_dir / "demo-state.json"
    assert derived.media_dir == custom_data_dir / "media"

    isolated_dir = tmp_path / "isolated"
    monkeypatch.setenv("TEST_DATA_DIR", str(isolated_dir))
    monkeypatch.setenv("STATE_FILE", "data/demo-state.json")
    monkeypatch.setenv("MEDIA_DIR", "data/media")
    isolated = Settings(_env_file=None)
    assert isolated.data_dir == isolated_dir
    assert isolated.state_file == isolated_dir / "demo-state.json"
    assert isolated.media_dir == isolated_dir / "media"


@pytest.mark.contract
def test_settings_rejects_non_loopback_hosts() -> None:
    for bad_host in ("0.0.0.0", "::", "192.168.1.25", "example.com"):
        with pytest.raises(ValidationError):
            Settings(_env_file=None, backend_host=bad_host)


@pytest.mark.contract
def test_create_app_without_args_reads_current_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_dir = tmp_path / "env_data"
    env_dir.mkdir(parents=True)
    monkeypatch.setenv("TEST_DATA_DIR", str(env_dir))
    monkeypatch.setenv("DEMO_MODE", "false")

    application = create_app()
    assert application.state.settings.data_dir == env_dir
    assert application.state.settings.state_file == env_dir / "demo-state.json"
    assert application.state.settings.media_dir == env_dir / "media"
    assert application.state.settings.demo_mode is False

    with TestClient(application) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "is_demo": False}


@pytest.mark.contract
def test_two_apps_have_isolated_settings_and_do_not_touch_real_data(
    tmp_path: Path,
) -> None:
    project_root = Path(__file__).resolve().parents[3]
    real_state = project_root / "data" / "demo-state.json"
    existed_before = real_state.exists()

    dir_one = tmp_path / "tenant_one"
    dir_two = tmp_path / "tenant_two"
    dir_one.mkdir(parents=True)
    dir_two.mkdir(parents=True)

    settings_one = Settings(
        _env_file=None,
        demo_mode=True,
        frontend_origin="http://127.0.0.1:5173",
        test_data_dir=dir_one,
    )
    settings_two = Settings(
        _env_file=None,
        demo_mode=False,
        frontend_origin="http://127.0.0.1:5180",
        test_data_dir=dir_two,
    )

    app_one = create_app(settings_one)
    app_two = create_app(settings_two)

    assert app_one.state.settings.state_file == dir_one / "demo-state.json"
    assert app_two.state.settings.state_file == dir_two / "demo-state.json"
    assert app_one.state.settings.media_dir != app_two.state.settings.media_dir

    with TestClient(app_one) as client_one, TestClient(app_two) as client_two:
        res_one = client_one.get("/api/v1/health")
        res_two = client_two.get("/api/v1/health")
        assert res_one.status_code == 200
        assert res_two.status_code == 200
        assert res_one.json() == {"status": "ok", "is_demo": True}
        assert res_two.json() == {"status": "ok", "is_demo": False}

        forbidden = client_two.post(
            "/api/v1/branches",
            headers={"Origin": "http://127.0.0.1:5173"},
            json={},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "ORIGIN_FORBIDDEN"

    assert real_state.exists() == existed_before
