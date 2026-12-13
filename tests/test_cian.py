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
