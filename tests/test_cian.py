from pathlib import Path

import pytest

from backend.cian import parse_page

FIXTURE = Path(__file__).parent / "fixtures" / "cian.html"
HTML = FIXTURE.read_text(encoding="utf-8")


def test_sale_card():
    row, = parse_page(HTML + HTML)
    assert row["url"] == "https://www.cian.ru/sale/flat/123456789/"
    assert (row["price"], row["area"], row["rooms"]) == (13125000, 52.5, 2)
    assert (row["district"], row["metro_time_min"], row["floor"]) == ("Северный", 8, 4)


def test_studio_and_bus():
    row, = parse_page(HTML.replace("2-комн. квартира", "Студия").replace("пешком", "на транспорте"))
    assert row["rooms"] == 0 and row["metro_time_min"] is None


@pytest.mark.parametrize("bad", [
    "captcha", HTML.replace("/sale/", "/rent/"), HTML.replace("Москва", "Омск"),
    HTML.replace("MainPrice", "old"), HTML.replace("/sale/", "https://example.org/sale/"),
])
def test_bad_page(bad):
    with pytest.raises(ValueError):
        parse_page(bad)


def test_refresh_and_serve(tmp_path):
    import sqlite3
    from contextlib import closing

    from cian_import import refresh
    from main.app import create_app

    db = tmp_path / "cian.db"
    assert refresh([HTML, HTML], db) == 1
    assert refresh([HTML.replace("125", "230")], db) == 1
    with pytest.raises(ValueError):
        refresh([HTML, "captcha"], db)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT price, price_per_m2 FROM listings").fetchall() == [(13230000, 252000)]
    app = create_app({"TESTING": True, "DB_PATH": str(db), "AUTO_BOOTSTRAP_RUNTIME_DATASET": False})
    client = app.test_client()
    assert "Долгопрудная" in client.get("/").get_data(as_text=True)
    assert client.get("/map").status_code == 200
    assert "13230000" in client.get("/api/listings").get_data(as_text=True)
