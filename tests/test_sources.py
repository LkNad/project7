from pathlib import Path

import pytest

from backend.sources import publish, trends
from main.app import create_app

HTML = (Path(__file__).parent / "fixtures" / "cian.html").read_text(encoding="utf-8")


def test_combined_snapshot(tmp_path):
    csv = tmp_path / "offers.csv"
    csv.write_text("address,district,price,area,rooms,url\n"
                   "Москва улица 1,Арбат,12000000,40,1,https://example.org/1\n",
                   encoding="utf-8")
    db = tmp_path / "mix.db"
    sources = [("csv", csv), ("cian", HTML)]
    assert publish(sources, db, preview=True) == 2
    assert not db.exists()
    assert publish(sources, db) == 2
    with pytest.raises(ValueError):
        publish([("csv", csv), ("cian", "captcha")], db)
    assert len(trends(db)) == 1
    assert publish([("csv", csv), ("cian", HTML.replace("125", "020"))], db) == 2
    current, first = trends(db)
    assert current["drops"] == 1 and current["new"] == 0
    assert first["median"] == 275000
    assert current["districts"]["Северный"]["median"] == 248000
    app = create_app({"TESTING": True, "DB_PATH": str(db), "AUTO_BOOTSTRAP_RUNTIME_DATASET": False})
    response = app.test_client().get("/data-quality")
    assert "Снижение цены у 1" in response.get_data(as_text=True)


def test_reference_csv_preserves_distinct_addresses(tmp_path):
    source = Path(__file__).parents[1] / "sample_data" / "city_price_map_requests.csv"
    assert publish([("csv", source)], tmp_path / "sample.db", preview=True) == 160


def test_partial_import_keeps_ids_history_and_survives_startup(tmp_path):
    import sqlite3
    from contextlib import closing
    from backend.DataFetcher import DataFetcher
    from backend.config import DEFAULT_RUNTIME_SOURCE

    db = tmp_path / "collection.db"
    second = HTML.replace("123456789", "123456790").replace("14к4", "14к5")
    publish([("cian", HTML)], db)
    publish([("cian", second)], db)
    changed = HTML.replace("125", "020").replace("8 мин. пешком", "")
    publish([("cian", changed)], db)
    DataFetcher(db_path=str(db)).ensure_runtime_database(source=str(DEFAULT_RUNTIME_SOURCE))
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT id,price,metro_time_min FROM listings ORDER BY id").fetchall() == [
            (1, 13020000, 8), (2, 13125000, 8)]
        assert conn.execute("SELECT COUNT(*) FROM listing_price_snapshots").fetchone()[0] == 3
    report = trends(db)[0]
    assert (report["new"], report["updated"], report["count"], report["drops"]) == (0, 1, 2, 1)


def test_failed_report_rolls_back_batch(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from backend.sources import SnapshotWriter

    def fail(*args):
        raise RuntimeError("interrupted")

    db = tmp_path / "collection.db"
    publish([("cian", HTML)], db)
    monkeypatch.setattr(SnapshotWriter, "_report", fail)
    with pytest.raises(RuntimeError):
        publish([("cian", HTML.replace("125", "020"))], db)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT price FROM listings").fetchone()[0] == 13125000
        assert conn.execute("SELECT COUNT(*) FROM listing_price_snapshots").fetchone()[0] == 1


def test_separate_offers_in_one_building(tmp_path):
    from frontend.filters import load_data_from_db

    db = tmp_path / "offers.db"
    other = HTML.replace("123456789", "123456790").replace("52,5", "55,5")
    assert publish([("cian", HTML + other)], db) == 2
    rows, error = load_data_from_db(str(db))
    assert not error and len(rows) == 2
