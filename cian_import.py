"""Accumulate CityPriceMap listings from Cian and local feeds."""
import argparse
from uuid import uuid4
from itertools import count as sequence
import os
import re
import time
from urllib.parse import parse_qs, urljoin, urlsplit
from pathlib import Path
import sqlite3

import requests

from backend.cian import is_cian, NoOffersError, OFFER, parse_page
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

    if not is_cian(urlsplit(page.url)):
        raise ValueError("Нужна страница Циана.")
    challenge = "js-challenge-loader, form[action*=captcha]"
    # The header links to /rent/flat/favorites/ before any results render.
    try:
        page.wait_for_function(
            r"""selector => Array.from(document.querySelectorAll(selector)).some(a =>
                /^\/(sale|rent)\/flat\/\d+\/?$/.test(a.pathname))""",
            arg=OFFER, timeout=20000)
    except BrowserTimeout as exc:
        if page.locator(challenge).count() or "captcha" in page.url:
            raise ValueError("Циан запросил проверку доступа. Импорт остановлен.") from exc
        raise ValueError("За 20 секунд карточки не появились. Проверьте выдачу в ручном режиме.") from exc
    for _ in range(6):
        if page.locator(challenge).count():
            raise ValueError("Циан запросил проверку доступа. Импорт остановлен.")
        cards = page.locator(OFFER)
        count = cards.count()
        if not count:
            break
        cards.last.scroll_into_view_if_needed(timeout=3000)
        try:
            cards.nth(count).wait_for(state="attached", timeout=1200)
        except BrowserTimeout:
            break
    if not is_cian(urlsplit(page.url)):
        raise ValueError("Страница изменилась во время загрузки.")
    html = page.content()
    try:
        rows = parse_page(html, page.url)
    except NoOffersError as exc:
        # The links may render before the price and address.
        page.wait_for_timeout(2500)
        if not is_cian(urlsplit(page.url)):
            raise ValueError("Страница изменилась во время загрузки.") from exc
        html = page.content()
        rows = parse_page(html, page.url)
    print(f"Распознано: {len(rows)}. Пример: {rows[0]['title']}, {rows[0]['price']:,} {rows[0]['unit']}")
    return html


def search_url(url):
    url = url.strip().replace("\\&", "&").replace("&amp;", "&")
    parsed = urlsplit(url)
    if not (is_cian(parsed) and (parsed.path.startswith(("/kupit-", "/snyat-"))
                                 or parsed.path in ("/cat.php", "/cat.php/"))):
        raise ValueError("Нужна HTTPS-ссылка на список квартир Циана (cat.php, kupit- или snyat-).")
    return url


PAGER = ('[data-name*="pagination" i], [data-testid*="pagination" i], '
         '[class*="pagination" i], nav[aria-label*="страниц" i], [class*="pager" i]')


def pagination_control(page, number):
    """Prefer the adjacent number: a forward arrow may skip an entire group."""
    query = parse_qs(urlsplit(page.url).query)
    current = query.get("p", query.get("page", [""]))[0]
    pager = page.locator(PAGER).filter(visible=True)
    if pager.count():
        pager.last.scroll_into_view_if_needed(timeout=4000)
        active = pager.locator('[aria-current="page"], [aria-current="true"], '
                               '[class*="--active"], [class*="--selected"]').first
        if active.count() and active.inner_text().strip().isdigit():
            current = active.inner_text().strip()
    following = int(current) + 1 if current.isdecimal() else number + 1
    adjacent = pager.get_by_text(str(following), exact=True).filter(visible=True)
    numbered = page.locator(
        f'a[href*="p={following}"], a[href*="page={following}"], '
        'button:has(~ button), button ~ button, li > button'
    ).filter(has_text=re.compile(rf"^\s*{following}\s*$"), visible=True)
    forward = page.locator(
        'a[rel="next"], button, [role=button], a'
    ).filter(has_text=re.compile(
        r"^\s*(?:Дальше|Далее|Следующая(?: страница)?|Показать ещё|Показать еще|Загрузить ещё)\s*$",
        re.I), visible=True)
    arrow = page.locator('a[rel="next"], [aria-label="Следующая страница"], '
                         '[aria-label="Дальше"], [data-testid*="pagination-next" i]').filter(visible=True)
    for candidate in (adjacent, numbered, forward, arrow):
        if (candidate.count() and candidate.first.is_enabled()
                and candidate.first.get_attribute("aria-disabled") != "true"):
            return candidate
    return None


