import sqlite3

import pandas as pd
from sqlalchemy.orm import Session

from .db import ROOT, Base, Workspace, commit, create_space, engine, uid
from .ingest import materialize
from .models import Board, Metric, Query, Widget

COLORS = ["#7061db", "#279f86", "#5281dc", "#d98a45"]


def default_board(title, metrics, dim, day, second, labels):
    cards = []
    for i, m in enumerate(metrics[:4]):
        cards.append(
            Widget(
                id=uid(),
                title=m.title,
                query=Query(metric=m.id),
                x=3 * i,
                y=0,
                w=3,
                h=3,
                color=COLORS[i],
            )
        )
    for i, (metric, group, chart, x, y, w) in enumerate(
        [
            (metrics[0], day, "area", 0, 3, 7),
            (metrics[0], dim, "bar", 7, 3, 5),
            (metrics[1], second, "donut", 0, 10, 5),
            (metrics[2], dim, "table", 5, 10, 7),
        ]
    ):
        cards.append(
            Widget(
                id=uid(),
                title=labels[i],
                query=Query(metric=metric.id, dimension=group, chart=chart, limit=6),
                x=x,
                y=y,
                w=w,
                h=7,
                color=COLORS[0 if i < 3 else 1],
            )
        )
    return Board(id=uid(), title=title, widgets=cards).model_dump()


def fields(table):
    return {c["name"]: c["id"] for c in table["columns"]}


def olist(db):
    space = create_space("Olist Commerce", "olist", "olist")
    sample = ROOT / "samples"
    with sqlite3.connect((sample / "olist.sqlite3").as_uri() + "?mode=ro", uri=True) as src:
        orders = pd.read_sql_query("SELECT * FROM orders", src)
        items = pd.read_sql_query("SELECT * FROM items", src)
    items["Nhóm hàng"] = (
        items["english"]
        .fillna(items["category"])
        .str.replace("_", " ")
        .str.title()
        .replace(
            {
                "Health Beauty": "Sức khỏe & làm đẹp",
                "Watches Gifts": "Đồng hồ & quà tặng",
                "Bed Bath Table": "Phòng ngủ & phòng tắm",
                "Sports Leisure": "Thể thao & giải trí",
                "Computers Accessories": "Phụ kiện máy tính",
                "Furniture Decor": "Nội thất & trang trí",
                "Housewares": "Đồ gia dụng",
                "Cool Stuff": "Đồ độc đáo",
            }
        )
    )
    orders["Trạng thái"] = orders["status"].replace(
        {
            "delivered": "Đã giao",
            "shipped": "Đang vận chuyển",
            "canceled": "Đã hủy",
            "unavailable": "Hết hàng",
            "processing": "Đang xử lý",
            "invoiced": "Đã lập hóa đơn",
            "created": "Mới tạo",
            "approved": "Đã duyệt",
        }
    )
    t1 = materialize(space.id, "orders", orders, "olist.sqlite3")
    t2 = materialize(space.id, "items", items, "olist.sqlite3")
    f = {**fields(t2), **fields(t1)}
    dictionary = (sample / "olist.md").read_text(encoding="utf-8-sig")
    metrics = []
    rows = [
        ("gmv", "Giá trị hàng đặt", "price", "sum", "BRL", "gmv,doanh số,giá trị hàng,tiền hàng"),
        (
            "orders",
            "Số đơn hàng",
            "order_id",
            "distinct",
            "đơn",
            "số đơn,bao nhiêu đơn,đơn hàng,orders",
        ),
        (
            "customers",
            "Khách hàng",
            "customer_unique_id",
            "distinct",
            "khách",
            "khách mua duy nhất,khách hàng khác nhau,người mua,người từng đặt hàng",
        ),
        (
            "avg_order_value",
            "Giá trị TB mỗi đơn",
            "price",
            "per_distinct",
            "BRL",
            "aov,giá trị đơn trung bình",
        ),
        ("items", "Số món", "item_id", "count", "món", "số lượng đặt,lượng đặt"),
        ("freight", "Phí vận chuyển", "freight", "sum", "BRL", "phí ship,cước vận chuyển"),
        ("products", "Số sản phẩm", "product_id", "distinct", "SKU", "sku,sản phẩm khác nhau"),
        (
            "late_rate",
            "Tỷ lệ giao trễ",
            "late",
            "percent",
            "%",
            "giao hàng trễ,giao chậm,đơn đến muộn,trễ hẹn,giao hàng muộn",
        ),
        (
            "avg_delivery_days",
            "Thời gian giao TB",
            "delivery_days",
            "avg",
            "ngày",
            "thời gian giao hàng trung bình",
        ),
        ("avg_review", "Điểm đánh giá TB", "review_score", "avg", "/5", "số sao,điểm trung bình"),
        (
            "low_review_rate",
            "Tỷ lệ đánh giá thấp",
            "review_score",
            "low",
            "%",
            "đánh giá thấp,đánh giá xấu",
        ),
        ("cancel_rate", "Tỷ lệ hủy đơn", "status", "share", "%", "đơn bị hủy,tỷ lệ hủy"),
        ("delivered_orders", "Đơn đã giao", "status", "match", "đơn", "đã giao,giao thành công"),
    ]
    for key, title, field, op, unit, aliases in rows:
        definition = next(
            part.split("\n", 1)[1].strip()
            for part in dictionary.split("## ")
            if "(" + key + ")" in part
        )
        metrics.append(
            Metric(
                id=key,
                title=title,
                field=f[field],
                op=op,
                unit=unit,
                aliases=aliases,
                other=fields(t2)["order_id"] if op == "per_distinct" else "",
                value={"share": "canceled", "match": "delivered"}.get(op, ""),
                description=definition,
            )
        )
    board = default_board(
        "Tổng quan kinh doanh",
        metrics,
        f["Nhóm hàng"],
        f["date"],
        f["Trạng thái"],
        [
            "Giá trị hàng đặt theo tháng",
            "Nhóm hàng dẫn đầu",
            "Đơn hàng theo trạng thái",
            "Khách hàng theo nhóm hàng",
        ],
    )
    commit(
        db,
        space,
        tables=[t1, t2],
        metrics=[m.model_dump() for m in metrics],
        boards=[board],
        links=[{"many": fields(t2)["order_id"], "one": fields(t1)["order_id"], "matched": t2["rows"]}],
        docs=[{"id": uid(), "title": "Từ điển chỉ số Olist", "text": dictionary}],
    )


