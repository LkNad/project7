"""Accumulate CityPriceMap listings from Cian and local feeds."""
import argparse
from uuid import uuid4
import os
import time
from urllib.parse import urljoin, urlsplit
from pathlib import Path
import sqlite3

import requests

from backend.cian import BASE, CARD, parse_page
from backend.config import resolve_path
from backend.sources import PAGE, publish, trends

DB = resolve_path(os.getenv("MEPHI_DB_PATH"))


def download():
    response = requests.get(PAGE, headers={"User-Agent": "CityPriceMap/1.0"},
                            timeout=(5, 15), allow_redirects=False)
    if response.status_code != 200 or "text/html" not in response.headers.get("Content-Type", ""):
        raise ValueError(f"Циан не вернул HTML выдачи (HTTP {response.status_code}).")
    return response.content.decode("utf-8-sig")


def capture(page):
    """Wait for rendered offers, then collect lazy-loaded cards in bounded steps."""
    from playwright.sync_api import TimeoutError as BrowserTimeout

    if not page.url.startswith(BASE + "/"):
        raise ValueError("Нужна страница www.cian.ru.")
    challenge = "js-challenge-loader, form[action*=captcha]"
    try:
        page.locator(CARD).first.wait_for(state="attached", timeout=20000)
    except BrowserTimeout as exc:
        if page.locator(challenge).count() or "captcha" in page.url:
            raise ValueError("Циан запросил проверку доступа. Импорт остановлен.") from exc
        raise ValueError("За 20 секунд карточки не появились. Проверьте выдачу в ручном режиме.") from exc
    for _ in range(6):
        if page.locator(challenge).count():
            raise ValueError("Циан запросил проверку доступа. Импорт остановлен.")
        cards = page.locator(CARD)
        count = cards.count()
        if not count:
            break
        cards.last.scroll_into_view_if_needed(timeout=3000)
        try:
            cards.nth(count).wait_for(state="attached", timeout=1200)
        except BrowserTimeout:
            break
    if not page.url.startswith(BASE + "/"):
        raise ValueError("Страница изменилась во время загрузки.")
    html = page.content()
    rows = parse_page(html)
    print(f"Распознано: {len(rows)}. Пример: {rows[0]['title']}, {rows[0]['price']:,} ₽")
    return html


def search_url(url):
    parsed = urlsplit(url)
    if not (parsed.scheme == "https" and parsed.netloc == "www.cian.ru" and
            (parsed.path.startswith("/kupit-") or parsed.path == "/cat.php")):
        raise ValueError("Нужна HTTPS-ссылка на выдачу продажи квартир www.cian.ru.")
    return url


def auto_import(page, args, db):
    batch = uuid4().hex
    target = search_url(args.start_url)
    visited, seen = set(), set()
    processed = added = 0
    for number in range(1, args.auto + 1):
        if target in visited:
            print("Остановка: ссылка на страницу повторилась.")
            break
        visited.add(target)
        print(f"Страница {number}/{args.auto} · загружаю выдачу…", flush=True)
        response = page.goto(target, wait_until="domcontentloaded", timeout=45000)
        if response and response.status >= 400:
            raise ValueError(f"Циан вернул HTTP {response.status}. Повторных запросов не будет.")
        html = capture(page)
        rows = [r for r in parse_page(html) if r["url"] not in seen]
        if not rows:
            print("Остановка: все карточки уже встречались в этом запуске.")
            break
        count = publish([("cian_rows", rows)], db, preview=args.preview, batch=batch)
        processed += count
        seen.update(r["url"] for r in rows)
        if not args.preview:
            report = trends(db, 1)[0]
            added += report["new"]
            print(f"Сохранено · новых {report['new']} · обновлено {report['updated']} · "
                  f"в базе {report['count']}", flush=True)
        if number == args.auto:
            break
        next_link = page.get_by_role("link", name="Дальше", exact=True)
        if not next_link.count():
            next_link = page.locator('a[rel="next"]')
        href = next_link.first.get_attribute("href") if next_link.count() else None
        if not href:
            print("Остановка: нет ссылки на следующую страницу.")
            break
        target = search_url(urljoin(page.url, href))
        time.sleep(5)
    if args.preview:
        print(f"Проверка без записи: {processed} объявлений.")
    else:
        print(f"Готово · обработано {processed} · новых {added} · база {db}")
        if db == DB:
            print("Карта при стандартном запуске сайта: http://127.0.0.1:5000/map?feed=latest")
        print(f'Запуск сайта: python run_project.py --skip-bootstrap --db-path "{db}"')


