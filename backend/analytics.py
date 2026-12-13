"""Compile validated field IDs into read-only aggregate SQL. No SQL strings from clients."""

import math
import re
from collections import deque
from contextlib import contextmanager
from functools import lru_cache
from threading import BoundedSemaphore, Timer

import duckdb

from .ingest import table_path
from .models import Metric, Query

slots = BoundedSemaphore(4)


def catalog(space):
    return {c["id"]: c for t in space.config["tables"] for c in t["columns"]}


def check_field(columns, field):
    if field not in columns or not re.fullmatch(r"t[a-f0-9]{12}\.c\d+", field):
        raise ValueError("Cột không thuộc workspace này. Hãy chọn lại nguồn.")
    return field


def table_of(field):
    return field.split(".")[0]


@contextmanager
def reader(key, tids):
    with (
        slots,
        duckdb.connect(
            config={
                "threads": "2",
                "memory_limit": "512MB",
                "autoinstall_known_extensions": "false",
                "autoload_known_extensions": "false",
            }
        ) as db,
    ):
        for t in tids:
            path = str(table_path(key, t)).replace("'", "''")
            db.execute(f"ATTACH '{path}' AS {t} (READ_ONLY)")
        timer = Timer(12, db.interrupt)
        timer.start()
        try:
            yield db
        finally:
            timer.cancel()


def check_link(space, link):
    cols = catalog(space)
    left = check_field(cols, link.many)
    right = check_field(cols, link.one)
    a, b = table_of(left), table_of(right)
    if a == b:
        raise ValueError("Hãy chọn hai bảng khác nhau.")
    if any({table_of(r["one"]), table_of(r["many"])} == {a, b} for r in space.config["links"]):
        raise ValueError("Hai bảng đã có liên kết.")
    # An extra path through the same tables would make grouping ambiguous.
    connected = {a}
    for _ in space.config["links"]:
        for existing in space.config["links"]:
            ends = {table_of(existing["one"]), table_of(existing["many"])}
            if connected & ends:
                connected.update(ends)
    if b in connected:
        raise ValueError(
            "Đã có đường nối giữa hai bảng. Hãy gỡ liên kết thừa trước để tránh chọn sai đường."
        )
    if cols[right]["missing"] or cols[right]["distinct"] != next(
        t["rows"] for t in space.config["tables"] if t["id"] == b
    ):
        raise ValueError("Khóa phía 1 phải duy nhất và không trống.")
    if cols[left]["kind"] != cols[right]["kind"]:
        raise ValueError("Kiểu dữ liệu của hai cột phải giống nhau.")
    with reader(space.id, [a, b]) as db:
        count = db.execute(
            f"SELECT count(*) FROM {a}.records {a} JOIN {b}.records {b} ON {left}={right}"
        ).fetchone()[0]
    if not count:
        raise ValueError("Không có giá trị nào khớp giữa hai bảng.")
    return count


def joins(links, base, targets):
    # Find a path from the metric grain to all grouping/filter columns.
    paths = {base: []}
    queue = deque([base])
    while queue:
        current = queue.popleft()
        for link in links:
            a, b = link["many"], link["one"]
            ta, tb = table_of(a), table_of(b)
            if current not in (ta, tb):
                continue
            child = ta if current == tb else tb
            if child not in paths:
                paths[child] = paths[current] + [(child, a, b)]
                queue.append(child)
    sql = f"FROM {base}.records AS {base}"
    used = [base]
    for dst in sorted(targets):
        if dst not in paths:
            raise ValueError("Cần xác nhận liên kết giữa các bảng trong Mô hình dữ liệu.")
        for child, left, right in paths[dst]:
            if child not in used:
                sql += f"\nLEFT JOIN {child}.records AS {child} ON {left} = {right}"
                used.append(child)
    return sql, tuple(used)


