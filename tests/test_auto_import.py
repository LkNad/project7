from pathlib import Path
from types import SimpleNamespace

import pytest

import cian_import as importer
from backend.sources import PAGE, latest_ids, trends
from frontend.filters import build_page_context


HTML = (Path(__file__).parent / "fixtures" / "cian.html").read_text(encoding="utf-8")


class FakePage:
    first = property(lambda self: self)

    def goto(self, url, **kwargs):
        self.url = url

    def get_by_role(self, *args, **kwargs):
        return self

    def count(self):
        return 1

    def get_attribute(self, attr):
        return "/cat.php?p=2&deal_type=sale"


def test_auto_batch_and_filter(tmp_path, monkeypatch):
    db = tmp_path / "offers.db"
    importer.refresh([HTML.replace("123456789", "123456780")], db)
    monkeypatch.setattr(importer.time, "sleep", lambda _: None)
    other = HTML.replace("123456789", "123456790").replace("14к4", "14к5")
    monkeypatch.setattr(importer, "capture", lambda p: HTML if p.url == PAGE else HTML + other)
    args = SimpleNamespace(auto=3, start_url=PAGE, preview=False)
    importer.auto_import(FakePage(), args, db)
    assert len(trends(db)) == 3
    assert latest_ids(db) == {2, 3}
    context = build_page_context({"feed": "latest"}, db_path=str(db))
    assert {r["id"] for r in context["listings"]} == {2, 3}
    assert build_page_context({"feed": "cian"}, db_path=str(db))["results_count"] == 3


def test_partial_stop_retains_first_page(tmp_path, monkeypatch):
    db = tmp_path / "offers.db"
    monkeypatch.setattr(importer.time, "sleep", lambda _: None)
    monkeypatch.setattr(importer, "capture", lambda p: HTML if p.url == PAGE else "captcha")
    args = SimpleNamespace(auto=2, start_url=PAGE, preview=False)
    with pytest.raises(ValueError):
        importer.auto_import(FakePage(), args, db)
    assert latest_ids(db) == {1}


@pytest.mark.parametrize("url", ["http://www.cian.ru/kupit-kvartiru/",
                                 "https://www.cian.ru.example.org/cat.php",
                                 "https://www.cian.ru/authenticate/"])
def test_only_cian_search(url):
    with pytest.raises(ValueError):
        importer.search_url(url)


MOSCOW = "https://www.cian.ru/cat.php/?deal_type=sale&engine_version=2&foot_min=45&metro%5B0%5D=45&metro%5B1%5D=445&offer_type=flat&only_foot=2&region=1&source=search_string"
RENT = "https://kaliningrad.cian.ru/cat.php?deal_type=rent&engine_version=2&min_beds=2&offer_type=flat&region=4778&type=2&source=search_string"


def test_filtered_search_urls():
    for url in (MOSCOW, RENT, "https://spb.cian.ru/snyat-kvartiru/"):
        assert importer.search_url(url.replace("&", r"\&")) == url


def test_rental_catalog(tmp_path):
    from backend.sources import catalog_rows
    from main.app import create_app

    db = tmp_path / "markets.db"
    tile = """<a href="/rent/flat/121/"><span>Студия, 30 м²</span>
        <span class="address">Калининград, улица Мира, 2</span>
        <span>3 500 ₽ за сутки</span></a>"""
    row, = importer.parse_page(tile, RENT)
    assert row["url"] == "https://kaliningrad.cian.ru/rent/flat/121/"
    assert row["unit"] == "₽/сутки" and row["price"] == 3500
    monthly = HTML.replace("/sale/", "/rent/").replace("000 ₽", "000 ₽/мес.")
    other = HTML.replace("Москва", "Омск").replace("123456789", "111111111")
    assert importer.refresh([HTML, monthly, other], db) == 3
    importer.publish([("cian_rows", [row])], db, preview=True)
    assert len(catalog_rows(db)) == 2
    for price in (3500, 3600):
        importer.publish([("cian_rows", [dict(row, price=price)])], db)
    assert len(catalog_rows(db)) == 3
    assert trends(db)[0]["count"] == 1
    app = create_app({"TESTING": True, "DB_PATH": str(db), "AUTO_BOOTSTRAP_RUNTIME_DATASET": False})
    html = app.test_client().get("/catalog?address=калининград").get_data(as_text=True)
    assert "3 600 ₽/сутки" in html and "Омск" not in html
    cheap = app.test_client().get("/catalog?max=3600&order=asc").get_data(as_text=True)
    assert "3 600 ₽/сутки" in cheap and "Омск" not in cheap