def next_page(page, number=1):
    """Return a validated URL, an empty string after a JS click, or None at the end."""
    control = page.get_by_role("link", name=re.compile(
        r"^(Дальше|Далее|Следующая(?: страница)?)$", re.I))
    if not control.count():
        control = pagination_control(page, number)
        if control is None:
            # Pagination may mount after the last group of lazy-loaded cards.
            page.wait_for_timeout(2000)
            control = pagination_control(page, number)
            if control is None:
                return None
    item = control.first
    href = item.get_attribute("href")
    if href and not href.startswith("#"):
        target = search_url(urljoin(page.url, href))
        time.sleep(5)
        return target
    if not item.is_enabled():
        return None
    from playwright.sync_api import TimeoutError as BrowserTimeout
    links = page.locator(OFFER).evaluate_all("els => els.map(a => a.pathname)")
    time.sleep(5)
    item.click(timeout=8000)
    try:
        page.wait_for_function(
            "([sel, old]) => Array.from(document.querySelectorAll(sel)).some(a => !old.includes(a.pathname))",
            arg=[OFFER, links], timeout=60000)
    except BrowserTimeout as exc:
        if page.locator("js-challenge-loader, form[action*=captcha]").count() or "captcha" in page.url:
            raise ValueError("Циан запросил проверку доступа. Импорт остановлен.") from exc
        raise TimeoutError("После перехода за минуту не появились новые объявления.") from exc
    return ""


def auto_import(page, args, db):
    batch = uuid4().hex
    target = search_url(args.start_url)
    visited, seen = set(), set()
    processed = added = mapped = 0
    limit = f"/{args.auto}" if args.auto else ""
    for number in sequence(1):
        if target and target in visited:
            print("Остановка: ссылка на страницу повторилась.")
            break
        visited.add(target)
        print(f"Страница {number}{limit} · загружаю выдачу…", flush=True)
        response = page.goto(target, wait_until="domcontentloaded", timeout=60000) if target else None
        if response and response.status >= 400:
            raise ValueError(f"Циан вернул HTTP {response.status}. Повторных запросов не будет.")
        html = capture(page)
        rows = [r for r in parse_page(html, page.url) if r["url"] not in seen]
        if not rows:
            print("Остановка: все карточки уже встречались в этом запуске.")
            break
        stats = {}
        count = publish([("cian_rows", rows)], db, preview=args.preview, batch=batch, stats=stats)
        processed += count
        seen.update(r["url"] for r in rows)
        if not args.preview:
            mapped += stats["map_count"]
            added += print_stats(db, stats)
        if number == args.auto:
            break
        target = next_page(page, number)
        if target is None:
            print("Следующая страница не найдена. Обход завершён.")
            break
    if args.preview:
        print(f"Проверка без записи: {processed} объявлений.")
    else:
        print(f"Готово · обработано {processed} · новых {added} · база {db}")
        if db == DB and processed > mapped:
            print("Каталог: http://127.0.0.1:5000/catalog")
        if db == DB and mapped:
            print("Карта при стандартном запуске сайта: http://127.0.0.1:5000/map?feed=latest")
        print(f'Запуск сайта: python run_project.py --skip-bootstrap --db-path "{db}"')


def print_stats(db, stats):
    added = stats["new_catalog"]
    if stats["catalog"]:
        print(f"Каталог · сохранено {stats['catalog']} · новых {added}", flush=True)
    if stats["map_count"]:
        report = trends(db, 1)[0]
        added += report["new"]
        print(f"Карта · новых {report['new']} · обновлено {report['updated']} · "
              f"в базе {report['count']} · медиана {report['median']:,.0f} ₽/м²", flush=True)
    return added