def marketing(db):
    space = create_space("Marketing Lab", "marketing", "marketing")
    table = materialize(
        space.id,
        "campaigns",
        pd.read_csv(ROOT / "samples" / "marketing.csv"),
        "marketing.csv · Dữ liệu mô phỏng",
    )
    f = fields(table)
    meta = [
        ("cost", "Chi phí", "Chi phí", "sum", "₫", "ngân sách,chi tiêu"),
        ("clicks", "Lượt nhấp", "Lượt nhấp", "sum", "lượt", "click,clicks"),
        ("conversions", "Chuyển đổi", "Chuyển đổi", "sum", "lượt", "conversion"),
        ("cpc", "Chi phí mỗi nhấp", "Chi phí", "ratio", "₫", "cpc,giá mỗi click"),
    ]
    metrics = [
        Metric(
            id=k,
            title=t,
            field=f[c],
            op=op,
            unit=u,
            aliases=a,
            other=f["Lượt nhấp"] if op == "ratio" else "",
            description="Tổng chi phí chia cho tổng lượt nhấp."
            if op == "ratio"
            else "Tổng " + c.lower() + " trong kỳ.",
        )
        for k, t, c, op, u, a in meta
    ]
    board = default_board(
        "Hiệu quả quảng cáo",
        metrics,
        f["Kênh"],
        f["Ngày"],
        f["Chiến dịch"],
        [
            "Chi phí theo tháng",
            "Chi phí theo kênh",
            "Lượt nhấp theo chiến dịch",
            "Chuyển đổi theo kênh",
        ],
    )
    commit(db, space, tables=[table], metrics=[m.model_dump() for m in metrics], boards=[board])


def initialize():
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        if not db.get(Workspace, "olist") and (ROOT / "samples/olist.sqlite3").exists():
            olist(db)
        if not db.get(Workspace, "marketing"):
            marketing(db)
