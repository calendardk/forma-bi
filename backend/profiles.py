"""Conservative analysis defaults shared by imported files, DB snapshots and chat."""

import re
from datetime import date
from typing import Literal

from pydantic import Field

from . import analytics
from .models import Payload, Query
from .rag import normalize


class Profile(Payload):
    grain: str = Field(default="", max_length=160)
    entity: str = ""
    metric: str = ""
    op: Literal["sum", "avg", "min", "max", "distinct", "count"] = "count"
    time: str = ""
    period: Literal["day", "month", "quarter", "year"] = "month"
    group: str = ""
    secondary: str = ""


def table_for(ws, tid):
    table = next((t for t in ws.config["tables"] if t["id"] == tid), None)
    if table is None:
        raise ValueError("Bảng không thuộc workspace này.")
    return table


def meaning(c):
    """Recognize likely roles, respecting user override, never inferring monetary formulas from numeric type alone."""
    if not c["distinct"]:
        return "empty"
    if c.get("role") in {
        "identifier",
        "date",
        "category",
        "calendar",
        "amount",
        "quantity",
        "average",
        "rate",
        "snapshot",
        "unknown",
    }:
        return c["role"]
    if c["kind"] == "date":
        return "date"
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", c["name"])
    name = " " + normalize(raw) + " "

    def has(*tags):
        return any(" " + tag + " " in name for tag in tags)

    if has(
        "id",
        "uuid",
        "key",
        "code",
        "ma",
        "sku",
        "zip",
        "postal",
        "phone",
        "sdt",
        "dien thoai",
        "stt",
        "index",
        "serial",
        "isbn",
        "mssv",
        "so hoa don",
        "order number",
        "email",
    ):
        return "identifier"
    if c["kind"] != "number":
        return "category"
    if has("year", "nam", "month", "thang", "quarter", "quy", "week", "tuan"):
        return "calendar"
    if "%" in raw or has(
        "ty le",
        "ti le",
        "phan tram",
        "percent",
        "percentage",
        "pct",
        "ratio",
        "rate",
        "margin",
        "conversion rate",
        "discount",
        "chiet khau",
        "ctr",
        "cpc",
        "roi",
        "roas",
    ):
        return "rate"
    if has(
        "unit price",
        "don gia",
        "price",
        "gia",
        "balance",
        "so du",
        "ton kho",
        "inventory",
        "stock",
        "snapshot",
        "population",
        "dan so",
    ):
        return "snapshot"
    if has(
        "score",
        "diem",
        "rating",
        "danh gia",
        "temperature",
        "nhiet do",
        "duration",
        "thoi luong",
        "age",
        "tuoi",
        "average",
        "avg",
        "trung binh",
        "hours",
        "latency",
        "weight",
        "can nang",
        "humidity",
        "do am",
    ):
        return "average"
    if has(
        "revenue",
        "doanh thu",
        "sales",
        "doanh so",
        "amount",
        "thanh tien",
        "tong tien",
        "so tien",
        "profit",
        "loi nhuan",
        "total sales",
        "gmv",
        "net sales",
        "cost",
        "chi phi",
        "spend",
        "expenses",
        "tien hang",
    ):
        return "amount"
    if has(
        "quantity",
        "qty",
        "so luong",
        "units",
        "clicks",
        "luot nhap",
        "luot xem",
        "views",
        "visits",
        "impressions",
        "conversions",
        "chuyen doi",
        "sessions",
        "so luot",
        "distance",
        "quang duong",
    ):
        return "quantity"
    return "unknown"


def related(ws, tid):
    """Only use confirmed many-to-one paths. A reverse link can repeat a fact across buckets."""
    safe = {tid}
    links = ws.config["links"]
    for _ in links:
        for link in links:
            a, b = analytics.table_of(link["many"]), analytics.table_of(link["one"])
            if a in safe:
                safe.add(b)
    return [t for t in ws.config["tables"] if t["id"] in safe]


def period_for(c):
    if not c or not c.get("start"):
        return "month"
    try:
        span = (date.fromisoformat(c["end"]) - date.fromisoformat(c["start"])).days
    except ValueError:
        return "month"
    return "day" if span <= 90 else "month" if span <= 3650 else "quarter" if span <= 18000 else "year"