def test_button_without_navigation(monkeypatch):
    class ButtonPage(FakePage):
        def get_attribute(self, attr):
            return None

        def is_enabled(self):
            return True

        def locator(self, selector):
            return self

        def evaluate_all(self, script):
            return ["/rent/flat/121/"]

        def click(self, **kwargs):
            self.clicked = True

        def wait_for_function(self, script, arg, **kwargs):
            assert self.clicked and arg[1] == ["/rent/flat/121/"]

    monkeypatch.setattr(importer.time, "sleep", lambda _: None)
    assert importer.next_page(ButtonPage()) == ""


def test_horizontal_daily_rent():
    html = """
    <a href="/rent/flat/favorites/">Избранное</a>
    <div data-name="OfferCardHorizontal" data-testid="OfferCard">
      <a href="/rent/flat/123/?min_beds=2"></a>
      <h3>Уютная квартира</h3>
      <div data-name="Features">2-комн. квартира • 40,5 м² • 2/8 этаж</div>
      <span data-name="Address">Калининград, Воздушный переулок, 1</span>
      <span data-testid="price">от 2 500 ₽/сут.</span>
      <div data-name="Description">Залог 5 000 ₽</div>
    </div>"""
    row, = importer.parse_page(html, RENT)
    assert row["address"] == "Калининград, Воздушный переулок, 1"
    assert (row["price"], row["unit"], row["area"], row["rooms"]) == (2500, "₽/сутки", 40.5, 2)


def test_repeated_pass_updates_same_listing(tmp_path, monkeypatch):
    db = tmp_path / "offers.db"
    pytest.importorskip("playwright.sync_api")
    args = SimpleNamespace(auto=None, start_url=PAGE, preview=False, continuous=True)
    pages = iter([HTML, HTML.replace("125", "230")])
    monkeypatch.setattr(importer, "capture", lambda page: next(pages))
    monkeypatch.setattr(importer, "next_page", lambda page, number: None)

    class ScheduledPage(FakePage):
        elapsed = 0

        def is_closed(self):
            return self.elapsed > 1800000

        def wait_for_timeout(self, ms):
            self.elapsed += ms

    importer.run_cycles(ScheduledPage(), args, db)
    latest, first = trends(db)
    assert latest["batch"] != first["batch"]
    assert latest["count"] == latest["updated"] == first["new"] == 1


def test_number_then_next_button(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setattr(importer.time, "sleep", lambda _: None)
    with playwright.sync_playwright() as runtime:
        try:
            browser = runtime.chromium.launch(channel="msedge")
        except playwright.Error:
            pytest.skip("Edge unavailable")
        page = browser.new_page()
        page.set_content("""
            <base href="https://kaliningrad.cian.ru/">
            <a href="/rent/flat/5/">Offer</a>
            <div data-name="Pagination">
                <button aria-current="page">5</button>
                <button onclick="advance(6)">6</button>
                <button onclick="advance(7)">Дальше</button>
            </div>
            <script>
                function advance(n) {
                    document.querySelector('a').href = '/rent/flat/' + n + '/';
                    document.querySelector('[aria-current]').textContent = n;
                }
            </script>
        """)
        for number in (5, 6):
            assert importer.next_page(page, number) == ""
            assert page.locator("a").get_attribute("href") == f"/rent/flat/{number + 1}/"
        browser.close()
