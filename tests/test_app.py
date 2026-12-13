"""Integration tests use their own workspace and never contact an AI provider."""

import json
import os
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient

tmp = tempfile.TemporaryDirectory(prefix="forma-test-")
os.environ["FORMA_DATA"] = tmp.name
os.environ["FORMA_VECTOR"] = "0"
os.environ.pop("FORMA_APP_DB", None)

from backend.db import ROOT, engine
from backend.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as http:
        yield http
    engine.dispose()
    tmp.cleanup()


def ok(res):
    assert res.status_code == 200, res.text[:400]
    return res.json()


def ask(client, path, text):
    return ok(client.post(path + "/ask", json={"text": text}))["history"][-1]


def workspace(client):
    key = ok(client.post("/api/spaces", json={"name": "Bán lẻ"}))["id"]
    return "/api/spaces/" + key


def load(client, path, sources):
    return ok(client.post(path + "/import", files=[("files", (n, b)) for n, b in sources]))


def query(client, path, **payload):
    return ok(client.post(path + "/query", json=payload))


def test_samples_and_queries(client):
    o = "/api/spaces/olist"
    ws = ok(client.get(o))
    assert len(ws["metrics"]) == 13
    with sqlite3.connect((ROOT / "samples/olist.sqlite3").as_uri() + "?mode=ro", uri=True) as con:
        gmv, aov = con.execute(
            "SELECT sum(price),sum(price)/count(distinct order_id) FROM items"
        ).fetchone()
        (late,) = con.execute("SELECT avg(late)*100 FROM orders").fetchone()
    for key, val in [
        ("orders", 99441),
        ("customers", 96096),
        ("gmv", gmv),
        ("avg_order_value", aov),
        ("late_rate", late),
    ]:
        assert query(client, o, metric=key)["rows"][0]["value"] == pytest.approx(val, abs=0.001)
    card = ws["boards"][0]["widgets"]
    with ThreadPoolExecutor(6) as pool:
        result = list(pool.map(lambda w: query(client, o, **w["query"]), card))
    assert all(r["rows"] for r in result)
    assert sum(row["value"] for row in result[4]["rows"]) == pytest.approx(gmv, abs=0.001)
    assert query(client, o, metric="orders")["unit"] == "đơn"
    assert client.post(o + "/query", json={"metric": "bad_field"}).status_code == 422
    assert client.post(o + "/query", json={"metric": "gmv", "sql": "SELECT 1"}).status_code == 422
    assert client.post(o + "/query", json={"metric": "gmv", "chart": "bar"}).status_code == 422


def test_chat_and_knowledge(client):
    o = "/api/spaces/olist"
    res = ask(client, o, "Có bao nhiêu phần trăm đơn bị giao chậm?")
    assert res["sources"][0]["id"] == "late_rate"
    assert res["queries"][0]["metric"] == "late_rate"
    res = ask(client, o, "What is the percentage of orders received after the promised date?")
    assert res["sources"][0]["id"] == "late_rate"
    assert res["queries"][0]["metric"] == "late_rate"
    assert "GMV" in ask(client, o, "Doanh thu?")["message"]
    q = ask(client, o, "GMV theo tháng năm 2017")["queries"][0]
    assert len(query(client, o, **q)["rows"]) == 12
    q = ask(client, o, "Còn theo quý?")["queries"][0]
    assert len(query(client, o, **q)["rows"]) == 4
    q = ask(client, o, "Top 5 nhóm hàng theo GMV")["queries"][0]
    assert len(query(client, o, **q)["rows"]) == 5
    assert len(ask(client, o, "Tạo dashboard tổng quan")["queries"]) >= 3
    m = "/api/spaces/marketing"
    q = ask(client, m, "Chi phí theo kênh")["queries"][0]
    assert len(query(client, m, **q)["rows"]) == 5
    assert "chia" in ask(client, m, "Chi phí mỗi nhấp là gì?")["message"]
    assert len(ask(client, m, "Tạo dashboard tổng quan")["queries"]) >= 3