def suggestions(ws, table):
    tid = table["id"]
    sources = sorted(related(ws, tid), key=lambda t: t["id"] != tid)
    metrics = [m for m in ws.config["metrics"] if analytics.table_of(m["field"]) == tid]
    fields = [c for t in sources for c in t["columns"]]
    roles = {c["id"]: meaning(c) for c in fields}

    def role(c):
        return roles[c["id"]]

    own = table["columns"]
    # High-cardinality free text, numeric keys and text dates should not become charts by accident.
    dates = [c for c in fields if role(c) == "date" and c["distinct"] > 1]
    time = dates[0] if dates else None
    groups = []
    for t in sources:
        for c in t["columns"]:
            if role(c) not in ("category", "calendar") or not 2 <= c["distinct"] <= 100:
                continue
            if c["distinct"] == t["rows"] and t["rows"] > 15:
                continue
            if re.search(
                r"\b(description|address|comment|ghi chu|dia chi|mo ta|noi dung|ten khach hang)\b",
                normalize(c["name"]),
            ):
                continue
            groups.append(c["id"])
    # Prefer recognizable business dimensions and readable labels over export codes.
    labels = {c["id"]: normalize(c["name"]) for c in fields}

    def group_rank(key):
        name = labels[key]
        if name in {
            "nhom hang",
            "kenh",
            "khu vuc",
            "region",
            "channel",
            "department",
            "phong ban",
            "class",
            "lop",
            "category name",
        }:
            return 0
        if name in {
            "trang thai",
            "chi nhanh",
            "chien dich",
            "state",
            "campaign",
            "branch",
            "segment",
            "location",
            "loai",
        }:
            return 1
        return 3 if name in {"english", "translation", "description"} else 2

    groups.sort(key=group_rank)
    preferred = next(
        (c for kind in ("amount", "quantity", "average") for c in own if role(c) == kind), None
    )
    entity = next(
        (c["id"] for c in own if role(c) == "identifier" and 1 < c["distinct"] < table["rows"]), ""
    )
    p = Profile(
        entity=entity,
        time=time["id"] if time else "",
        period=period_for(time),
        group=groups[0] if groups else "",
        secondary=groups[1] if len(groups) > 1 else "",
    )
    if metrics:
        p.metric = metrics[0]["id"]
    elif preferred:
        p.metric = preferred["id"]
        p.op = "avg" if role(preferred) == "average" else "sum"
    return p, roles, [t["id"] for t in sources]


def validate(ws, table, p):
    tid = table["id"]
    own = {c["id"]: c for c in table["columns"]}
    fields = {c["id"]: c for t in related(ws, tid) for c in t["columns"]}
    registered = next((m for m in ws.config["metrics"] if m["id"] == p.metric), None)
    if p.metric:
        col = own.get(registered["field"] if registered else p.metric)
        if not col or not col["distinct"]:
            raise ValueError("Chọn chỉ số có dữ liệu trong bảng chính.")
        if not registered:
            if p.op == "count" or (p.op != "distinct" and col["kind"] != "number"):
                raise ValueError("Chọn phép tổng hợp phù hợp với cột.")
            if p.op == "sum" and meaning(col) in ("identifier", "calendar", "rate"):
                raise ValueError("Không cộng mã, năm hoặc tỷ lệ. Hãy định nghĩa chỉ số phù hợp.")
    if p.entity and (p.entity not in own or not own[p.entity]["distinct"]):
        raise ValueError("Cột đếm duy nhất phải thuộc bảng chính và có dữ liệu.")
    if p.time and (
        p.time not in fields or fields[p.time]["kind"] != "date" or not fields[p.time]["distinct"]
    ):
        raise ValueError("Chọn cột ngày hợp lệ trong bảng chính hoặc bảng đã liên kết N → 1.")
    if p.group and p.group == p.secondary:
        raise ValueError("Hai cột phân nhóm đang trùng nhau.")
    for group in (p.group, p.secondary):
        if group and (
            group not in fields or fields[group]["kind"] == "date" or fields[group]["distinct"] < 2
        ):
            raise ValueError("Nhóm cần ít nhất hai giá trị và liên kết N → 1 đã xác nhận.")
        if group and group == p.metric:
            raise ValueError("Hãy chọn cột nhóm khác cột dùng để tính.")
    return fields


def queries(ws, table, p, filters=(), limit=10):
    validate(ws, table, p)
    measure = p.metric or table["columns"][0]["id"]
    op = p.op if p.metric else "count"
    base = Query(metric=measure, op=op, filters=list(filters))
    result = [base]
    if p.metric:
        result.append(Query(metric=table["columns"][0]["id"], op="count", filters=list(filters)))
    if p.entity and (p.metric != p.entity or p.op != "distinct"):
        result.append(Query(metric=p.entity, op="distinct", filters=list(filters)))
    if p.time:
        result.append(
            base.model_copy(update={"chart": "area", "dimension": p.time, "period": p.period})
        )
    for i, col in enumerate(filter(None, [p.group, p.secondary])):
        result.append(
            base.model_copy(update={"chart": "table" if i else "bar", "dimension": col, "limit": limit})
        )
    return result