def expression(m, cols):
    field = check_field(cols, m.field)
    if (
        m.op in ("sum", "avg", "min", "max", "product", "ratio", "percent", "per_distinct", "low")
        and cols[field]["kind"] != "number"
    ):
        raise ValueError("Phép tính này cần một cột số.")
    if m.op in ("product", "ratio", "per_distinct"):
        other = check_field(cols, m.other)
        if table_of(other) != table_of(field) or (
            m.op != "per_distinct" and cols[other]["kind"] != "number"
        ):
            raise ValueError("Hãy chọn cột thứ hai phù hợp trong cùng bảng.")
    if m.op in ("match", "share") and not m.value:
        raise ValueError("Nhập giá trị cần so sánh.")
    return {
        "count": "COUNT(*)",
        "distinct": "COUNT(DISTINCT val)",
        "sum": "SUM(val)",
        "avg": "AVG(val)",
        "min": "MIN(val)",
        "max": "MAX(val)",
        "percent": "AVG(val)*100.0",
        "product": "SUM(CAST(val AS DOUBLE)*other)",
        "ratio": "SUM(val)/NULLIF(SUM(other),0)",
        "per_distinct": "SUM(val)/NULLIF(COUNT(DISTINCT other),0)",
        "share": "100.0*AVG(CASE WHEN CAST(val AS VARCHAR)=? THEN 1 ELSE 0 END)",
        "match": "COUNT(*) FILTER (WHERE CAST(val AS VARCHAR)=?)",
        "low": "100.0*COUNT(*) FILTER (WHERE val<=2)/NULLIF(COUNT(val),0)",
    }[m.op]


MATRIX_CHARTS = {"stacked", "grouped", "heatmap", "pivot"}
ADDITIVE_OPS = {"count", "sum", "product", "match"}


def _bucket_expr(col_id: str, col_meta: dict, period: str) -> tuple[str, bool]:
    if col_meta["kind"] == "date":
        fmt = {"day": "%Y-%m-%d", "month": "%Y-%m", "quarter": "%Y-Q%q", "year": "%Y"}[period]
        expr = (
            f"year({col_id})::VARCHAR || '-Q' || quarter({col_id})::VARCHAR"
            if period == "quarter"
            else f"strftime({col_id},'{fmt}')"
        )
        return expr, True
    return f"CAST({col_id} AS VARCHAR)", False


