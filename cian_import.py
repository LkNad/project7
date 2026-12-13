"""Refresh a dedicated CityPriceMap snapshot from Cian and local feeds."""
import argparse
import time
from pathlib import Path
import sqlite3

import requests

from backend.cian import BASE, CARD, parse_page
from backend.sources import PAGE, publish, trends

DB = Path(__file__).resolve().with_name("cian.db")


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
        page.locator(CARD + ", " + challenge).first.wait_for(state="attached", timeout=10000)
    except BrowserTimeout as exc:
        raise ValueError("Карточки не появились за 10 секунд.") from exc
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


def browser_pages():
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise ValueError("Для Edge установите python -m pip install playwright") from exc

    pages = []
    try:
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(channel="msedge", headless=False)
            page = browser.new_page()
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


def refresh(pages, db=DB, minimum=1, replace=False):
    return publish((("cian", page) for page in pages), db, minimum, replace)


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
    source.add_argument("--browser", action="store_true", help="Открыть выдачу в Microsoft Edge")
    source.add_argument("--online", action="store_true", help=f"Один запрос к {PAGE}")
    parser.add_argument("--db-path", type=Path, default=DB, help="Отдельный файл SQLite")
    parser.add_argument("--minimum", type=int, default=1, help="Минимум объектов для обновления")
    parser.add_argument("--allow-smaller", action="store_true", help="Разрешить меньший снимок")
    args = parser.parse_args()
    if not any((args.csv, args.html, args.browser, args.online)):
        parser.error("Нужен хотя бы один источник")
    interval = args.repeat_minutes
    if interval is not None and (interval < 1 or args.online or args.browser or args.preview):
        parser.error("Периодический импорт доступен только для локальных файлов, минимум 1 минута")
    db = args.db_path.resolve()
    while True:
        try:
            count = publish(inputs(args), db, args.minimum, args.allow_smaller, args.preview)
            if args.preview:
                print(f"Проверка без записи. Объектов: {count}")
                return
            report = trends(db, 1)[0]
            print(f"Загружено: {count}. Новых: {report['new']}. Снижений цены: {report['drops']}. "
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
        print("Импорт остановлен.")
