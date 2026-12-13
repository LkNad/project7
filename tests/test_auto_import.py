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
