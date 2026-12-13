from datetime import datetime, timezone

from backend.Listing import Listing


def test_new_listing_uses_utc_with_second_precision():
    before = datetime.now(timezone.utc).replace(microsecond=0)
    listing = Listing(address="Москва", price=8_000_000)
    after = datetime.now(timezone.utc)

    timestamp = datetime.fromisoformat(listing.created_at)
    assert timestamp.tzinfo is None
    assert listing.created_at == timestamp.isoformat(timespec="seconds")
    assert before <= timestamp.replace(tzinfo=timezone.utc) <= after


def test_import_preserves_original_timestamp():
    original = "2024-02-29T23:59:59"
    listing = Listing(address="Москва", price=8_000_000, created_at=original)
    assert listing.created_at == original