def browser_pages(auto_args=None, db=None):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError("Для Edge установите python -m pip install playwright") from exc

    pages = []
    try:
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(channel="msedge", headless=False)
            page = browser.new_page()
            if auto_args:
                auto_import(page, auto_args, db)
                return
            page.goto(PAGE, wait_until="commit")
            while True:
                answer = input("Дождитесь карточек в этой вкладке Edge. Enter — импорт, "
                               "+ — добавить страницу и продолжить, q — отмена: ").strip()
                if answer == "q":
                    raise ValueError("Импорт отменён.")
                if answer not in ("", "+"):
                    continue
                pages.append(capture(page))
                if not answer:
                    return pages
    except (Error, EOFError) as exc:
        raise ValueError(f"Ошибка Edge или ввода: {exc}") from exc


def refresh(pages, db=DB, minimum=1):
    return publish((("cian", page) for page in pages), db, minimum)


def inputs(args):
    for path in args.csv or []:
        yield "csv", path
    if args.browser:
        for page in browser_pages():
            yield "cian", page
    elif args.online:
        yield "cian", download()
    for path in args.html or []:
        yield "cian", path.read_text(encoding="utf-8-sig")


def main():
    parser = argparse.ArgumentParser(description="Обновление CityPriceMap из CSV и Циана")
    parser.add_argument("--csv", nargs="+", type=Path, help="Одна или несколько выгрузок CSV")
    parser.add_argument("--preview", action="store_true", help="Проверка без записи")
    parser.add_argument("--repeat-minutes", type=int, help="Интервал чтения локальных файлов")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--html", nargs="+", type=Path, help="Сохранённые страницы UTF-8")
    source.add_argument("--auto", type=int, nargs="?", const=2, metavar="N",
                        help="Автоматически обработать до N страниц Edge (1–10, обычно 2)")
    parser.add_argument("--start-url", default=PAGE, help="Адрес выдачи Циана для --auto")
    source.add_argument("--browser", action="store_true", help="Открыть выдачу в Microsoft Edge")
    source.add_argument("--online", action="store_true", help=f"Один запрос к {PAGE}")
    parser.add_argument("--db-path", type=Path, default=DB, help="Общая база SQLite (по умолчанию data.db)")
    parser.add_argument("--minimum", type=int, default=1, help="Минимум объектов для обновления")
    args = parser.parse_args()
    if args.auto is not None:
        if not 1 <= args.auto <= 10 or args.csv or args.repeat_minutes is not None or args.minimum != 1:
            parser.error("--auto принимает 1–10 страниц, без --csv, --minimum и --repeat-minutes")
    elif args.start_url != PAGE:
        parser.error("--start-url работает только с --auto")
    if not any((args.csv, args.html, args.browser, args.online, args.auto)):
        parser.error("Нужен хотя бы один источник")
    interval = args.repeat_minutes
    if interval is not None and (interval < 1 or args.online or args.browser or args.preview):
        parser.error("Периодический импорт доступен только для локальных файлов, минимум 1 минута")
    db = resolve_path(args.db_path)
    while True:
        try:
            if args.auto:
                browser_pages(args, db)
                return
            count = publish(inputs(args), db, args.minimum, preview=args.preview)
            if args.preview:
                print(f"Проверка без записи. Во входном наборе: {count}")
                return
            report = trends(db, 1)[0]
            print(f"В базе: {report['count']}. Обработано: {count}. Обновлено: {report['updated']}. Новых: {report['new']}. Снижений цены: {report['drops']}. "
                  f"Медиана: {report['median']:,.0f} ₽/м²")
            print(f'python run_project.py --skip-bootstrap --db-path "{db}"', flush=True)
        except (ValueError, OSError, sqlite3.Error, requests.RequestException) as exc:
            if interval is None:
                parser.exit(1, f"Ошибка импорта: {exc}\n")
            print(f"Пропуск обновления: {exc}", flush=True)
        if interval is None:
            return
        time.sleep(interval * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Импорт остановлен. Ранее записанные страницы сохранены.")
