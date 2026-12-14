"""Fill missing Cian photos without inserting listings or touching price history."""
import argparse
from contextlib import closing
import re
import sqlite3
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from backend.cian import is_cian, photo_url
from backend.sources import PAGE, ensure_catalog
from cian_import import DB


def offer_id(url):
    parsed = urlsplit(url)
    if is_cian(parsed) and re.fullmatch(r"/(sale|rent)/flat/[0-9]+/?", parsed.path):
        return parsed.path.rstrip("/")
    return None


def detail_photo(html, target, final_url):
    if "captcha" in urlsplit(final_url).path:
        raise ValueError("Циан запросил проверку доступа. Сбор остановлен.")
    expected = offer_id(target)
    if not expected or offer_id(final_url) != expected:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("js-challenge-loader, form[action*=captcha]"):
        raise ValueError("Циан запросил проверку доступа. Сбор остановлен.")
    for node in soup.select('link[rel="canonical"], meta[property="og:url"]'):
        if offer_id(node.get("href") or node.get("content") or "") != expected:
            return ""
    image = soup.select_one('meta[property="og:image"], meta[property="og:image:secure_url"]')
    return photo_url(image.get("content", "")) if image else ""


def save_photo(conn, url, image):
    if not offer_id(url) or not photo_url(image):
        return 0
    with conn:
        changed = conn.execute("""UPDATE listings SET image_url=?
            WHERE url=? AND source=? AND COALESCE(image_url,'')=''
            AND (SELECT COUNT(*) FROM listings WHERE url=?)=1""", (image, url, PAGE, url))
        catalog = conn.execute("""UPDATE cian_catalog SET image_url=?
            WHERE url=? AND COALESCE(image_url,'')=''""", (image, url))
        return changed.rowcount + catalog.rowcount


def restore(conn, args):
    from playwright.sync_api import sync_playwright

    with conn:
        ensure_catalog(conn)
    rows = conn.execute("""SELECT url FROM listings WHERE source=? AND COALESCE(image_url,'')=''
        GROUP BY url HAVING count(*)=1 ORDER BY max(price) DESC""", (PAGE,)).fetchall()
    rows += conn.execute("SELECT url FROM cian_catalog WHERE COALESCE(image_url,'')=''").fetchall()
    targets = [url for (url,) in rows if offer_id(url) and
               (not args.ids or offer_id(url).split("/")[-1] in args.ids)][:args.limit]
    if not targets:
        print("Нет подходящих записей без фото.")
        return
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="msedge", headless=False)
        page = browser.new_page()
        total = 0
        for index, url in enumerate(targets, 1):
            print(f"{index}/{len(targets)} · {offer_id(url)}", flush=True)
            if index > 1:
                page.wait_for_timeout(5000)
            response = page.goto(url, wait_until="domcontentloaded", timeout=60000)
            if response and response.status in (404, 410):
                continue
            if not response or response.status >= 400:
                raise ValueError("Циан не вернул страницу объявления.")
            page.wait_for_timeout(2000)
            image = detail_photo(page.content(), url, page.url)
            if image:
                total += save_photo(conn, url, image)
                print(f"Добавлено фото: {total}", flush=True)
            else:
                print("Нет подтверждённой фотографии.")
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--ids", nargs="+", help="Номера объявлений Циана")
    args = parser.parse_args()
    if args.limit < 1 or not DB.is_file():
        parser.error("Нужна существующая база и положительный лимит.")
    try:
        from playwright.sync_api import Error
    except ImportError:
        parser.error("Установите Playwright для Edge.")
    try:
        with closing(sqlite3.connect(DB, timeout=15)) as conn:
            restore(conn, args)
    except (ValueError, sqlite3.Error, Error) as exc:
        parser.exit(1, f"Остановка: {exc}. Сохранённые фото остаются в базе.\n")
