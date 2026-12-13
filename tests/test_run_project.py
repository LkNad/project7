import sqlite3
import sys
from contextlib import closing

import pytest
from flask import Flask

import run_project


@pytest.mark.parametrize("skip_bootstrap", [False, True])
def test_cli_respects_bootstrap_mode(tmp_path, monkeypatch, skip_bootstrap):
    db_path = tmp_path / "listings.db"
    args = ["run_project.py", "--db-path", str(db_path), "--source", "test://default"]
    if skip_bootstrap:
        args.append("--skip-bootstrap")

    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setenv("MEPHI_REMOTE_GEOCODING", "0")
    monkeypatch.setenv("MEPHI_TESTING", "0")
    monkeypatch.setenv("MEPHI_SKIP_EAGER_APP", "0")
    started = []
    monkeypatch.setattr(Flask, "run", lambda app, **kwargs: started.append(app))

    run_project.main()

    (app,) = started
    assert app.config["DB_PATH"] == str(db_path)
    assert app.config["AUTO_BOOTSTRAP_RUNTIME_DATASET"] is False
    assert app.test_client().get("/").status_code == 200
    with closing(sqlite3.connect(db_path)) as connection:
        count = connection.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
    if skip_bootstrap:
        assert count == 0
    else:
        assert count > 0
