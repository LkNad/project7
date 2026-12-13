"""Stable identities for price observations, independent of price and row ID."""
from urllib.parse import urlsplit


def listing_key(item):
    try:
        url = urlsplit(item.get("url") or item.get("source_url") or "")
        if url.scheme in ("https", "http") and url.hostname:
            host = url.hostname.lower().removeprefix("www.")
            path = url.path.rstrip("/")
            if host == "cian.ru" and path.startswith("/sale/flat/"):
                # The bundled CSV reuses some Cian URLs for different addresses.
                address = " ".join(str(item.get("address") or "").lower().split())
                return host + path + "|" + address
            return host + path + ("?" + url.query if url.query else "")
    except ValueError:
        pass
    return "|".join(" ".join(str(item.get(k) or "").lower().split())
                    for k in ("address", "district", "rooms", "area", "floor"))
