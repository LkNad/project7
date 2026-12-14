"""Read rendered apartment sale and rental cards. No network or database side effects."""
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

BASE = "https://www.cian.ru"
OFFER = 'a[href*="/sale/flat/"], a[href*="/rent/flat/"]'
CARD = ('article, [data-name="CardComponent"], [data-name="OfferCard"], '
        '[data-name="OfferCardHorizontal"], [data-testid="OfferCard"]')


class NoOffersError(ValueError):
    """The page has no fully rendered listings yet."""


def text(node):
    return " ".join(node.stripped_strings).replace("\xa0", " ").replace("\u202f", " ") if node else ""


def is_cian(url):
    return url.scheme == "https" and re.fullmatch(
        r"(?:[a-z0-9][a-z0-9-]*\.)?cian\.ru", url.netloc.lower()
    ) is not None


def offer_link(card, base):
    for anchor in ([card] if card.name == "a" else card.select("a[href]")):
        try:
            url = urlsplit(urljoin(base, anchor["href"]))
        except ValueError:
            continue
        if is_cian(url) and re.fullmatch(r"/(?:sale|rent)/flat/\d+/?", url.path):
            return "https://" + url.netloc + url.path.rstrip("/") + "/"
    return None


def photo_url(value):
    """Only allow property media from the Cian image CDN."""
    value = (value or "").strip()
    if value.startswith("//"):
        value = "https:" + value
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if (parsed.scheme != "https" or not re.fullmatch(r"(?:images\d*|cdn)\.cdn-cian\.ru", parsed.netloc)
            or not re.fullmatch(r"/images/[\w/-]*\d[\w-]*\.(?:jpg|jpeg|webp|png|avif)", parsed.path, re.I)):
        return ""
    return value


def card_photo(card, url):
    for image in card.select("img, picture source"):
        anchor = image.find_parent("a", href=True)
        if anchor and offer_link(anchor, url) != url:
            continue
        if image.find_parent(attrs={"data-name": re.compile("agent|avatar|author|logo|seller|developer", re.I)}):
            continue
        if re.search("логотип|аватар|риелтор|агентство", image.get("alt", ""), re.I):
            continue
        for key in ("data-src", "data-original", "src", "data-srcset", "srcset"):
            raw = image.get(key, "")
            for part in raw.split(",") if key.endswith("srcset") else [raw]:
                candidate = photo_url(part.strip().split(" ")[0])
                if candidate:
                    return candidate
    return ""


def parse_card(card, base=BASE, compact=False):
    url = offer_link(card, base)
    if not url:
        return None
    title = " ".join(text(t) for t in card.select(
        '[data-mark="OfferTitle"], [data-mark="OfferSubtitle"], '
        '[data-name="TitleComponent"], [data-name="Features"], h2, h3'
    )) or text(card)
    features = card.select_one('[data-name="Features"]')
    if features:
        title = text(features)
    elif compact:
        title = text(card)
    area = re.search(r"(\d+(?:[.,]\d+)?)\s*м[²2]", title, re.I)
    rooms = re.search(r"(\d+)\s*[-– ]?\s*(?:комн|к\.)", title, re.I)
    studio = re.search(r"студи[яи]", title, re.I)
    price_text = text(card.select_one('[data-mark="MainPrice"], [data-name="Price"], [data-name="PriceInfo"], [data-testid="price"]'))
    if compact and not price_text:
        # Do not concatenate an adjacent house number with the price.
        price_node = card.find(string=re.compile(r"₽|руб\b", re.I))
        if price_node:
            price_text = str(price_node).replace("\xa0", " ")
            if not re.search(r"\d", price_text):
                price_text = text(price_node.parent)
            if "/rent/" in url and not re.search("сут|ноч|мес|день", price_text, re.I):
                price_text += " " + text(price_node.parent)
    price = re.search(r"(\d[\d\s]*)\s*(?:₽|руб)", price_text)
    geo = [text(t) for t in card.select('[data-name="GeoLabel"]')]
    if not geo:
        address = text(card.select_one('[data-name="Geo"], [data-name="GeoLabels"], [data-name="Address"]'))
        geo = [part.strip() for part in address.split(",") if part.strip()]
    if compact and not geo:
        location = card.select_one('[itemprop="address"], [data-testid*="address" i], '
                                   '[class*="address" i], [class*="location" i]')
        address = text(location) or next((x for x in card.stripped_strings if re.search(
            r"(?:улица|ул\.|проспект|переулок|бульвар|шоссе|набережная)\s", x, re.I)), "")
        geo = [part.strip() for part in address.split(",") if part.strip()]
    district = next((re.sub(r"^р-н\s+", "", x, flags=re.I)
                     for x in geo if re.match(r"^р-н\s+\S", x, re.I)), "")
    rental = "/rent/" in url
    unit = "₽"
    if rental:
        if re.search(r"сут|ноч|день|дн\.", price_text, re.I):
            unit = "₽/сутки"
        elif re.search("мес", price_text, re.I):
            unit = "₽/мес."
        else:
            return None
    if not (area and (rooms or studio) and price and geo):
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
    return dict(url=url, image_url=card_photo(card, url), address=", ".join(geo), district=district, rooms=count,
                title=f"{kind}, {meters:g} м²", price=rubles, area=meters,
                floor=int(floor[1]) if floor else None,
                total_floors=int(floor[2]) if floor else None,
                metro_station=metro, metro_time_min=int(walk[1]) if walk else None,
                deal_type="rent" if rental else "sale", unit=unit,
                catalog=rental or geo[0] != "Москва" or not district)


def parse_page(html, base=BASE):
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("js-challenge-loader, form[action*=captcha]"):
        raise ValueError("Циан запросил проверку доступа. Импорт остановлен.")
    result = {}
    cards = soup.select(CARD)
    containers = {id(card) for card in cards}
    for card in cards:
        if len(set(re.findall(r"/(?:sale|rent)/flat/(\d+)", str(card)))) > 1:
            continue
        horizontal = card.get("data-name") == "OfferCardHorizontal" or card.get("data-testid") == "OfferCard"
        row = parse_card(card, base, compact=horizontal)
        if row:
            result[row["url"]] = row
    # Compact rental tiles can be anchors or divs with no article wrapper.
    for anchor in soup.select(OFFER):
        if any(id(parent) in containers for parent in anchor.parents):
            continue
        for card in [anchor, *list(anchor.parents)[:6]]:
            if card.name in ("body", "html", "[document]"):
                break
            if len({a["href"].split("?")[0] for a in card.select(OFFER)}) > 1:
                break
            row = parse_card(card, base, compact=True)
            if row:
                result[row["url"]] = row
                break
    if not result:
        raise NoOffersError("Нет полных карточек квартир. Проверьте разметку и доступ.")
    return list(result.values())