def warnings(ws, table, p, roles, related_ids):
    notes = []
    cols = analytics.catalog(ws)
    q_info = table.get("quality") or {}
    if q_info.get("status") == "blocked":
        notes.append("Bảng có vấn đề cấu trúc cần chỉnh ở file gốc (xem tab Chất lượng dữ liệu).")
    elif q_info.get("status") == "needs_cleaning":
        notes.append(
            q_info.get("summary")
            or "Bảng có điểm cần làm sạch nhẹ. Xem tab Chất lượng dữ liệu để tự tối ưu."
        )
    if not p.metric:
        notes.append("Đang đếm dòng. Nếu một đơn có nhiều dòng, hãy chọn mã đơn để đếm duy nhất.")
    if p.entity and cols[p.entity]["distinct"] < table["rows"] - cols[p.entity]["missing"]:
        notes.append(
            f"Một giá trị {cols[p.entity]['name']} có thể xuất hiện nhiều dòng. Kiểm tra xem số tiền hoặc số lượng có bị lặp theo mã không."
        )
    if p.op == "avg" and p.metric in cols:
        notes.append("Trung bình tính trên các dòng có giá trị, mỗi dòng có trọng số bằng nhau.")
    if roles.get(p.metric) == "snapshot" and p.op == "sum":
        notes.append("Kiểm tra lại phép cộng đơn giá hoặc số dư tại nhiều thời điểm.")
    if any(roles[c["id"]] == "rate" for c in table["columns"]):
        notes.append(
            "Tỷ lệ chung thường cần tổng tử số chia tổng mẫu số. Có thể định nghĩa công thức tại Chỉ số."
        )
    if any(roles[c["id"]] == "snapshot" for c in table["columns"]) and any(
        roles[c["id"]] == "quantity" for c in table["columns"]
    ):
        notes.append(
            "Nếu cần thành tiền, xác nhận đơn giá và số lượng rồi tạo chỉ số Tổng tích hai cột."
        )
    if len(related_ids) < len(ws.config["tables"]):
        notes.append(
            "Chỉ dùng bảng chính và bảng tra cứu đã xác nhận theo chiều N → 1. Kiểm tra các bảng khác ở Mô hình dữ liệu."
        )
    for link in ws.config["links"]:
        src = analytics.table_of(link["many"])
        if src in related_ids:
            t = table_for(ws, src)
            if link["matched"] < t["rows"]:
                notes.append(
                    f"{t['name']} có {t['rows'] - link['matched']} dòng không khớp khóa. Nhóm từ bảng liên kết có thể bị trống."
                )
    for key in dict.fromkeys([p.time, p.metric, p.entity, p.group, p.secondary]):
        if key in cols and cols[key]["missing"]:
            notes.append(f"{cols[key]['name']} có {cols[key]['missing']} ô trống.")
    if any(g and cols[g]["distinct"] > 10 for g in (p.group, p.secondary)):
        notes.append("Biểu đồ nhóm chỉ hiển thị 10 giá trị dẫn đầu.")
    if not any([p.time, p.group, p.secondary]):
        notes.append("Chưa có chiều phân tích phù hợp. Bản nháp chỉ có thẻ KPI.")
    return notes


def preview(ws, table, custom=None):
    auto, roles, ids = suggestions(ws, table)
    saved = table.get("profile")
    p = custom or (Profile(**saved) if saved else auto)
    try:
        plans = queries(ws, table, p)
        results = [analytics.execute(ws, q) for q in plans]
        if not results[0]["rows"] or results[0]["rows"][0]["value"] is None:
            raise ValueError("Chỉ số chưa có kết quả. Kiểm tra giá trị trống và mẫu số.")
    except ValueError as exc:
        if custom is not None:
            raise
        # Keep the form usable when a previously saved measure or its data has changed.
        fallback = preview(ws, table, Profile())
        fallback["warnings"].insert(0, str(exc) + " Đang hiển thị số dòng để bạn chọn lại.")
        return fallback
    return {
        "profile": p,
        "roles": roles,
        "related": ids,
        "warnings": warnings(ws, table, p, roles, ids),
        "queries": plans,
        "values": [
            r["rows"][0]["value"] if not q.dimension else len(r["rows"])
            for q, r in zip(plans, results, strict=True)
        ],
    }
