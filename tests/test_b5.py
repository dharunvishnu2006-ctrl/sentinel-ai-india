"""B5 tests that need no PostgreSQL server."""

import socket
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from src import pg, reports_data
from src.db import ROOT
from src.pg import APP_ENV, REPORTS_ENV
from src.reports_data import ReplicaUnavailable, open_reports, percent

PAGE = str(ROOT / "views" / "reports.py")


def _dead_url() -> str:
    # Reserve a port, then free it.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"{pg.PG_DRIVER}://nobody@127.0.0.1:{port}/reports"


def _page_error() -> str:
    at = AppTest.from_file(PAGE, default_timeout=60)
    at.run()
    assert not at.exception
    assert not at.dataframe
    assert len(at.error) == 1
    return at.error[0].value


def test_reports_page_says_replica_not_set():
    message = _page_error()
    assert f"{REPORTS_ENV} is not set" in message
    assert "primary was not used" in message


def test_reports_page_says_replica_down(monkeypatch):
    monkeypatch.setenv(REPORTS_ENV, _dead_url())
    message = _page_error()
    assert "down or unreachable" in message
    # No host, user or URL on the page.
    assert "127.0.0.1" not in message and "nobody" not in message


def test_reports_never_open_primary(monkeypatch):
    # A primary is set; the replica is down.
    monkeypatch.setenv(APP_ENV, f"{pg.PG_DRIVER}://app@127.0.0.1/primary")
    dead = _dead_url()
    monkeypatch.setenv(REPORTS_ENV, dead)
    opened = []
    real = pg.make_pg_engine

    def spy(url, *args, **kwargs):
        opened.append(url)
        return real(url, *args, **kwargs)

    with (
        patch("src.pg.make_pg_engine", spy),
        patch("src.pg.env_engine", side_effect=AssertionError("primary")),
        pytest.raises(ReplicaUnavailable),
    ):
        open_reports()
    assert opened == [dead]
    assert not hasattr(reports_data, "APP_ENV")


def test_percent_of_nothing_is_zero():
    assert percent(0, 0) == 0.0
    assert percent(1, 8) == 12.5
