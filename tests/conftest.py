import pytest

from src.bootstrap import ensure_fleet_db
from src.db import FLEET_DB_ENV
from src.pg import APP_ENV, LARGE_ENV, REPORTS_ENV


@pytest.fixture(scope="session", autouse=True)
def fleet_db(tmp_path_factory):
    # Point every test at a temp fleet.
    path = tmp_path_factory.mktemp("fleet") / "fleet.db"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(FLEET_DB_ENV, str(path))
        ensure_fleet_db(path)
        yield path


@pytest.fixture(autouse=True)
def no_app_database_url(monkeypatch):
    # Hide app URLs: tests stay on SQLite.
    monkeypatch.delenv(APP_ENV, raising=False)
    monkeypatch.delenv(LARGE_ENV, raising=False)
    monkeypatch.delenv(REPORTS_ENV, raising=False)
