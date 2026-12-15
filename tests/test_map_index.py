import json

from main.app import create_app
from main.map_index import MapIndex


def test_viewport_preserves_coincident_homes_and_excludes_outside():
    rows = [dict(id=i, lat=55.75, lon=37.6, title="Квартира", price=100 + i,
                 district="Центр", scenario_score=i, area=30) for i in range(25)]
    index = MapIndex(rows + [dict(rows[0], id=25, lon=38), dict(rows[1], id=26, lat=56)])
    scope = {"bounds": [37.59, 55.74, 37.61, 55.76], "zoom": 18}
    result = index.viewport(scope)
    assert result["count"] == 25
    assert result["average"] == 112
    assert len(result["markers"]) == 1
    ids = result["markers"][0]["ids"]
    assert sorted(ids) == list(range(25))
    query = {"ids": ids, "sort": "cheap", "query": "ЦЕНТР"}
    assert [p["id"] for offset in (0, 12, 24)
            for p in index.cards(dict(query, offset=offset))["items"]] == list(range(25))
    assert index.cards(scope)["count"] == 25
    assert index.cards(dict(query, query="Север"))["count"] == 0
    assert index.viewport(dict(scope, bounds=[0, 0, 1, 1]))["markers"] == []


def test_map_requests_survive_cache_eviction(demo_db_path):
    app = create_app({"TESTING": True, "DB_PATH": str(demo_db_path)})
    client = app.test_client()
    html = client.get("/map?rooms=2").get_data(as_text=True)
    data, _ = json.JSONDecoder().raw_decode(html.split("const mapData = ", 1)[1])
    with client.session_transaction() as state:
        headers = {"X-CSRF-Token": state["_csrf_token"]}
    payload = {"token": data["token"], "bounds": [-180, -85, 180, 85], "zoom": 8}
    response = client.post("/map/viewport", headers=headers, json=payload).get_json()
    assert response["count"] == data["stats"]["listing_count"] > 0
    ids = [i for marker in response["markers"]
           for i in (marker["ids"] if "ids" in marker else [marker["items"][0]["id"]])]
    assert len(set(ids)) == len(ids) == response["count"]
    app.extensions["map_indexes"].clear()
    page = client.post("/map/cards", headers=headers, json=payload).get_json()
    assert page["count"] == response["count"]
    assert len(page["items"]) == min(page["count"], 12)
    assert all(row["rooms"] == 2 for row in page["items"])
    for invalid in (dict(payload, zoom=-1), dict(payload, bounds=[]), dict(payload, token="bad")):
        assert client.post("/map/viewport", headers=headers, json=invalid).status_code == 400