def _build_base_scope(space, q: Query):
    cols = catalog(space)
    record = next((m for m in space.config["metrics"] if m["id"] == q.metric), None)
    if record:
        m = Metric(**record)
    else:
        col = cols[check_field(cols, q.metric)]
        m = Metric(field=q.metric, op=q.op, title="Số dòng" if q.op == "count" else col["name"][:90])
    agg = expression(m, cols)
    base = table_of(m.field)
    select = [base + "._rid", m.field + " AS val"]
    has_other = m.op in ("product", "ratio", "per_distinct")
    if has_other:
        select.append(m.other + " AS other")
    targets = set()
    dim = q.dimension
    dim2 = q.dimension2
    temporal = False
    temporal2 = False
    if dim and q.chart == "kpi":
        raise ValueError("Thẻ KPI không dùng cột phân nhóm.")
    if q.chart in MATRIX_CHARTS and (not dim or not dim2):
        raise ValueError("Biểu đồ hai chiều cần chọn cả Nhóm theo và Chiều thứ 2.")
    if dim2 and not dim:
        raise ValueError("Hãy chọn cột Nhóm theo trước khi chọn Chiều thứ 2.")
    if dim and dim2 and dim == dim2:
        raise ValueError("Hai chiều phân tích phải là hai cột khác nhau.")
    if q.chart == "stacked" and m.op not in ADDITIVE_OPS:
        raise ValueError(
            "Biểu đồ cột chồng chỉ dùng cho đại lượng cộng được. Với tỷ lệ, trung bình hoặc đếm duy nhất hãy dùng Cột nhóm, Heatmap hoặc Pivot."
        )
    if dim:
        check_field(cols, dim)
        targets.add(table_of(dim))
        bucket, temporal = _bucket_expr(dim, cols[dim], q.period)
        if dim2:
            select.append(f"COALESCE({bucket}, '(Trống)') AS bucket")
        else:
            select.append(bucket + " AS bucket")
    elif q.chart != "kpi":
        raise ValueError("Biểu đồ cần cột phân nhóm.")
    if dim2:
        check_field(cols, dim2)
        targets.add(table_of(dim2))
        bucket2, temporal2 = _bucket_expr(dim2, cols[dim2], q.period)
        select.append(f"COALESCE({bucket2}, '(Trống)') AS bucket2")

    conditions = []
    params = []
    all_filters = list(m.filters) + list(q.filters)
    for f in all_filters:
        check_field(cols, f.field)
        targets.add(table_of(f.field))
        kind = cols[f.field]["kind"]
        ref = f.field
        if f.op == "is_null":
            conditions.append(f"{ref} IS NULL")
            continue
        if f.op == "not_null":
            conditions.append(f"{ref} IS NOT NULL")
            continue
        if f.op == "contains":
            conditions.append(f"LOWER(CAST({ref} AS VARCHAR)) LIKE ?")
            params.append(f"%{f.value.lower()}%")
            continue
        if f.op in ("in", "not_in"):
            items = [x.strip() for x in f.value.split(",") if x.strip()][:50]
            if not items:
                raise ValueError("Cần ít nhất một giá trị trong danh sách lọc.")
            if kind == "date":
                ref = f"CAST({ref} AS DATE)"
            elif kind == "number":
                for item in items:
                    if not math.isfinite(float(item)):
                        raise ValueError("Giá trị lọc cần là số hữu hạn.")
            else:
                ref = f"CAST({ref} AS VARCHAR)"
            placeholders = ", ".join("?" for _ in items)
            kw = "IN" if f.op == "in" else "NOT IN"
            conditions.append(f"{ref} {kw} ({placeholders})")
            params.extend(items)
            continue
        op = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lte": "<=", "lt": "<"}[f.op]
        val = f.value
        if kind == "date":
            ref = f"CAST({ref} AS DATE)"
        elif kind == "number":
            if not math.isfinite(float(val)):
                raise ValueError("Giá trị lọc cần là số hữu hạn.")
        else:
            ref = f"CAST({ref} AS VARCHAR)"
        conditions.append(f"{ref} {op} ?")
        params.append(val)
    source, tids = joins(space.config["links"], base, targets)
    if conditions:
        source += "\nWHERE " + " AND ".join(conditions)
    unique = "DISTINCT " if len(tids) > 1 else ""
    scoped_cte = "WITH scoped AS (\nSELECT " + unique + ", ".join(select) + "\n" + source + "\n)\n"
    return {
        "cols": cols,
        "m": m,
        "agg": agg,
        "has_other": has_other,
        "scoped_cte": scoped_cte,
        "base_params": tuple(params),
        "tids": tids,
        "temporal": temporal,
        "temporal2": temporal2,
    }


def compile_plan(space, q):
    info = _build_base_scope(space, q)
    m = info["m"]
    agg = info["agg"]
    params = list(info["base_params"])
    sql = info["scoped_cte"]
    if m.op in ("match", "share"):
        params.append(m.value)
    if q.dimension:
        order = (
            "bucket ASC NULLS LAST"
            if info["temporal"]
            else "result " + q.sort.upper() + " NULLS LAST, bucket"
        )
        sql += f"SELECT bucket, {agg} AS result FROM scoped\nGROUP BY bucket ORDER BY {order} LIMIT ?"
        params.append(1001 if info["temporal"] else q.limit)
    else:
        sql += f"SELECT NULL AS bucket, {agg} AS result FROM scoped"
    return sql, tuple(params), info["tids"], m, info["temporal"]


def _clean_num(val):
    if val is None:
        return None
    number = float(val)
    return number if math.isfinite(number) else None


