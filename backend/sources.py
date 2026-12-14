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
from backend.queries import INSERT_LISTING, LISTING_COLUMNS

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
SOURCES = {"csv": ("import:csv", csv_rows), "cian": (PAGE, parse_page),
           "cian_rows": (PAGE, iter)}


def collect(inputs):
    offers = {}
    for name, payload in inputs:
        label, parse = SOURCES[name]
        accepted = 0
        for raw in parse(payload):
            if label == PAGE and raw.get("catalog"):
                offers[raw["url"]] = raw
                accepted += 1
                continue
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
    return list(offers.values())


def latest_ids(db):
    runs = trends(db, 10)
    if not runs:
        return set()
    batch = runs[0].get("batch")
    group = [r for r in runs if r.get("batch") == batch] if batch else runs[:1]
    return {i for run in group for i in run.get("listing_ids", [])}


def trends(db, limit=30):
    with closing(sqlite3.connect(db)) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='market_runs'").fetchone():
            return []
        rows = conn.execute("SELECT report FROM market_runs ORDER BY id DESC LIMIT ?", (limit,))
        return [json.loads(row[0]) for row in rows]


# Same order as Listing.to_db_tuple(), excluding the permanent local ID.
FIELDS = [field.strip() for field in LISTING_COLUMNS.split(",")][1:]
UPDATE = "UPDATE listings SET " + ", ".join(f"{field}=?" for field in FIELDS) + " WHERE id=?"


class SnapshotWriter(DataFetcher):
    """Apply one observed batch while keeping unrelated listings and IDs intact."""

    def merge(self, rows, batch=None, stats=None):
        catalog = [r for r in rows if r.get("catalog")]
        rows = [r for r in rows if not r.get("catalog")]
        self.initialize_database()
        with closing(sqlite3.connect(self.db_path, timeout=15)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            new_catalog = save_catalog(conn, catalog) if catalog else 0
            if stats is not None:
                stats.update(catalog=len(catalog), new_catalog=new_catalog, map_count=len(rows))
            if not rows:
                return len(catalog)
            existing = {listing_key(r): r for r in self._load_listings_from_connection(conn)}
            observations = []
            ids = []
            added = drops = 0
            for row in self._apply_geocoding_pipeline(rows, conn=conn, unique_by_listing=True):
                old = existing.get(listing_key(row))
                if old:
                    drops += row["price"] < old["price"]
                    row["created_at"] = old["created_at"]
                    for key in ("image_url", "description", "metro_station", "metro_time_min",
                                "floor", "total_floors"):
                        if row.get(key) in (None, ""):
                            row[key] = old.get(key)
                    if row.get("building_type") in ("", "Не указано"):
                        row["building_type"] = old.get("building_type")
                    if old.get("lat") and old.get("lon") and (
                        not row.get("lat") or row.get("geocode_source") == "deterministic-local"
                        or old.get("geocode_confidence", 0) > row.get("geocode_confidence", 0)
                    ):
                        for key in ("lat", "lon", "geocode_source", "geocode_status",
                                    "geocode_confidence", "map_point"):
                            row[key] = old[key]
                listing = Listing.from_raw(row)
                if old:
                    conn.execute(UPDATE, (*listing.to_db_tuple(), old["id"]))
                else:
                    conn.execute(INSERT_LISTING, listing.to_db_tuple())
                    added += 1
                ids.append(old["id"] if old else conn.execute("SELECT last_insert_rowid()").fetchone()[0])
                observations.append(listing.to_dict())
            captured = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._record_price_snapshots(conn, [dict(r, created_at=captured) for r in observations])
            self._rebuild_districts(conn)
            self._report(conn, captured, ids, added, drops, batch)
            return len(observations) + len(catalog)

    def _report(self, conn, captured, ids, added, drops, batch):
        conn.execute("CREATE TABLE IF NOT EXISTS market_runs "
                     "(id INTEGER PRIMARY KEY, report TEXT NOT NULL, prices TEXT NOT NULL)")
        listings = self._load_listings_from_connection(conn)
        groups = defaultdict(list)
        for row in listings:
            if row["price_per_m2"] > 0:
                groups[row["district"]].append(row["price_per_m2"])
        report = dict(
            utc=captured, count=len(listings), observed=len(ids), updated=len(ids)-added,
            listing_ids=ids, batch=batch,
            new=added, removed=0, drops=drops,
            median=median(x for values in groups.values() for x in values) if groups else 0,
            districts={k: dict(count=len(v), median=median(v)) for k, v in groups.items()},
        )
        # Keep the legacy NOT NULL column without copying the entire database per run.
        conn.execute("INSERT INTO market_runs(report, prices) VALUES (?, ?)",
                     (json.dumps(report, ensure_ascii=False), "{}"))


def publish(inputs, db, minimum=1, preview=False, batch=None, stats=None):
    rows = collect(inputs)
    writer = SnapshotWriter(source=PAGE, db_path=str(db),
                            config=AppConfig(remote_geocoding_enabled=False))
    if len(rows) < max(1, minimum):
        raise ValueError(f"Недостаточно объявлений ({len(rows)}). База не изменена.")
    if preview:
        return len(rows)
    return writer.merge(rows, batch=batch, stats=stats)


def ensure_catalog(conn):
    """Upgrade existing catalogs without losing listings."""
    conn.execute("""CREATE TABLE IF NOT EXISTS cian_catalog (
        url TEXT PRIMARY KEY, title TEXT, address TEXT, price INTEGER,
        unit TEXT, updated TEXT, image_url TEXT DEFAULT '')""")
    if "image_url" not in {col[1] for col in conn.execute("PRAGMA table_info(cian_catalog)")}:
        conn.execute("ALTER TABLE cian_catalog ADD COLUMN image_url TEXT DEFAULT ''")


def save_catalog(conn, rows):
    ensure_catalog(conn)
    new = 0
    for row in rows:
        new += not conn.execute("SELECT 1 FROM cian_catalog WHERE url=?", (row["url"],)).fetchone()
        conn.execute("""INSERT INTO cian_catalog (url,title,address,price,unit,updated,image_url) VALUES
            (:url, :title, :address, :price, :unit, CURRENT_TIMESTAMP, :image_url)
            ON CONFLICT(url) DO UPDATE SET title=excluded.title, address=excluded.address,
            price=excluded.price, unit=excluded.unit, updated=excluded.updated,
            image_url=COALESCE(NULLIF(excluded.image_url,''), cian_catalog.image_url)""",
            {"image_url": "", **row})
    return new


def catalog_rows(db):
    with closing(sqlite3.connect(db)) as conn:
        conn.row_factory = sqlite3.Row
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cian_catalog'").fetchone():
            return []
        return conn.execute("SELECT * FROM cian_catalog ORDER BY updated DESC, rowid DESC").fetchall()