def test_user_dataset_and_board(client):
    path = workspace(client)
    ws = load(
        client,
        path,
        [
            ("places.csv", b"code,area\n001,Hanoi\n002,Hue"),
            (
                "sales.csv",
                b"code,date,amount,qty\n001,2025-04-01,5,2\n001,2025-04-02,25,3\n002,2025-05-01,2,2",
            ),
        ],
    )
    places, sales = ws["tables"]
    assert ok(client.get(path + "/tables/" + places["id"]))[0][0] == "001"
    key, _area = [c["id"] for c in places["columns"]]
    fk, day, amount, qty = [c["id"] for c in sales["columns"]]
    assert ask(client, path, "Tạo dashboard tổng quan cho bảng places")["queries"][0]["metric"] == key
    assert ask(client, path, "Tạo dashboard tổng quan cho bảng sales")["queries"][0]["metric"] == amount
    metric = {
        "field": amount,
        "other": qty,
        "op": "product",
        "title": "Thành tiền",
        "aliases": "doanh số",
        "unit": "đồng",
    }
    metric = ok(client.post(path + "/metrics", json=metric))["metrics"][0]
    assert client.post(path + "/links", json={"one": fk, "many": key}).status_code == 422
    ok(client.post(path + "/links", json={"one": key, "many": fk}))
    q = ask(client, path, "Doanh số theo area")["queries"][0]
    r = query(client, path, **q)
    assert [x["value"] for x in r["rows"]] == [85, 4]
    assert "LEFT JOIN" in r["sql"]
    filters = [{"field": day, "op": "lte", "value": "2025-04-30"}]
    assert query(client, path, metric=key, op="count", filters=filters)["rows"][0]["value"] == 1
    assert (
        query(
            client, path, metric=qty, op="sum", filters=[{"field": amount, "op": "gte", "value": "5"}]
        )["rows"][0]["value"]
        == 5
    )
    assert client.post("/api/spaces/olist/query", json={"metric": amount}).status_code == 422
    board = {
        "title": "Kế hoạch",
        "filters": filters,
        "widgets": [
            {"id": "w1", "x": 0, "y": 0, "w": 6, "h": 7, "query": q},
            {"id": "w2", "kind": "text", "text": "2025", "x": 6, "y": 0, "w": 6, "h": 3},
        ],
    }
    saved = ok(client.post(path + "/boards", json=board))["boards"][0]
    assert ok(client.get(path))["boards"][0] == saved
    assert client.delete(path + "/links/" + fk, params={"one": key}).status_code == 422
    assert not ok(client.delete(path + "/boards/" + saved["id"]))["boards"]
    assert not ok(client.delete(path + "/links/" + fk, params={"one": key}))["links"]


def test_formats(client, tmp_path):
    path = workspace(client)
    excel = BytesIO()
    with pd.ExcelWriter(excel, engine="openpyxl") as x:
        pd.DataFrame({"id": [1, 2]}).to_excel(x, sheet_name="First", index=False)
        pd.DataFrame({"city": ["Huế"]}).to_excel(x, sheet_name="Next", index=False)
    parquet = tmp_path / "visits.parquet"
    with duckdb.connect() as con:
        con.sql("SELECT 12 AS visits").write_parquet(str(parquet))
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE items(product TEXT)")
    db.execute("INSERT INTO items VALUES ('book')")
    raw = db.serialize()
    db.close()
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        z.writestr("a/cities.tsv", "name\tamount\nx\t12")
        z.writestr("details.jsonl", '{"score":1}\n{"score":2}')
    ws = load(
        client,
        path,
        [
            ("x.xlsx", excel.getvalue()),
            ("x.sqlite", raw),
            ("data.zip", archive.getvalue()),
            ("visits.parquet", parquet.read_bytes()),
            ("other.json", b'[{"area":"Hanoi"}]'),
        ],
    )
    assert [t["rows"] for t in ws["tables"]] == [2, 1, 1, 1, 2, 1, 1]
    assert (
        client.post(
            path + "/import", files=[("files", ("good.csv", b"x\n1")), ("files", ("bad.exe", b"q"))]
        ).status_code
        == 422
    )
    assert len(ok(client.get(path))["tables"]) == 7


def test_doc_isolation(client):
    path = workspace(client)
    doc = ok(
        client.post(path + "/docs", json={"title": "Quy định", "text": "OmegaBlue dùng cho tháng 3"})
    )["docs"][0]
    assert ok(client.get(path + "/search?q=OmegaBlue"))[0]["id"] == doc["id"]
    assert not ok(client.get("/api/spaces/marketing/search?q=OmegaBlue"))
    assert not ok(client.delete(path + "/docs/" + doc["id"]))["docs"]
    assert client.get("/api/spaces", headers={"Origin": "https://example.org"}).status_code == 403
    assert client.post(path + "/image", files={"file": ("x.png", b"not an image")}).status_code == 422


def test_sse_chat(client, monkeypatch):
    def events(payload):
        r = client.post(
            "/api/spaces/marketing/ask", headers={"Accept": "text/event-stream"}, json=payload
        )
        assert r.headers["content-type"].startswith("text/event-stream")
        return [json.loads(s[6:]) for s in r.text.splitlines() if s.startswith("data: ")]

    reply = events({"text": "Chi phí theo kênh"})
    assert len(reply) == 4 and "progress" in reply[0]
    assert reply[-1]["workspace"]["history"][-1]["queries"][0]["metric"] == "cost"
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert "API key" in events({"text": "GMV", "provider": "openai"})[-1]["detail"]


def test_files_and_metric_rules(client):
    path = workspace(client)
    ws = load(
        client,
        path,
        [("stock.csv", b"Date;SKU;units;price\n01/05/2025;x;2;4.5\n20/06/2025;y;3;6.5")],
    )
    date, sku, _units, price = [c["id"] for c in ws["tables"][0]["columns"]]
    assert ws["tables"][0]["columns"][0]["start"] == "2025-05-01"
    q = ask(client, path, "Trung bình price theo tháng")["queries"][0]
    assert q["op"] == "avg" and q["dimension"] == date and q["metric"] == price
    assert query(client, path, **q)["rows"] == [
        {"label": "2025-05", "value": 4.5},
        {"label": "2025-06", "value": 6.5},
    ]
    assert (
        client.post(path + "/metrics", json={"op": "sum", "field": sku, "title": "Sai"}).status_code
        == 422
    )
    invalid = {"title": "b", "widgets": [{"x": 9, "y": 0, "w": 4, "h": 3, "query": q, "id": "abc"}]}
    assert client.post(path + "/boards", json=invalid).status_code == 422
    image = ROOT / "frontend/public/images/cover-olist.webp"
    filename = ok(client.post(path + "/image", files={"file": (image.name, image.read_bytes())}))[
        "file"
    ]
    assert client.get("/media/" + filename).content == image.read_bytes()
    res = ok(
        client.post(path + "/document", files={"file": ("doc.txt", "Số tồn là tổng units".encode())})
    )
    assert res["docs"][0]["title"] == "doc.txt"