@lru_cache(maxsize=192)
def aggregate_matrix(
    key, tids, scoped_cte, base_params, agg, has_other, match_val, temporal, temporal2, limit, series_limit, sort
):
    fact_cols = "_rid, val" + (", other" if has_other else "")
    agg_params = (match_val,) if match_val is not None else ()
    row_limit = min(limit, 60 if temporal else 30)
    col_limit = min(series_limit, 12)
    order1 = "bucket ASC" if temporal else f"result {sort.upper()} NULLS LAST, bucket ASC"
    order2 = "bucket2 ASC" if temporal2 else "result DESC NULLS LAST, bucket2 ASC"

    with reader(key, tids) as db:
        row_sql = (
            scoped_cte
            + f"SELECT bucket, {agg} AS result FROM (SELECT DISTINCT {fact_cols}, bucket FROM scoped) "
            + f"GROUP BY bucket ORDER BY {order1} LIMIT ?"
        )
        ranked_rows = db.execute(row_sql, base_params + agg_params + (row_limit,)).fetchall()
        row_keys = [r[0] for r in ranked_rows]

        col_sql = (
            scoped_cte
            + f"SELECT bucket2, {agg} AS result FROM (SELECT DISTINCT {fact_cols}, bucket2 FROM scoped) "
            + f"GROUP BY bucket2 ORDER BY {order2} LIMIT ?"
        )
        ranked_cols = db.execute(col_sql, base_params + agg_params + (col_limit,)).fetchall()
        col_keys = [r[0] for r in ranked_cols]

        if not row_keys or not col_keys:
            return {
                "rows": [],
                "row_keys": [],
                "column_keys": [],
                "row_totals": {},
                "column_totals": {},
                "grand_total": None,
                "sql": row_sql,
                "parameters": base_params + agg_params,
            }

        rp = ", ".join("?" for _ in row_keys)
        cp = ", ".join("?" for _ in col_keys)
        eligible_cte = (
            scoped_cte.rstrip("\n")
            + f",\neligible AS (SELECT * FROM scoped WHERE bucket IN ({rp}) AND bucket2 IN ({cp}))\n"
        )
        elig_params = base_params + tuple(row_keys) + tuple(col_keys)

        cell_sql = (
            eligible_cte
            + f"SELECT bucket, bucket2, {agg} AS result FROM eligible GROUP BY bucket, bucket2"
        )
        cell_vals = db.execute(cell_sql, elig_params + agg_params).fetchall()

        rt_sql = (
            eligible_cte
            + f"SELECT bucket, {agg} AS result FROM (SELECT DISTINCT {fact_cols}, bucket FROM eligible) GROUP BY bucket"
        )
        rt_vals = db.execute(rt_sql, elig_params + agg_params).fetchall()

        ct_sql = (
            eligible_cte
            + f"SELECT bucket2, {agg} AS result FROM (SELECT DISTINCT {fact_cols}, bucket2 FROM eligible) GROUP BY bucket2"
        )
        ct_vals = db.execute(ct_sql, elig_params + agg_params).fetchall()

        gt_sql = (
            eligible_cte
            + f"SELECT {agg} AS result FROM (SELECT DISTINCT {fact_cols} FROM eligible)"
        )
        gt_val = db.execute(gt_sql, elig_params + agg_params).fetchone()[0]

    r_idx = {k: i for i, k in enumerate(row_keys)}
    c_idx = {k: i for i, k in enumerate(col_keys)}
    rows = [
        {"label": b1, "series": b2, "value": _clean_num(v)}
        for b1, b2, v in sorted(cell_vals, key=lambda x: (r_idx.get(x[0], 999), c_idx.get(x[1], 999)))
    ]
    return {
        "rows": rows,
        "row_keys": row_keys,
        "column_keys": col_keys,
        "row_totals": {k: _clean_num(v) for k, v in rt_vals},
        "column_totals": {k: _clean_num(v) for k, v in ct_vals},
        "grand_total": _clean_num(gt_val),
        "sql": cell_sql,
        "parameters": elig_params + agg_params,
    }


@lru_cache(maxsize=384)
def aggregate(key, tids, sql, params):
    with reader(key, tids) as db:
        values = db.execute(sql, params).fetchall()
    if len(values) > 1000:
        raise ValueError("Trên 1.000 mốc thời gian. Hãy lọc ngày hoặc chọn tháng, quý, năm.")
    rows = []
    for label, value in values:
        number = float(value) if value is not None else None
        if number is not None and not math.isfinite(number):
            number = None
        rows.append({"label": label if label is not None else "(Trống)", "value": number})
    return rows


