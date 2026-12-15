"""Spatial index for a filtered map, shared across viewport and card requests."""
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from math import asinh, degrees, radians, tan
from secrets import token_urlsafe
from threading import Lock

from flask import abort, current_app, request
from itsdangerous import BadSignature, URLSafeSerializer
from werkzeug.datastructures import MultiDict

from frontend.filters import build_page_context
from main.web import load_user_weights


def normalize(text):
    return text.lower().replace("ё", "е")


class MapIndex:
    def __init__(self, points):
        fields = ("id title address district price rooms area floor total_floors lat lon "
                  "metro_station metro_time_min image_url url price_per_m2 approximate "
                  "price_compact scenario_score marker_tone freshness_label source_label "
                  "source_trust_score geo_precision_note").split()
        self.rows = {p["id"]: {k: p.get(k) for k in fields} for p in points}
        self.south_first = sorted(self.rows.values(), key=lambda p: p["lat"])
        self.latitudes = [p["lat"] for p in self.south_first]
        self.locations = {i: normalize(" ".join(p[k] or "" for k in ("address", "district", "metro_station")))
                          for i, p in self.rows.items()}

    def within(self, bounds):
        if not isinstance(bounds, list) or len(bounds) != 4 or not all(
                isinstance(v, (int, float)) and -10000 <= v <= 10000 for v in bounds):
            abort(400)
        west, south, east, north = bounds
        lo = bisect_left(self.latitudes, south)
        hi = bisect_right(self.latitudes, north)
        return [p for p in self.south_first[lo:hi] if west <= p["lon"] <= east]

    def viewport(self, data):
        rows = self.within(data.get("bounds"))
        zoom = data.get("zoom")
        if not isinstance(zoom, (int, float)) or not 0 <= zoom <= 24:
            abort(400)
        scale = 512 * 2 ** zoom / 360
        width = 78 if data.get("mobile") else 96
        # Spatial hash in Mercator pixels. Check adjacent cells, including across cell edges.
        cells = {}
        for p in rows:
            x = p["lon"] * scale / width
            y = degrees(asinh(tan(radians(p["lat"])))) * scale / 40
            group = [p]
            while True:
                cx, cy = int(x // 1), int(y // 1)
                hit = next(((a, b) for a in range(cx-1, cx+2) for b in range(cy-1, cy+2)
                            if (a, b) in cells and abs(cells[a, b][0]-x) < 1 and abs(cells[a, b][1]-y) < 1), None)
                if hit is None:
                    cells[cx, cy] = x, y, group
                    break
                ox, oy, previous = cells.pop(hit)
                weight = len(previous) / (len(previous) + len(group))
                x += (ox - x) * weight
                y += (oy - y) * weight
                if len(previous) > len(group):
                    group, previous = previous, group
                group.extend(previous)

        markers = []
        for _, _, group in cells.values():
            if len(group) == 1:
                markers.append({"type": "single", "items": group})
                continue
            prices = [p["price"] for p in group]
            markers.append(dict(type="cluster", ids=[p["id"] for p in group],
                                low=min(prices), high=max(prices),
                                lat=sum(p["lat"] for p in group)/len(group),
                                lon=sum(p["lon"] for p in group)/len(group)))
        top = max(rows, key=lambda p: p["scenario_score"], default=None)
        return dict(markers=markers, count=len(rows), districts=len({p["district"] for p in rows}),
                    average=sum(p["price"] for p in rows)/max(len(rows), 1),
                    top=((top["district"] or "") + " / " + (top["title"] or "")) if top else "")

    def cards(self, data):
        ids = data.get("ids")
        if ids is not None:
            if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
                abort(400)
            rows = [self.rows[i] for i in dict.fromkeys(ids) if i in self.rows]
        elif "bounds" in data:
            rows = self.within(data["bounds"])
        else:
            rows = list(self.rows.values())
        words = normalize(str(data.get("query", ""))).split()
        if words:
            rows = [p for p in rows if all(w in self.locations[p["id"]] for w in words)]
        orders = {"cheap": lambda p: p["price"], "large": lambda p: -p["area"],
                  "best": lambda p: -p["scenario_score"],
                  "photo": lambda p: (not p["image_url"], -p["scenario_score"])}
        rows.sort(key=orders.get(str(data.get("sort")), orders["photo"]))
        offset = data.get("offset", 0)
        if not isinstance(offset, int) or offset < 0:
            abort(400)
        return dict(items=rows[offset:offset+12], count=len(rows),
                    low=min((p["price"] for p in rows), default=0))


_lock = Lock()


def _remember(token, index):
    with _lock:
        cache = current_app.extensions.setdefault("map_indexes", OrderedDict())
        cache[token] = index
        while len(cache) > 4:
            cache.popitem(last=False)
    return index


def _signer():
    return URLSafeSerializer(current_app.secret_key, salt="map-filters")


def prepare_map(context, form):
    source = context["map_context"]
    token = _signer().dumps([token_urlsafe(12), [(k, v) for k, v in form.items(multi=True) if k != "_csrf_token"]])
    index = _remember(token, MapIndex(source["listings"]))
    keys = ("engine center viewport_bounds districts district_geojson district_geojson_source "
            "stats clustering selected_district selected_listing has_map_data").split()
    payload = {k: source[k] for k in keys}
    payload.update(token=token, listings=[])
    if index.rows:
        lons = [p["lon"] for p in index.rows.values()]
        payload["full_bounds"] = [[min(lons), index.latitudes[0]], [max(lons), index.latitudes[-1]]]
    # Keep only the four links the district drawer can show.
    counts = {}
    for p in sorted(index.rows.values(), key=lambda p: -p["scenario_score"]):
        name = p["district"]
        if counts.get(name, 0) < 4:
            counts[name] = counts.get(name, 0) + 1
            payload["listings"].append({k: p[k] for k in ("id", "title", "district", "lat", "lon", "price_compact")})
    context["map_payload"] = payload


def map_query(kind):
    data = request.get_json()
    if not isinstance(data, dict) or not isinstance(data.get("token"), str):
        abort(400)
    token = data["token"]
    with _lock:
        cache = current_app.extensions.setdefault("map_indexes", OrderedDict())
        index = cache.get(token)
        if index is not None:
            cache.move_to_end(token)
    if index is None:
        # Another worker or an evicted tab can reconstruct the same filters.
        try:
            _, pairs = _signer().loads(token)
        except BadSignature:
            abort(400)
        db = current_app.config.get("DB_PATH")
        context = build_page_context(form=MultiDict(pairs), db_path=db, user_weights=load_user_weights(db),
                                     page_kind="map")
        index = _remember(token, MapIndex(context["map_context"]["listings"]))
    return index.viewport(data) if kind == "viewport" else index.cards(data)