def test_review_single_file_and_preferences(client):
    path = workspace(client)
    csv = "Order ID,Năm,Ngày,Khu vực,Tỷ lệ,Thành tiền\n1001,2025,2025-03-01,Bắc,0.5,110\n1001,2025,2025-03-02,Bắc,0.3,120\n1002,2025,2025-03-03,Nam,0.8,290"
    table = load(client, path, [("billing.csv", csv.encode())])["tables"][0]
    base = path + "/tables/" + table["id"]
    rec = ok(client.post(base + "/analysis"))
    order, year, day, area, rate, amount = [c["id"] for c in table["columns"]]
    assert rec["roles"][order] == "identifier"
    assert rec["roles"][rate] == "rate"
    assert rec["values"] == [520, 3, 2, 3, 2]
    profile = rec["profile"]
    assert profile["metric"] == amount and profile["period"] == "day"
    assert profile["group"] == area and profile["time"] == day
    assert not ok(client.get(path)).get("default_table")
    for bad in (order, year, rate):
        assert (
            client.post(base + "/profile", json={**profile, "metric": bad, "op": "sum"}).status_code
            == 422
        )
    profile.update(grain="Một dòng hàng", op="avg", period="month")
    saved = ok(client.post(base + "/profile", json=profile))
    assert saved["tables"][0]["profile"] == profile
    assert saved["default_table"] == table["id"]
    plans = ask(client, path, "Tạo dashboard tổng quan")["queries"]
    assert plans[0]["op"] == "avg" and plans[0]["metric"] == amount
    assert plans[3]["period"] == "month"
    assert query(client, path, **plans[0])["rows"][0]["value"] == pytest.approx(520 / 3)
    assert ask(client, path, "Thành tiền theo khu vực")["queries"][0]["op"] == "avg"
    assert any(
        "Một dòng hàng" in s["text"]
        for s in ok(client.get(path + "/search", params={"q": "dòng hàng"}))
    )


@pytest.mark.parametrize(
    ("name", "data", "expected_op", "expected_value"),
    [
        ("school", "student_id,class,score\n101,A,9\n102,B,7\n103,A,8", "avg", 8),
        ("sensors", "id,location,temperature\n42,TX,25\n43,WA,31", "avg", 28),
        ("inventory", "sku,item_code,unit_price,stock\nA,1001,850,300\nB,1002,570,530", "count", 2),
        ("labels", "status,branch\nopen,A\nclosed,B\nopen,B", "count", 3),
        (
            "unsafe",
            "year,discount_rate,amount_id,unknown_value\n2025,0.1,10,300\n2026,0.2,11,44",
            "count",
            2,
        ),
    ],
)
def test_conservative_proposals(client, name, data, expected_op, expected_value):
    path = workspace(client)
    table = load(client, path, [(name + ".csv", data.encode())])["tables"][0]
    review = ok(client.post(path + "/tables/" + table["id"] + "/analysis"))
    assert review["queries"][0]["op"] == expected_op
    assert review["values"][0] == expected_value
    plans = ask(client, path, "Tạo dashboard tổng quan")["queries"]
    assert plans == review["queries"]


