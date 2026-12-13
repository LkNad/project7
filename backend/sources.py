"""Adapters return Listing-compatible dictionaries; snapshot writes are shared."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from math import isfinite
import sqlite3
from statistics import median
from urllib.parse import urlsplit

from backend.cian import BASE, parse_page
from backend.config import AppConfig
from backend.DataFetcher import DataFetcher
from backend.dataset_tools import normalize_row, read_csv_rows
from backend.identity import listing_key
from backend.Listing import Listing

PAGE = BASE + "/kupit-kvartiru/"


def csv_rows(path):
    for i, record in enumerate(read_csv_rows(path)):
        row = normalize_row(record, i)
        row["address"] = row.pop("addres")
        row["metro_time_min"] = row.pop("metro_time_minutes")
        row["url"] = row.pop("source_url")
        row.pop("id")
        if row["deal_type"].lower() in {
            "", "sale", "primary", "resale", "продажа", "свободная продажа",
            "первичная продажа", "долевое участие (214-фз)",
        }:
            yield row


# Adapter identifier -> (persistent source label, parser for one input).
SOURCES = {"csv": ("import:csv", csv_rows), "cian": (PAGE, parse_page)}


def collect(inputs):
    offers = {}
    labels = set()
    for name, payload in inputs:
        label, parse = SOURCES[name]
        labels.add(label)
        accepted = 0
        for raw in parse(payload):
            if not raw.get("address") or not raw.get("district"):
                continue
            url = urlsplit(raw.get("url", ""))
            if not url.hostname or url.scheme not in ("https", "http"):
                continue
            row = Listing.from_raw(dict(raw, source=label)).to_dict()
            if not row["address"] or not row["district"] or not all(
                isfinite(row[k]) and row[k] > 0 for k in ("price", "area")
            ):
                continue
            row["address"] = DataFetcher.normalize_address(row["address"])
            offers[listing_key(row)] = row
            accepted += 1
        if not accepted:
            raise ValueError(f"{name}: нет подходящих объявлений")
    return labels, list(offers.values())


def trends(db, limit=30):
    with closing(sqlite3.connect(db)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_runs'").fetchone():
            return []
        rows = conn.execute("SELECT report FROM market_runs ORDER BY id DESC LIMIT ?", (limit,))
        return [json.loads(row[0]) for row in rows]


class SnapshotWriter(DataFetcher):
    """Record summary and observations in the same transaction as the listings."""

    def _record_price_snapshots(self, conn, listings):
        captured = datetime.now(timezone.utc).isoformat(timespec="seconds")
        super()._record_price_snapshots(conn, [dict(r, created_at=captured) for r in listings])
        conn.execute("CREATE TABLE IF NOT EXISTS market_runs "
                     "(id INTEGER PRIMARY KEY, report TEXT NOT NULL, prices TEXT NOT NULL)")
        previous = conn.execute("SELECT prices FROM market_runs ORDER BY id DESC LIMIT 1").fetchone()
        old = json.loads(previous[0]) if previous else {}
        prices = {listing_key(r): r["price"] for r in listings}
        groups = defaultdict(list)
        for row in listings:
            groups[row["district"]].append(row["price_per_m2"])
        report = dict(
            utc=captured,
            count=len(prices), new=len(prices.keys() - old.keys()),
            removed=len(old.keys() - prices.keys()),
            drops=sum(prices[k] < old[k] for k in prices.keys() & old.keys()),
            median=median(r["price_per_m2"] for r in listings),
            districts={k: dict(count=len(v), median=median(v)) for k, v in groups.items()},
        )
        conn.execute("INSERT INTO market_runs(report, prices) VALUES (?, ?)",
                     (json.dumps(report, ensure_ascii=False), json.dumps(prices)))


def publish(inputs, db, minimum=1, replace=False, preview=False):
    labels, offers = collect(inputs)
    writer = SnapshotWriter(source=PAGE, db_path=str(db),
                            config=AppConfig(remote_geocoding_enabled=False))
    rows = list({(writer.normalize_address(r["address"]), r["price"], r["rooms"],
                  writer.normalize_district(r["district"])): r for r in offers}.values())
    if len(rows) < max(1, minimum):
        raise ValueError(f"Недостаточно объявлений ({len(rows)}). База не изменена.")
    if preview:
        return len(rows)
    if db.exists() and db.stat().st_size:
        with closing(sqlite3.connect(db)) as conn:
            counts = dict(conn.execute("SELECT source, COUNT(*) FROM listings GROUP BY source"))
        if counts.keys() - labels:
            raise ValueError("В базе есть данные другого источника. Укажите все источники или новый файл.")
        old = sum(counts.values())
        if old > len(rows) and not replace:
            raise ValueError(f"Новый снимок меньше прежнего ({len(rows)} < {old}). "
                             "Проверьте входные файлы или укажите --allow-smaller.")
    return len(writer.refresh_database(listings=rows, reset=False))
