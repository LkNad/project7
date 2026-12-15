from __future__ import annotations

from jinja2.utils import htmlsafe_json_dumps

from backend.sources import catalog_rows, trends

from flask import Blueprint, current_app, make_response, render_template, request

from frontend.filters import build_district_detail_context, build_listing_detail_context, build_page_context
from main.web import apply_saved_state, get_or_create_visitor_id, load_data_quality, load_saved_lists, load_user_weights, set_visitor_cookie


workspace_bp = Blueprint("workspace", __name__)


@workspace_bp.app_template_filter("compact_json")
def compact_json(data):
    return htmlsafe_json_dumps(data, ensure_ascii=False, separators=(",", ":"))


def _prepare_browser_data(context, page_kind):
    points = context["map_context"]["listings"]
    if page_kind == "map":
        fields = ("id title address district price rooms area floor total_floors lat lon "
                  "metro_station metro_time_min image_url url price_per_m2 approximate "
                  "price_compact scenario_score marker_tone freshness_label source_label "
                  "source_trust_score geo_precision_note").split()
        context["map_context"]["listings"] = [{k: p.get(k) for k in fields} for p in points]
        return

    by_id = {p["id"]: p for p in points}
    index = []
    for rank, item in enumerate(context["listings"], 1):
        point = by_id.get(item["id"], {})
        row = {key: item.get(key) for key in ("id", "title", "district", "price", "area", "scores")}
        row.update(rating=rank, meter=item.get("price_per_m2"), photo=bool(item.get("image_url")),
                   location=" ".join(item.get(k) or "" for k in ("address", "district", "metro_station")),
                   price_compact=point.get("price_compact", str(item.get("price"))),
                   confidence_score=point.get("confidence_score", "—"), marker_note=point.get("marker_note"))
        index.append(row)
    context["market_index"] = index


@workspace_bp.get("/market/cards")
def market_cards():
    ids = list(dict.fromkeys(request.args.getlist("card_id", type=int)))
    if not 1 <= len(ids) <= 12:
        return "Invalid card selection", 400
    db_path = current_app.config.get("DB_PATH")
    context = build_page_context(form=request.args, db_path=db_path, user_weights=load_user_weights(db_path),
                                 card_ids=ids)
    return render_template("_market_cards.html", **context)


def _render_workspace(template_name, page_kind):
    form = request.form if request.method == "POST" else request.args
    db_path = current_app.config.get("DB_PATH")
    user_weights = load_user_weights(db_path)
    context = build_page_context(form=form, db_path=db_path, user_weights=user_weights, page_kind=page_kind)
    _prepare_browser_data(context, page_kind)
    visitor_id = get_or_create_visitor_id()
    context = apply_saved_state(context, load_saved_lists(db_path, visitor_id))
    context["data_quality_report"] = load_data_quality(db_path)
    context["page_kind"] = page_kind
    response = make_response(render_template(template_name, **context))
    return set_visitor_cookie(response, visitor_id)


@workspace_bp.route("/", methods=["GET", "POST"], endpoint="index")
@workspace_bp.route("/analytics", methods=["GET", "POST"])
def index():
    return _render_workspace("index.html", "analytics")


@workspace_bp.route("/map", methods=["GET", "POST"], endpoint="map_page")
def map_page():
    return _render_workspace("index.html", "map")


@workspace_bp.route("/listing/<int:listing_id>", methods=["GET"], endpoint="listing_detail")
def listing_detail(listing_id):
    db_path = current_app.config.get("DB_PATH")
    context = build_listing_detail_context(
        listing_id=listing_id,
        db_path=db_path,
        form=request.args,
        user_weights=load_user_weights(db_path),
    )
    visitor_id = get_or_create_visitor_id()
    saved_lists = load_saved_lists(db_path, visitor_id)
    listing = context.get("listing")
    if listing:
        listing["is_favorite"] = listing.get("id") in saved_lists.get("favorite", set())
        listing["is_saved_shortlist"] = listing.get("id") in saved_lists.get("shortlist", set())
    response = make_response(render_template("object_detail.html", **context))
    return set_visitor_cookie(response, visitor_id)


@workspace_bp.route("/district/<path:district_name>", methods=["GET"], endpoint="district_detail")
def district_detail(district_name):
    db_path = current_app.config.get("DB_PATH")
    context = build_district_detail_context(
        district_name=district_name,
        db_path=db_path,
        form=request.args,
        user_weights=load_user_weights(db_path),
    )
    visitor_id = get_or_create_visitor_id()
    response = make_response(render_template("district_detail.html", **context))
    return set_visitor_cookie(response, visitor_id)


@workspace_bp.route("/methodology", methods=["GET"], endpoint="methodology_page")
def methodology_page():
    response = make_response(render_template("methodology.html"))
    return set_visitor_cookie(response, get_or_create_visitor_id())


@workspace_bp.route("/data-quality", methods=["GET"], endpoint="data_quality_page")
def data_quality_page():
    db = current_app.config.get("DB_PATH")
    runs = trends(db) if db else []
    quality = load_data_quality(db)
    if runs:
        quality.update(dataset_path="Импортированные источники", raw_rows=runs[0]["count"],
                       dropped_rows=0, metadata={})
    context = {"quality": quality, "runs": runs}
    response = make_response(render_template("data_quality.html", **context))
    return set_visitor_cookie(response, get_or_create_visitor_id())


@workspace_bp.get("/catalog")
def catalog():
    rows = catalog_rows(current_app.config["DB_PATH"])
    address = request.args.get("address", "").strip()
    unit = request.args.get("unit", "")
    matches = [r for r in rows if address.casefold() in r["address"].casefold()
               and (not unit or r["unit"] == unit)]
    return render_template("catalog.html", listings=matches, address=address, unit=unit)
