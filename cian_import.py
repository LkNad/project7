"""Refresh a dedicated CityPriceMap snapshot from Cian search results."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3

import requests

from backend.cian import BASE, parse_page
from backend.config import AppConfig
from backend.DataFetcher import DataFetcher

DB = Path(__file__).resolve().with_name("cian.db")
PAGE = BASE + "/kupit-kvartiru/"


def download():
    response = requests.get(PAGE, headers={"User-Agent": "CityPriceMap/1.0"},
                            timeout=(5, 15), allow_redirects=False)
    if response.status_code != 200 or "text/html" not in response.headers.get("Content-Type", ""):
        raise ValueError(f"Циан не вернул HTML выдачи (HTTP {response.status_code}).")
    return response.content.decode("utf-8-sig")


def refresh(pages, db=DB, minimum=1, replace=False):
    offers = {}
    for page in pages:
        for row in parse_page(page):
            offers[row["url"]] = row
    # Match the importer's address-based duplicate key before applying safety limits.
    fetcher = DataFetcher(source=PAGE, db_path=str(db),
                          config=AppConfig(remote_geocoding_enabled=False))
    rows = list({(fetcher.normalize_address(r["address"]), r["price"], r["rooms"],
                  fetcher.normalize_district(r["district"])): r for r in offers.values()}.values())
    if len(rows) < max(1, minimum):
        raise ValueError(f"Недостаточно объявлений ({len(rows)}). База не изменена.")
    if db.exists() and db.stat().st_size:
        with closing(sqlite3.connect(db)) as conn:
            old, foreign = conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN source IS NOT ? THEN 1 END) FROM listings",
                (PAGE,),
            ).fetchone()
        if foreign:
            raise ValueError("В базе есть данные другого источника. Выберите новый файл.")
        if old > len(rows) and not replace:
            raise ValueError(f"Новый снимок меньше прежнего ({len(rows)} < {old}). "
                             "Проверьте входные файлы или укажите --allow-smaller.")
    return len(fetcher.refresh_database(listings=rows, reset=False))


def main():
    parser = argparse.ArgumentParser(description="Снимок продажи квартир Москвы для CityPriceMap")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--html", nargs="+", type=Path, help="Сохранённые страницы UTF-8")
    source.add_argument("--online", action="store_true", help=f"Один запрос к {PAGE}")
    parser.add_argument("--db-path", type=Path, default=DB, help="Отдельный файл SQLite")
    parser.add_argument("--minimum", type=int, default=1, help="Минимум объектов для обновления")
    parser.add_argument("--allow-smaller", action="store_true", help="Разрешить меньший снимок")
    args = parser.parse_args()
    db = args.db_path.resolve()
    try:
        pages = [download()] if args.online else (p.read_text(encoding="utf-8-sig") for p in args.html)
        count = refresh(pages, db, args.minimum, args.allow_smaller)
    except (ValueError, OSError, sqlite3.Error, requests.RequestException) as exc:
        parser.exit(1, f"Ошибка импорта: {exc}\n")
    print(f"Загружено объектов: {count}. База: {db}")
    print(f'python run_project.py --skip-bootstrap --db-path "{db}"')


if __name__ == "__main__":
    main()
