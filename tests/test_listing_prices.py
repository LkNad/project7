import pytest

from backend.Listing import Listing


@pytest.mark.parametrize("raw", [None, "", 0, "0", "0,00", "нет данных"])
def test_missing_unit_price_is_calculated_after_parsing(raw):
    listing = Listing.from_row({
        "address": "Москва",
        "price": "8 000 000 ₽",
        "area": "42,5 м²",
        "price_per_m2": raw,
    })
    assert listing.price_per_m2 == 188235.29


@pytest.mark.parametrize("area", [None, 0, -1, "не указана"])
def test_unusable_area_does_not_produce_a_unit_price(area):
    listing = Listing(address="Москва", price=8_000_000, area=area)
    assert listing.price_per_m2 == 0


def test_explicit_unit_price_takes_priority_over_estimate():
    listing = Listing(
        address="Москва", price=8_000_000, area=40, price_per_m2="199 999,50"
    )
    assert listing.to_dict()["price_per_m2"] == 199999.50
