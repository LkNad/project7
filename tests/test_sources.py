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
        publish([("csv", csv)], db, replace=True)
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
    assert publish([("csv", source)], tmp_path / "sample.db", preview=True) == 159
