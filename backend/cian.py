"""Read rendered Moscow apartment sale cards. No network or database side effects."""
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

BASE = "https://www.cian.ru"
CARD = 'article, [data-name="CardComponent"], [data-name="OfferCard"]'


def text(node):
    return " ".join(node.stripped_strings).replace("\xa0", " ").replace("\u202f", " ") if node else ""


def sale_link(card):
    for anchor in card.select("a[href]"):
        try:
            url = urlsplit(urljoin(BASE, anchor["href"]))
        except ValueError:
            continue
        if url.netloc in ("www.cian.ru", "cian.ru") and re.fullmatch(r"/sale/flat/\d+/?", url.path):
            return BASE + url.path.rstrip("/") + "/"
    return None


def parse_card(card):
    url = sale_link(card)
    if not url:
        return None
    title = " ".join(text(t) for t in card.select(
        '[data-mark="OfferTitle"], [data-mark="OfferSubtitle"], '
        '[data-name="TitleComponent"], h2, h3'
    )) or text(card)
    area = re.search(r"(\d+(?:[.,]\d+)?)\s*м[²2]", title, re.I)
    rooms = re.search(r"(\d+)\s*[-– ]?\s*комн", title, re.I)
    studio = re.search(r"студи[яи]", title, re.I)
    price_text = text(card.select_one('[data-mark="MainPrice"], [data-name="Price"], [data-name="PriceInfo"]'))
    price = re.search(r"([\d\s]+)\s*(?:₽|руб)", price_text)
    geo = [text(t) for t in card.select('[data-name="GeoLabel"]')]
    if not geo:
        address = text(card.select_one('[data-name="Geo"], [data-name="GeoLabels"]'))
        geo = [part.strip() for part in address.split(",") if part.strip()]
    district = next((re.sub(r"^р-н\s+", "", x, flags=re.I)
                     for x in geo if re.match(r"^р-н\s+\S", x, re.I)), "")
    if not (area and (rooms or studio) and price and district and "Москва" in geo):
        return None
    if not geo[-1] or geo[-1].startswith(("р-н ", "м. ")):
        return None
    rubles = int("".join(price[1].split()))
    meters = float(area[1].replace(",", "."))
    if not rubles or not meters:
        return None
    floor = re.search(r"(\d+)\s*/\s*(\d+)\s*эт", title)
    metro = text(card.select_one('[data-name="UndergroundLabel"]'))
    if not metro:
        metro = next((x[3:] for x in geo if x.startswith("м. ")), "")
    walk = re.search(r"(\d+)\s*мин(?:ут[аы]?|\.)?\s*пешком", text(card), re.I)
    count = int(rooms[1]) if rooms else 0
    kind = f"{count}-комн. квартира" if count else "Студия"
    return dict(url=url, address=", ".join(geo), district=district, rooms=count,
                title=f"{kind}, {meters:g} м²", price=rubles, area=meters,
                floor=int(floor[1]) if floor else None,
                total_floors=int(floor[2]) if floor else None,
                metro_station=metro, metro_time_min=int(walk[1]) if walk else None,
                deal_type="sale")


def parse_page(html):
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("js-challenge-loader, form[action*=captcha]"):
        raise ValueError("Циан запросил проверку доступа. Импорт остановлен.")
    result = {}
    for card in soup.select(CARD):
        if len(set(re.findall(r"/sale/flat/(\d+)", str(card)))) > 1:
            continue
        row = parse_card(card)
        if row:
            result[row["url"]] = row
    if not result:
        raise ValueError("Нет полных карточек продажи квартир Москвы. Проверьте разметку и доступ.")
    return list(result.values())