def run_cycles(page, args, db):
    from playwright.sync_api import Error
    for cycle in sequence(1):
        print(f"Обход №{cycle}", flush=True)
        try:
            auto_import(page, args, db)
        except Error as exc:
            if not args.continuous or "net::ERR_TIMED_OUT" not in str(exc):
                raise
            print("Циан не ответил вовремя. Следующая попытка после паузы.", flush=True)
        except TimeoutError as exc:
            if not args.continuous:
                raise
            print(f"{exc} Следующая попытка после паузы.", flush=True)
        if not args.continuous:
            return
        print("Пауза 30 минут. Чтобы остановить сбор, закройте окно Edge.", flush=True)
        for _ in range(30 * 60):
            if page.is_closed():
                return
            page.wait_for_timeout(1000)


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
                try:
                    run_cycles(page, auto_args, db)
                except Error:
                    if not page.is_closed():
                        raise
                    print("Остановлено. Записанные страницы сохранены.")
                return
            page.goto(PAGE, wait_until="commit")
            while True:
                answer = input("Дождитесь карточек в этой вкладке Edge. Enter — импорт, "
                               "+ — добавить страницу и продолжить, q — отмена: ").strip()
                if answer == "q":
                    raise ValueError("Импорт отменён.")
                if answer not in ("", "+"):
                    continue
                pages.append(parse_page(capture(page), page.url))
                if not answer:
                    return pages
    except (Error, EOFError) as exc:
        if "ERR_TIMED_OUT" in str(exc) or "Timeout " in str(exc):
            raise ValueError("Edge не дождался ответа или загрузки страницы. Проверьте ссылку "
                             "в браузере. Уже записанные страницы сохранены.") from exc
        raise ValueError(f"Ошибка Edge или ввода: {exc}") from exc


def refresh(pages, db=DB, minimum=1):
    return publish((("cian", page) for page in pages), db, minimum)


def inputs(args):
    for path in args.csv or []:
        yield "csv", path
    if args.browser:
        for page in browser_pages():
            yield "cian_rows", page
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
    source.add_argument("--all-pages", action="store_true", help="Пройти все страницы один раз")
    source.add_argument("--continuous", action="store_true", help="Повторять обход после 30 минут отдыха")
    parser.add_argument("--start-url", default=PAGE, help="Адрес выдачи Циана для --auto")
    source.add_argument("--browser", action="store_true", help="Открыть выдачу в Microsoft Edge")
    source.add_argument("--online", action="store_true", help=f"Один запрос к {PAGE}")
    parser.add_argument("--db-path", type=Path, default=DB, help="Общая база SQLite (по умолчанию data.db)")
    parser.add_argument("--minimum", type=int, default=1, help="Минимум объектов для обновления")
    args = parser.parse_args()
    automatic = args.auto is not None or args.all_pages or args.continuous
    if automatic:
        if args.auto is not None and not 1 <= args.auto <= 10:
            parser.error("--auto принимает 1–10 страниц")
        if args.csv or args.repeat_minutes is not None or args.minimum != 1:
            parser.error("Автосбор несовместим с --csv, --minimum и --repeat-minutes")
    elif args.start_url != PAGE:
        parser.error("--start-url работает только с автоматическим сбором")
    if not any((args.csv, args.html, args.browser, args.online, automatic)):
        parser.error("Нужен хотя бы один источник")
    interval = args.repeat_minutes
    if interval is not None and (interval < 1 or args.online or args.browser or args.preview):
        parser.error("Периодический импорт доступен только для локальных файлов, минимум 1 минута")
    db = resolve_path(args.db_path)
    while True:
        try:
            if automatic:
                browser_pages(args, db)
                return
            stats = {}
            count = publish(inputs(args), db, args.minimum, preview=args.preview, stats=stats)
            if args.preview:
                print(f"Проверка без записи. Во входном наборе: {count}")
                return
            print_stats(db, stats)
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