def _query_quality_notes(space, q: Query, m: Metric, tids: tuple[str, ...]) -> list[str]:
    notes: list[str] = []
    tables_by_id = {t["id"]: t for t in space.config["tables"]}
    cols = catalog(space)
    base_tid = table_of(m.field)
    base_table = tables_by_id.get(base_tid)
    if base_table:
        q_meta = base_table.get("quality") or {}
        for issue in q_meta.get("issues", []):
            if issue.get("code") in ("total_row", "duplicate_rows") and issue.get("fixable"):
                notes.append(issue["title"] + " (nên tối ưu ở tab Chất lượng dữ liệu).")
                break
        if m.op != "count":
            col = cols.get(m.field)
            if col and base_table["rows"] and col["missing"] / base_table["rows"] >= 0.05:
                pct = round(col["missing"] * 100 / base_table["rows"], 1)
                notes.append(f"Cột {col['name']} thiếu {pct}% dữ liệu ({col['missing']:,} ô trống).")
    if q.dimension:
        dim_col = cols.get(q.dimension)
        dim_table = tables_by_id.get(table_of(q.dimension))
        if dim_col and dim_table and dim_table["rows"] and dim_col["missing"] / dim_table["rows"] >= 0.05:
            pct = round(dim_col["missing"] * 100 / dim_table["rows"], 1)
            notes.append(f"Cột nhóm {dim_col['name']} thiếu {pct}% dữ liệu.")
    if len(tids) > 1:
        tid_set = set(tids)
        for link in space.config["links"]:
            ta, tb = table_of(link["many"]), table_of(link["one"])
            if ta in tid_set and tb in tid_set:
                many_table = tables_by_id.get(ta)
                if many_table and link["matched"] < many_table["rows"]:
                    unmatched = many_table["rows"] - link["matched"]
                    notes.append(
                        f"Liên kết bảng {many_table['name']} có {unmatched:,} dòng không khớp khóa."
                    )
    return notes[:3]


def execute(space, q: Query):
    if q.dimension2:
        info = _build_base_scope(space, q)
        m = info["m"]
        match_val = m.value if m.op in ("match", "share") else None
        mat = aggregate_matrix(
            space.id,
            info["tids"],
            info["scoped_cte"],
            info["base_params"],
            info["agg"],
            info["has_other"],
            match_val,
            info["temporal"],
            info["temporal2"],
            q.limit,
            q.series_limit,
            q.sort,
        )
        cols = info["cols"]
        refs = {k: v["name"] for k, v in cols.items() if table_of(k) in info["tids"]}
        notes = _query_quality_notes(space, q, m, info["tids"])
        if q.chart == "pivot":
            notes.append("Tổng hàng/cột/chung được tính lại từ dữ liệu gốc, không cộng tỷ lệ hay trung bình các ô.")
        return {
            "matrix": True,
            "rows": mat["rows"],
            "row_keys": mat["row_keys"],
            "column_keys": mat["column_keys"],
            "row_totals": mat["row_totals"],
            "column_totals": mat["column_totals"],
            "grand_total": mat["grand_total"],
            "sql": mat["sql"],
            "parameters": mat["parameters"],
            "unit": m.unit,
            "metric": m.title,
            "dimension": cols[q.dimension]["name"],
            "dimension2": cols[q.dimension2]["name"],
            "temporal": info["temporal"],
            "definition": m.description,
            "fields": refs,
            "quality_notes": notes[:3],
        }
    sql, params, tids, m, temporal = compile_plan(space, q)
    rows = aggregate(space.id, tids, sql, params)
    cols = catalog(space)
    refs = {k: v["name"] for k, v in cols.items() if table_of(k) in tids}
    return {
        "rows": rows,
        "sql": sql,
        "parameters": params,
        "unit": m.unit,
        "metric": m.title,
        "dimension": cols[q.dimension]["name"] if q.dimension else "",
        "dimension2": "",
        "temporal": temporal,
        "definition": m.description,
        "fields": refs,
        "quality_notes": _query_quality_notes(space, q, m, tids),
    }


def preview(space, tid):
    table = next((t for t in space.config["tables"] if t["id"] == tid), None)
    if not table:
        raise ValueError("Bảng không tồn tại.")
    with reader(space.id, [tid]) as db:
        rows = db.execute(f"SELECT * EXCLUDE(_rid) FROM {tid}.records LIMIT 30").fetchall()
    return [[None if v is None else str(v)[:300] for v in row] for row in rows]