def test_imported_foreign_key_and_directions(client):
    path = workspace(client)
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
        CREATE TABLE branches(id INTEGER PRIMARY KEY, region TEXT);
        CREATE TABLE sales(bid INTEGER REFERENCES branches(id), amount REAL);
        INSERT INTO branches VALUES(1,'North'),(2,'South');
        INSERT INTO sales VALUES(1,10),(1,20),(2,15),(9,4);
        """)
        raw = db.serialize()
    ws = load(client, path, [("store.sqlite", raw)])
    branch, sales = ws["tables"]
    url = path + "/tables/" + sales["id"]
    region = branch["columns"][1]["id"]
    fk = sales["foreign_keys"][0]
    assert not ws["links"]
    assert not ask(client, path, "Tạo dashboard tổng quan")["queries"]
    initial = ok(client.post(url + "/analysis"))
    assert (
        client.post(url + "/profile", json={**initial["profile"], "group": region}).status_code == 422
    )
    linked = ok(client.post(path + "/links", json=fk))
    assert linked["links"][0]["matched"] == 3
    preview = ok(client.post(url + "/analysis"))
    assert preview["profile"]["group"] == region
    assert any("không khớp" in w for w in preview["warnings"])
    q = next(q for q in preview["queries"] if q["dimension"] == region)
    assert [r["value"] for r in query(client, path, **q)["rows"]] == [30, 15, 4]
    assert ok(client.post(path + "/tables/" + branch["id"] + "/analysis"))["related"] == [branch["id"]]
    ok(client.post(url + "/profile", json=preview["profile"]))
    assert client.delete(path + "/links/" + fk["many"], params={"one": fk["one"]}).status_code == 422


def test_fractional_layout_roundtrip(client):
    path = workspace(client)
    photo = {
        "id": "photo",
        "kind": "image",
        "image": "cover-olist.webp",
        "x": 1.23456,
        "y": 3.247,
        "w": 2.728,
        "h": 2.175,
    }
    draft = {"title": "Tự do", "widgets": [photo]}
    ok(client.post(path + "/boards", json=draft))
    saved = ok(client.get(path))["boards"][0]["widgets"][0]
    assert all(saved[k] == v for k, v in photo.items())
    assert (
        client.post(path + "/boards", json={**draft, "widgets": [{**photo, "x": 11.5}]}).status_code
        == 422
    )


def test_selected_table_is_reused(client):
    path = workspace(client)
    tables = load(
        client,
        path,
        [("old.csv", b"amount,channel\n3,A\n12,B"), ("new.csv", b"amount,channel\n12,A\n36,B\n6,A")],
    )["tables"]
    table = tables[-1]
    url = path + "/tables/" + table["id"]
    profile = ok(client.post(url + "/analysis"))["profile"]
    profile["op"] = "avg"
    ok(client.post(url + "/profile", json=profile))
    for q in ("Tạo dashboard tổng quan", "Tạo dashboard tổng quan amount", "amount theo channel"):
        plan = ask(client, path, q)["queries"][0]
        assert plan["metric"] == profile["metric"] and plan["op"] == "avg"
    q = ask(client, path, "Bao nhiêu dòng?")["queries"][0]
    assert query(client, path, **q)["rows"][0]["value"] == 3


def test_readiness_gate_and_auto_clean(client):
    path = workspace(client)
    messy_csv = (
        "Ngày bán,Khu vực,Doanh thu\n"
        "01/05/2025,Hà Nội,1.200.000đ\n"
        "01/05/2025,Hà Nội,1.200.000đ\n"
        "02/05/2025, hà nội ,500.000đ\n"
        "03/05/2025,Đà Nẵng,N/A\n"
        "-,Đà Nẵng,300.000đ\n"
        ",Tổng cộng,3.200.000đ\n"
    )
    ws = load(client, path, [("messy.csv", messy_csv.encode("utf-8"))])
    table = ws["tables"][0]
    q_meta = table["quality"]
    assert q_meta["status"] == "needs_cleaning"
    codes = {i["code"] for i in q_meta["issues"]}
    assert {"total_row", "duplicate_rows", "dirty_number", "dirty_date", "na_tokens"} <= codes
    suggested = q_meta["suggested_recipe"]
    assert suggested["drop_total_rows"] and suggested["deduplicate"]

    # Apply 1-click auto-clean recipe
    cleaned_ws = ok(client.post(path + "/tables/" + table["id"] + "/clean", json=suggested))
    cleaned = cleaned_ws["tables"][0]
    assert cleaned["rows"] == 4  # 6 raw rows - 1 duplicate - 1 total row
    day_col, city_col, rev_col = cleaned["columns"]
    assert day_col["kind"] == "date"
    assert rev_col["kind"] == "number"
    assert city_col["distinct"] == 2  # "Hà Nội" and "Đà Nẵng" unified

    # Clean SUM must equal 1,200,000 + 500,000 + 300,000 = 2,000,000 (no total row, no duplicate)
    res = query(client, path, metric=rev_col["id"], op="sum")
    assert res["rows"][0]["value"] == pytest.approx(2_000_000)
    # 1 out of 4 rows (25%) is missing revenue -> quality_notes should alert
    assert any("thiếu" in n for n in res["quality_notes"])

    # Resetting recipe restores all 6 raw rows non-destructively
    restored = ok(client.post(path + "/tables/" + table["id"] + "/clean", json={}))["tables"][0]
    assert restored["rows"] == 6


def test_blocked_structural_file_and_delete(client):
    path = workspace(client)
    bad_csv = (
        "Unnamed: 0,Unnamed: 1,T1,T2,T3,T4\n"
        "Bắc,,10,20,30,40\n"
        "Nam,,15,25,35,45\n"
    )
    ws = load(client, path, [("pivot_report.csv", bad_csv.encode("utf-8"))])
    table = ws["tables"][0]
    assert table["quality"]["status"] == "blocked"
    codes = {i["code"] for i in table["quality"]["issues"]}
    assert "pivot_like" in codes
    # User can delete the blocked table cleanly
    after = ok(client.delete(path + "/tables/" + table["id"]))
    assert len(after["tables"]) == 0


def test_multi_csv_value_overlap_autofix_and_union(client):
    path = workspace(client)
    # Different key names (buyer_ref vs id), mismatched types (number vs category because of 'A99'),
    # AND 1 duplicate + 1 blank key on customers dimension!
    customers = "id,segment\n101,VIP\n102,Standard\n102,Standard\nA99,VIP\n,Unknown\n"
    orders = "order_id,buyer_ref,amount\nO1,101,500\nO2,101,300\nO3,102,200\n"
    ws = load(
        client,
        path,
        [("customers.csv", customers.encode()), ("orders.csv", orders.encode())],
    )
    cust_tbl, ord_tbl = ws["tables"]
    assert cust_tbl["columns"][0]["kind"] == "category"
    assert ord_tbl["columns"][1]["kind"] == "number"

    sug = ok(client.get(path + "/relations/suggestions"))
    assert len(sug["links"]) == 1
    found = sug["links"][0]
    assert found["many"] == ord_tbl["columns"][1]["id"]
    assert found["one"] == cust_tbl["columns"][0]["id"]
    assert found["type_mismatch"] is True
    assert found["one_needs_dedup"] is True
    assert found["source"] == "value_overlap"

    # Strict link without auto_fix fails, while auto_fix=True aligns types, dedups PK, and links!
    assert (
        client.post(path + "/links", json={"many": found["many"], "one": found["one"]}).status_code
        == 422
    )
    linked = ok(
        client.post(
            path + "/links",
            json={"many": found["many"], "one": found["one"], "auto_fix": True},
        )
    )
    assert linked["links"][0]["matched"] == 3
    res = query(
        client,
        path,
        metric=ord_tbl["columns"][2]["id"],
        op="sum",
        dimension=cust_tbl["columns"][1]["id"],
        chart="bar",
    )
    assert res["rows"] == [{"label": "VIP", "value": 800.0}, {"label": "Standard", "value": 200.0}]

    # Multi-file Union detection and vertical merge
    p2 = workspace(client)
    load(
        client,
        p2,
        [
            ("sales_2025_01.csv", b"date,channel,amount\n2025-01-01,Web,100\n2025-01-02,App,50"),
            ("sales_2025_02.csv", b"date,channel,amount\n2025-02-01,Web,200\n2025-02-02,App,150"),
        ],
    )
    s2 = ok(client.get(p2 + "/relations/suggestions"))
    assert len(s2["unions"]) == 1
    group = s2["unions"][0]
    merged_ws = ok(
        client.post(
            p2 + "/tables/union",
            json={
                "table_ids": group["table_ids"],
                "name": group["suggested_name"],
                "remove_sources": True,
            },
        )
    )
    assert len(merged_ws["tables"]) == 1
    merged = merged_ws["tables"][0]
    assert merged["rows"] == 4
    assert any(c["name"] == "Nguồn dữ liệu" for c in merged["columns"])


def test_extended_filters_metric_defaults_and_cloud_context(client):
    from backend.assistant import build_cloud_context
    from backend.db import Workspace, engine
    from backend.models import Question
    from sqlalchemy.orm import Session

    path = workspace(client)
    csv = (
        "order_id,status,region,amt_net\n"
        "1,delivered,North,100\n"
        "2,canceled,North,900\n"
        "3,delivered,South,250\n"
        "4,test,,50\n"
    )
    ws = load(client, path, [("tx.csv", csv.encode())])
    tbl = ws["tables"][0]
    _oid, status_id, region_id, amt_id = [c["id"] for c in tbl["columns"]]

    # Override column role and description
    ok(
        client.post(
            path + "/tables/" + tbl["id"] + "/columns",
            json={"column_id": amt_id, "role": "amount", "description": "Doanh thu thuần sau chiết khấu"},
        )
    )

    # Create a metric with default business filter excluding canceled & test orders
    m = ok(
        client.post(
            path + "/metrics",
            json={
                "title": "Doanh thu thực",
                "field": amt_id,
                "op": "sum",
                "unit": "₫",
                "filters": [{"field": status_id, "op": "not_in", "value": "canceled,test"}],
            },
        )
    )["metrics"][0]
    assert query(client, path, metric=m["id"])["rows"][0]["value"] == 350.0

    # Test is_null / not_null / contains / in filter operators directly
    assert (
        query(client, path, metric=amt_id, op="count", filters=[{"field": region_id, "op": "is_null"}])[
            "rows"
        ][0]["value"]
        == 1
    )
    assert (
        query(
            client,
            path,
            metric=amt_id,
            op="sum",
            filters=[{"field": status_id, "op": "contains", "value": "DELIV"}],
        )["rows"][0]["value"]
        == 350.0
    )

    # Verify rich cloud context includes role, description, min/max, and top_values
    ws_id = path.rsplit("/", 1)[-1]
    with Session(engine) as db:
        space = db.get(Workspace, ws_id)
        ctx = build_cloud_context(space, Question(text="Doanh thu thực", provider="openai"), [])
    cols_ctx = {c["id"]: c for c in ctx["tables"][0]["columns"]}
    assert cols_ctx[amt_id]["role"] == "amount"
    assert "Doanh thu thuần" in cols_ctx[amt_id]["description"]
    assert cols_ctx[amt_id]["min"] == 50.0 and cols_ctx[amt_id]["max"] == 900.0
    assert "delivered" in cols_ctx[status_id]["top_values"]


def test_llm_json_sanitization_error_messages_and_model_setting(client):
    from backend.assistant import (
        Plan,
        _extract_json_obj,
        _format_provider_error,
        _sanitize_plan_data,
    )

    # Handles fenced JSON, extra keys, and null fields that previously broke strict Payload validation
    fenced = '```json\n{"queries": [{"metric": "gmv", "op": null, "dimension": null, "filters": null, "extra": 1}], "clarification": null, "reasoning": "ok"}\n```'
    plan = Plan.model_validate(_sanitize_plan_data(_extract_json_obj(fenced)))
    assert len(plan.queries) == 1
    assert plan.queries[0].metric == "gmv" and plan.queries[0].chart == "kpi"
    assert plan.clarification == ""

    # Handles null queries when LLM asks clarification
    clar = Plan.model_validate(
        _sanitize_plan_data({"queries": None, "clarification": "Bạn muốn xem chỉ số nào?"})
    )
    assert clar.queries == [] and "chỉ số" in clar.clarification

    # Clear Vietnamese error diagnostics
    assert "không hợp lệ" in _format_provider_error("gemini", "gemini-2.5-flash", Exception("400 API_KEY_INVALID"))
    assert "429" in _format_provider_error("gemini", "gemini-2.5-flash", Exception("429 RESOURCE_EXHAUSTED quota"))
    assert "không tồn tại" in _format_provider_error("gemini", "bad-model", Exception("404 NOT_FOUND"))

    # Model setting via /api/key reflects in /api/status
    st = ok(client.post("/api/key", json={"provider": "gemini", "model": "gemini-2.5-flash"}))
    assert st["models"]["gemini"] == "gemini-2.5-flash"


def test_gemini_auto_discovers_available_model_on_404(monkeypatch):
    from types import SimpleNamespace
    from backend import assistant

    assistant.models.pop("gemini", None)
    called = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            called.append(model)
            if model == "gemini-2.5-flash":
                raise RuntimeError("404 NOT_FOUND: models/gemini-2.5-flash is not found")
            return SimpleNamespace(text='{"queries": [], "clarification": "Xin chào!"}')

        def list(self):
            return [
                SimpleNamespace(name="models/text-embedding-004", supported_actions=["embedContent"]),
                SimpleNamespace(name="models/gemini-3.0-pro", supported_actions=["generateContent"]),
                SimpleNamespace(name="models/gemini-3.5-flash", supported_actions=["generateContent"]),
            ]

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    import google.genai as genai_mod

    monkeypatch.setattr(genai_mod, "Client", FakeClient)
    text, used = assistant._call_llm_json("gemini", "fake-key", "hi")
    assert used == "gemini-3.5-flash"
    assert assistant.model_for("gemini") == "gemini-3.5-flash"
    assert called == ["gemini-2.5-flash", "gemini-3.5-flash"]
    assistant.models.pop("gemini", None)


def test_intent_separation_normal_qa_vs_dashboard(client):
    from backend.assistant import _is_retryable_model_error, _sanitize_plan_data

    o = "/api/spaces/olist"
    # 1. Asking about the dataset -> answer mode, NO unsolicited charts/dashboard
    about = ask(client, o, "Nói về bộ dữ liệu này")
    assert about["mode"] == "answer"
    assert about["queries"] == []
    assert "orders" in about["message"] and "items" in about["message"]

    # 2. Focused analytical question -> query mode, 1 chart + grounded DuckDB summary in message
    focused = ask(client, o, "GMV theo tháng năm 2017")
    assert focused["mode"] == "query"
    assert len(focused["queries"]) == 1
    assert "2017-11" in focused["message"] and "BRL" in focused["message"]

    # 3. Explicit dashboard request -> dashboard mode with board_title and multiple widgets
    dash = ask(client, o, "Tạo dashboard tổng quan")
    assert dash["mode"] == "dashboard"
    assert len(dash["queries"]) >= 3
    assert dash["board_title"]

    # 4. LLM guardrail: if LLM wrongly proposes 4 charts for a single-question prompt, trim to 1 focused query
    over_eager = {
        "mode": "dashboard",
        "answer": "",
        "queries": [
            {"metric": "gmv", "chart": "kpi", "dimension": ""},
            {"metric": "gmv", "chart": "line", "dimension": "t1.c1"},
            {"metric": "orders", "chart": "bar", "dimension": "t1.c1"},
            {"metric": "gmv", "chart": "bar", "dimension": "t2.c2"},
        ],
    }
    trimmed = _sanitize_plan_data(over_eager, "GMV theo tháng năm 2017")
    assert trimmed["mode"] == "query"
    assert len(trimmed["queries"]) == 1
    assert trimmed["queries"][0]["dimension"] == "t1.c1"

    # 5. 504 DEADLINE_EXCEEDED is treated as retryable
    assert _is_retryable_model_error(RuntimeError("504 DEADLINE_EXCEEDED")) is True


def test_dpapi_key_persistence_and_active_provider(client):
    from backend import assistant

    if os.name != "nt":
        pytest.skip("Windows DPAPI persistence test only runs on Windows")

    st = ok(
        client.post(
            "/api/key",
            json={"provider": "gemini", "key": "test-secret-dpapi-key", "persist": True},
        )
    )
    assert st["providers"]["gemini"] is True
    assert st["persisted"]["gemini"] is True
    assert st["active_provider"] == "gemini"

    # Simulate server restart by clearing RAM dicts
    assistant.keys.clear()
    assistant.models.clear()
    assert assistant.key_for("gemini") == "test-secret-dpapi-key"
    st_after = ok(client.get("/api/status"))
    assert st_after["providers"]["gemini"] is True
    assert st_after["active_provider"] == "gemini"

    # Clear key cleanly
    cleared = ok(client.post("/api/key", json={"provider": "gemini", "key": ""}))
    assert cleared["providers"]["gemini"] is False
    assert cleared["persisted"]["gemini"] is False
    assert cleared["active_provider"] == "local"


def test_agentic_function_calling_query_and_dashboard(client, monkeypatch):
    from types import SimpleNamespace
    import google.genai as genai_mod
    from backend import assistant

    o = "/api/spaces/olist"
    ws = ok(client.get(o))
    orders_tbl = next(t for t in ws["tables"] if t["name"] == "orders")
    items_tbl = next(t for t in ws["tables"] if t["name"] == "items")
    date_col = next(c["id"] for c in orders_tbl["columns"] if c["name"] == "date")
    cat_col = next(c["id"] for c in items_tbl["columns"] if c["name"] == "Nhóm hàng")

    assistant.keys["gemini"] = "fake-agent-key"
    assistant.models["gemini"] = "gemini-test-agent"
    seen_contents = []
    tool_results_seen = []

    class FakeModels:
        def generate_content(self, model, contents, config):
            seen_contents.append(contents)
            # Check if last turn already contains a function_response
            last = contents[-1]
            fn_resps = [
                p.function_response
                for p in (last.parts or [])
                if getattr(p, "function_response", None)
            ]
            if fn_resps:
                payload = fn_resps[0].response["result"]
                tool_results_seen.append(payload)
                if fn_resps[0].name == "query_data":
                    return SimpleNamespace(
                        candidates=[
                            SimpleNamespace(
                                content=SimpleNamespace(
                                    parts=[
                                        SimpleNamespace(
                                            text="Năm 2017 có 12 tháng phát sinh GMV, cao nhất vào 2017-11.",
                                            function_call=None,
                                            thought=False,
                                        )
                                    ]
                                )
                            )
                        ]
                    )
                return SimpleNamespace(
                    candidates=[
                        SimpleNamespace(
                            content=SimpleNamespace(
                                parts=[
                                    SimpleNamespace(
                                        text="Đã dựng dashboard phân tích GMV gồm 3 thành phần theo yêu cầu.",
                                        function_call=None,
                                        thought=False,
                                    )
                                ]
                            )
                        )
                    ]
                )

            user_txt = last.parts[0].text
            if "Tạo dashboard" in user_txt:
                fc = SimpleNamespace(
                    name="create_dashboard",
                    id="call_dash",
                    args={
                        "title": "Phân tích GMV đa góc nhìn",
                        "widgets": [
                            {"metric": "gmv", "chart": "kpi", "dimension": ""},
                            {"metric": "gmv", "chart": "line", "dimension": date_col, "period": "month"},
                            {"metric": "gmv", "chart": "bar", "dimension": cat_col, "limit": 5},
                        ],
                    },
                )
            else:
                fc = SimpleNamespace(
                    name="query_data",
                    id="call_q1",
                    args={
                        "metric": "gmv",
                        "dimension": date_col,
                        "period": "month",
                        "chart": "line",
                        "filters": [
                            {"field": date_col, "op": "gte", "value": "2017-01-01"},
                            {"field": date_col, "op": "lte", "value": "2017-12-31"},
                        ],
                    },
                )
            return SimpleNamespace(
                candidates=[
                    SimpleNamespace(
                        content=SimpleNamespace(
                            role="model",
                            parts=[SimpleNamespace(text=None, function_call=fc, thought=False)],
                        )
                    )
                ]
            )

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = FakeModels()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(genai_mod, "Client", FakeClient)
    try:
        # 1. Focused analytical question -> agent calls query_data, receives real 12 monthly rows, replies naturally
        res_q = ok(client.post(o + "/ask", json={"text": "GMV theo tháng năm 2017", "provider": "gemini"}))[
            "history"
        ][-1]
        assert res_q["mode"] == "query"
        assert len(res_q["queries"]) == 1
        assert "2017-11" in res_q["message"]
        assert res_q["trace"][0]["name"] == "query_data"
        assert tool_results_seen[0]["row_count"] == 12

        # 2. Dashboard request -> agent calls create_dashboard with 3 widgets and receives history context
        res_d = ok(
            client.post(o + "/ask", json={"text": "Tạo dashboard GMV đa góc nhìn", "provider": "gemini"})
        )["history"][-1]
        assert res_d["mode"] == "dashboard"
        assert res_d["board_title"] == "Phân tích GMV đa góc nhìn"
        assert len(res_d["queries"]) == 3
        assert res_d["trace"][0]["name"] == "create_dashboard"
        assert tool_results_seen[1]["widget_count"] == 3
    finally:
        assistant.keys.pop("gemini", None)
        assistant.models.pop("gemini", None)


def test_2d_matrix_charts_and_grain_accurate_pivot(client):
    path = workspace(client)
    csv = (
        "day,region,channel,amount,score\n"
        "2025-01-05,Bắc,Web,100,4\n"
        "2025-01-10,Bắc,App,300,2\n"
        "2025-02-05,Nam,Web,200,5\n"
        "2025-02-15,Nam,Web,400,5\n"
        "2025-02-20,Nam,App,500,4\n"
    )
    ws = load(client, path, [("matrix.csv", csv.encode())])
    day_id, reg_id, ch_id, amt_id, score_id = [c["id"] for c in ws["tables"][0]["columns"]]

    # 1. 1D treemap & pie
    for kind in ("treemap", "pie"):
        r = query(client, path, metric=amt_id, op="sum", dimension=reg_id, chart=kind)
        assert r["rows"] == [{"label": "Nam", "value": 1100.0}, {"label": "Bắc", "value": 400.0}]

    # 2. 2D stacked (additive sum)
    st = query(
        client,
        path,
        metric=amt_id,
        op="sum",
        dimension=reg_id,
        dimension2=ch_id,
        chart="stacked",
    )
    assert st["matrix"] is True
    assert st["row_keys"] == ["Nam", "Bắc"]
    assert set(st["column_keys"]) == {"Web", "App"}
    assert st["row_totals"] == {"Nam": 1100.0, "Bắc": 400.0}
    assert st["column_totals"] == {"App": 800.0, "Web": 700.0}
    assert st["grand_total"] == 1500.0

    # 3. Stacked rejects non-additive average, while pivot/heatmap/grouped recompute true grain average!
    assert (
        client.post(
            path + "/query",
            json={
                "metric": score_id,
                "op": "avg",
                "dimension": reg_id,
                "dimension2": ch_id,
                "chart": "stacked",
            },
        ).status_code
        == 422
    )
    piv = query(
        client,
        path,
        metric=score_id,
        op="avg",
        dimension=reg_id,
        dimension2=ch_id,
        chart="pivot",
    )
    # True overall average across all 5 rows = (4+2+5+5+4)/5 = 4.0 (NOT sum/avg of cell averages!)
    assert piv["grand_total"] == pytest.approx(4.0)
    assert piv["row_totals"]["Bắc"] == pytest.approx(3.0)
    assert piv["row_totals"]["Nam"] == pytest.approx(14 / 3)
    assert any("dữ liệu gốc" in n for n in piv["quality_notes"])

    # 4. Heatmap & grouped & multi-series line work cleanly
    for kind in ("heatmap", "grouped"):
        mres = query(
            client, path, metric=score_id, op="avg", dimension=reg_id, dimension2=ch_id, chart=kind
        )
        assert mres["matrix"] is True and len(mres["rows"]) == 4

    mline = query(
        client,
        path,
        metric=amt_id,
        op="sum",
        dimension=day_id,
        dimension2=ch_id,
        period="month",
        chart="line",
    )
    assert mline["matrix"] is True and mline["row_keys"] == ["2025-01", "2025-02"]

    # 5. Guardrails: same dimension twice or missing dimension2 for matrix chart -> 422
    assert (
        client.post(
            path + "/query",
            json={"metric": amt_id, "op": "sum", "dimension": reg_id, "dimension2": reg_id, "chart": "heatmap"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            path + "/query",
            json={"metric": amt_id, "op": "sum", "dimension": reg_id, "chart": "pivot"},
        ).status_code
        == 422
    )


def test_sql_url_validation_and_inspection(client, monkeypatch):
    from backend import ingest

    # Accepts postgres:// alias and validates host/database/backend match
    u = ingest.parse_db_url("postgresql", "postgres://reader:secret@example.org:5432/demo")
    assert u.get_backend_name() == "postgresql" and u.host == "example.org" and u.database == "demo"

    # Mismatched backend rejected cleanly
    res = client.post(
        "/api/sources/tables",
        json={"source": "mysql", "url": "postgresql://u:p@host:5432/db"},
    )
    assert res.status_code == 422
    assert "postgresql" in res.json()["detail"].lower()

    # Rejects sqlite file path injection
    res_bad = client.post(
        "/api/sources/tables",
        json={"source": "postgresql", "url": "sqlite:///etc/passwd"},
    )
    assert res_bad.status_code == 422

    # Mocked remote DB table listing and snapshot with custom URL & row_limit
    monkeypatch.setattr(
        ingest,
        "tables_of",
        lambda source, url_str=None: {"tables": ["clan", "family"], "host": "db.test", "database": "Rfam"},
    )
    listed = ok(
        client.post(
            "/api/sources/tables",
            json={"source": "mysql", "url": "mysql://rfamro:@db.test:4497/Rfam"},
        )
    )
    assert listed["tables"] == ["clan", "family"] and listed["database"] == "Rfam"

    def fake_snapshot(source, names, url_str=None, row_limit=50000):
        assert row_limit == 5000
        yield "clan", pd.DataFrame({"clan_acc": ["CL1", "CL2"], "name": ["A", "B"]})
        yield "family", pd.DataFrame({"rfam_acc": ["RF1", "RF2"], "clan_acc": ["CL1", "CL2"], "num_seed": [10, 25]})

    monkeypatch.setattr(ingest, "snapshot", fake_snapshot)
    path = workspace(client)
    ws = ok(
        client.post(
            path + "/snapshot",
            json={
                "source": "mysql",
                "names": ["clan", "family"],
                "url": "mysql://rfamro:@db.test:4497/Rfam",
                "row_limit": 5000,
            },
        )
    )
    assert len(ws["tables"]) == 2
    assert ws["tables"][0]["origin"] == "mysql · Rfam"
