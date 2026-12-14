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
    "captcha", HTML.replace("/sale/", "/rent/"), HTML.replace("GeoLabel", "missing"),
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
    from frontend.filters import build_listing_detail_context
    with closing(sqlite3.connect(db)) as conn:
        listing_id = conn.execute("SELECT id FROM listings").fetchone()[0]
    detail = build_listing_detail_context(listing_id, db_path=str(db))
    assert detail["price_history_summary"]["delta"] == 105000
    assert client.get(f"/listing/{listing_id}").status_code == 200
    assert "13230000" in client.get("/api/listings").get_data(as_text=True)


def test_snapshot_guards(tmp_path):
    from cian_import import refresh

    db = tmp_path / "cian.db"
    two = HTML + HTML.replace("123456789", "123456790").replace("14к4", "14к5")
    assert refresh([two], db) == 2
    before = db.read_bytes()
    with pytest.raises(ValueError, match="Недостаточно"):
        refresh([HTML], db, minimum=3)
    assert db.read_bytes() == before
    assert refresh([HTML], db) == 1


def test_challenge_is_not_a_listing():
    with pytest.raises(ValueError, match="проверку"):
        parse_page("<js-challenge-loader></js-challenge-loader>" + HTML)


def test_online_request(monkeypatch):
    import cian_import

    def fake_get(url, **kwargs):
        assert url == "https://www.cian.ru/kupit-kvartiru/"
        assert not kwargs["allow_redirects"] and kwargs["timeout"]
        return type("Response", (), dict(status_code=200, content=HTML.encode(),
                                         headers={"Content-Type": "text/html"}))()

    monkeypatch.setattr(cian_import.requests, "get", fake_get)
    assert parse_page(cian_import.download())[0]["area"] == 52.5


def test_grouped_geo_and_price_info():
    import re
    page = re.sub(r'<a data-name="GeoLabel">.*?</a>', "", HTML)
    page = page.replace("</article>", '<div data-name="Geo">Москва, р-н Северный, Дом 1</div></article>')
    page = page.replace('data-mark="MainPrice"', 'data-name="PriceInfo"')
    assert parse_page(page)[0]["district"] == "Северный"


def test_reject_scheduled_live_requests(monkeypatch):
    import cian_import
    monkeypatch.setattr("sys.argv", ["cian_import.py", "--online", "--repeat-minutes", "10"])
    with pytest.raises(SystemExit) as exc:
        cian_import.main()
    assert exc.value.code == 2


def test_rendered_metro_labels():
    html = HTML.replace('data-name="UndergroundLabel">Физтех', 'data-name="GeoLabel">м. Физтех')
    html = html.replace("8 мин. пешком", "7 минут пешком").replace(
        "м. Физтех</span>", 'м. Физтех</span><a data-name="GeoLabel">14к4</a>')
    row, = parse_page(html)
    assert (row["metro_station"], row["metro_time_min"]) == ("Физтех", 7)


PHOTO = "https://images.cdn-cian.ru/images/kvartira-moskva-1234567-1.jpg"


def test_photo_source_and_update(tmp_path):
    import sqlite3
    from contextlib import closing
    from cian_import import refresh

    db = tmp_path / "offers.db"
    card = HTML.replace("Пример", f'<img src="placeholder.svg" data-src="{PHOTO}">')
    second = card.replace("123456789", "123456790").replace("1234567-1", "2345678-1")
    assert [row["image_url"] for row in parse_page(card + second)] == [PHOTO, PHOTO.replace("1234567", "2345678")]
    assert not parse_page(card.replace("cdn-cian.ru", "cdn-cian.ru.example.org"))[0]["image_url"]
    assert refresh([card], db) == 1
    updated = PHOTO.replace("-1.jpg", "-2.jpg")
    refresh([card.replace(PHOTO, updated)], db)
    refresh([HTML], db)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT image_url FROM listings").fetchall() == [(updated,)]


def test_catalog_migration_and_backfill(tmp_path):
    import sqlite3
    from contextlib import closing
    from cian_import import refresh
    from backend.sources import catalog_rows
    from refresh_photos import save_photo, detail_photo

    db = tmp_path / "catalog.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("""CREATE TABLE cian_catalog (url TEXT PRIMARY KEY, title TEXT,
                     address TEXT, price INTEGER, unit TEXT, updated TEXT)""")
        conn.execute("INSERT INTO cian_catalog VALUES ('old','Студия','Москва',34000,'₽/мес.',CURRENT_TIMESTAMP)")
    tile = HTML.replace("/sale/", "/rent/").replace("000 ₽", "000 ₽/сут.")
    refresh([tile.replace("Пример", f'<img srcset="{PHOTO} 1x">'), HTML], db)
    refresh([tile], db)
    assert {row["image_url"] for row in catalog_rows(db)} == {"", PHOTO}
    target = parse_page(HTML)[0]["url"]
    meta = f'<meta property="og:image" content="{PHOTO}">'
    assert detail_photo(meta, target, target) == PHOTO
    assert not detail_photo(meta, target, target.replace("123456789", "42"))
    with closing(sqlite3.connect(db)) as conn:
        assert save_photo(conn, target, PHOTO) == 1
        assert save_photo(conn, target, PHOTO) == 0
        assert conn.execute("SELECT price,image_url FROM listings").fetchone() == (13125000, PHOTO)
    from main.app import create_app
    app = create_app({"TESTING": True, "DB_PATH": str(db), "AUTO_BOOTSTRAP_RUNTIME_DATASET": False})
    for path in ("/", "/catalog", "/listing/1"):
        assert PHOTO in app.test_client().get(path).get_data(as_text=True)
