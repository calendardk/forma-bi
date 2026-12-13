"""Auto-EDA, Data Readiness Gate (ready / needs_cleaning / blocked), and non-destructive Cleaning Recipes."""

import math
import re
from typing import Any

import duckdb
import pandas as pd

from .models import CleaningRecipe
from .rag import normalize

NA_TOKENS = {
    "",
    "na",
    "n/a",
    "null",
    "none",
    "nan",
    "nil",
    "-",
    "--",
    "—",
    "#n/a",
    "#na",
    "#value!",
    "#ref!",
    "#div/0!",
    "chua co",
    "khong co",
    "khong xac dinh",
    "unknown",
    "tbd",
}

NA_SQL_LITERALS = (
    "",
    "na",
    "n/a",
    "null",
    "none",
    "nan",
    "nil",
    "-",
    "--",
    "—",
    "#n/a",
    "#na",
    "#value!",
    "#ref!",
    "#div/0!",
    "chưa có",
    "không có",
    "không xác định",
    "unknown",
    "tbd",
)

TOTAL_LABELS = {
    "tong",
    "tong cong",
    "tong so",
    "cong",
    "total",
    "grand total",
    "subtotal",
    "sub total",
    "sum",
    "all total",
}

IDENTIFIER_RE = re.compile(
    r"(^id$|_id$|\bid\b|uuid|code|zip|postal|phone|sdt|dien thoai|sku|serial|isbn|mssv|email|^ma$|_ma$|\bma\b)",
    re.IGNORECASE,
)

PIVOT_COL_RE = re.compile(
    r"^(?:t\d{1,2}|thang\s*\d{1,2}|q[1-4]|quy\s*[1-4]|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|20\d{2}|19\d{2})(?:[\s/_-](?:20\d{2}|\d{2}))?$",
    re.IGNORECASE,
)

DATE_HINT_RE = re.compile(
    r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)

CURRENCY_STRIP_RE = re.compile(
    r"(?:vnđ|vnd|usd|eur|gbp|brl|jpy|đ|₫|\$|€|£|¥|%|\s|\u00a0)",
    re.IGNORECASE,
)


def is_identifier_name(name: str) -> bool:
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name))
    norm = normalize(raw)
    return bool(IDENTIFIER_RE.search(str(name)) or IDENTIFIER_RE.search(norm))


def is_na_token(val: Any) -> bool:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return True
    s = str(val).strip()
    if not s:
        return True
    low = s.lower()
    if low in NA_SQL_LITERALS:
        return True
    return normalize(s) in NA_TOKENS


def _normalize_numeric_token(val: Any, dot_thousands: bool, comma_decimal: bool) -> str | None:
    if is_na_token(val):
        return None
    s = str(val).strip()
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    s = CURRENCY_STRIP_RE.sub("", s)
    if not s:
        return None
    if s.startswith("-"):
        negative = not negative
        s = s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if not s:
        return None
    # Detect mixed separators per token first
    if "." in s and "," in s:
        if s.rfind(",") > s.rfind("."):
            # European/VN: 1.250.000,50
            s = s.replace(".", "").replace(",", ".")
        else:
            # US: 1,250,000.50
            s = s.replace(",", "")
    elif "." in s:
        if s.count(".") > 1 or dot_thousands:
            s = s.replace(".", "")
    elif "," in s:
        if s.count(",") > 1:
            s = s.replace(",", "")
        elif comma_decimal:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?", s):
        return None
    return ("-" if negative else "") + s


def clean_numeric_series(series: pd.Series) -> tuple[pd.Series, int, int]:
    """Parse messy numeric strings (currency, thousands separators, %, NA tokens).
    Returns (numeric_series, valid_non_na_input_count, parsed_count).
    """
    if pd.api.types.is_numeric_dtype(series):
        valid = int(series.notna().sum())
        return pd.to_numeric(series, errors="coerce"), valid, valid

    raw = series.astype("object")
    cleaned_samples = []
    for v in raw.dropna().head(300):
        if is_na_token(v):
            continue
        s = CURRENCY_STRIP_RE.sub("", str(v).strip())
        if s.startswith("(") and s.endswith(")"):
            s = s[1:-1]
        s = s.lstrip("+-")
        if s:
            cleaned_samples.append(s)

    # Infer whether single '.' is thousands (e.g. 1.200, 500.000) or decimal (e.g. 12.5)
    has_currency = any(
        bool(re.search(r"(vnđ|vnd|đ|₫|\$|€|£)", str(v), re.IGNORECASE))
        for v in raw.dropna().head(100)
    )
    dot_only = [s for s in cleaned_samples if "." in s and "," not in s]
    dot_thousands = bool(
        dot_only
        and all(re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s) for s in dot_only)
        and (has_currency or any(s.count(".") >= 2 for s in dot_only))
    )
    comma_only = [s for s in cleaned_samples if "," in s and "." not in s]
    comma_decimal = bool(
        comma_only
        and not any(s.count(",") >= 2 for s in comma_only)
        and any(re.fullmatch(r"\d+,\d{1,2}", s) for s in comma_only)
        and not all(re.fullmatch(r"\d{1,3},\d{3}", s) for s in comma_only)
    )

    non_na_inputs = 0
    tokens = []
    for v in raw:
        if is_na_token(v):
            tokens.append(None)
        else:
            non_na_inputs += 1
            tokens.append(_normalize_numeric_token(v, dot_thousands, comma_decimal))

    out = pd.to_numeric(pd.Series(tokens, index=series.index), errors="coerce")
    return out, non_na_inputs, int(out.notna().sum())


def clean_date_series(series: pd.Series) -> tuple[pd.Series, int, int]:
    """Parse date strings tolerantly, returning (datetime64_series, non_na_inputs, parsed_count)."""
    if pd.api.types.is_datetime64_any_dtype(series):
        s = series.dt.tz_localize(None) if getattr(series.dt, "tz", None) is not None else series
        valid = int(s.notna().sum())
        return s, valid, valid

    cleaned = []
    non_na_inputs = 0
    sample_strs = []
    for v in series.astype("object"):
        if is_na_token(v):
            cleaned.append(None)
        else:
            s = str(v).strip()
            non_na_inputs += 1
            cleaned.append(s)
            if len(sample_strs) < 200:
                sample_strs.append(s)

    if not sample_strs:
        return pd.to_datetime(pd.Series(cleaned, index=series.index), errors="coerce"), 0, 0

    # Determine dayfirst from sample tokens
    iso_count = sum(1 for s in sample_strs if re.match(r"^\d{4}[-/.]", s))
    dayfirst = False
    if iso_count < len(sample_strs) * 0.5:
        first_gt12 = 0
        second_gt12 = 0
        for s in sample_strs:
            m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}", s)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > 12:
                    first_gt12 += 1
                if b > 12:
                    second_gt12 += 1
        dayfirst = True if first_gt12 >= second_gt12 else False

    parsed = pd.to_datetime(
        pd.Series(cleaned, index=series.index),
        errors="coerce",
        format="mixed",
        dayfirst=dayfirst,
        utc=True,
    )
    return parsed.dt.tz_localize(None), non_na_inputs, int(parsed.notna().sum())


def _is_total_marker(val: Any) -> bool:
    if val is None:
        return False
    norm = normalize(str(val))
    if not norm:
        return False
    if norm in TOTAL_LABELS:
        return True
    return any(norm.startswith(prefix + " ") for prefix in ("tong cong", "grand total", "subtotal"))


def detect_total_row_rids(con: duckdb.DuckDBPyConnection, col_ids: list[str], total_rows: int) -> list[int]:
    if total_rows < 3 or not col_ids:
        return []
    tail = con.execute(
        f"SELECT _rid, {', '.join(col_ids)} FROM records ORDER BY _rid DESC LIMIT 5"
    ).fetchall()
    flagged = []
    for row in tail:
        rid = row[0]
        values = row[1:]
        first_non_null = next((v for v in values if v is not None and str(v).strip() != ""), None)
        if first_non_null is not None and _is_total_marker(first_non_null):
            flagged.append(int(rid))
    return flagged


def _kind_from_duckdb_type(typ: str) -> str:
    upper = typ.upper()
    if any(t in upper for t in ("DATE", "TIMESTAMP")):
        return "date"
    if any(t in upper for t in ("INT", "DECIMAL", "DOUBLE", "FLOAT", "HUGEINT", "NUMERIC")):
        return "number"
    return "category"


def _safe_float(v: Any) -> float | None:
    if v is None:
        return None
    try:
        f = float(v)
        return round(f, 6) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def inspect_duckdb_table(
    con: duckdb.DuckDBPyConnection,
    tid: str,
    col_labels: dict[str, str],
    existing_cols: dict[str, dict] | None = None,
) -> tuple[int, list[dict], dict]:
    """Run fast Auto-EDA & Data Readiness Check on `records` in an open DuckDB connection.
    Returns (row_count, columns_metadata, quality_report).
    """
    existing_cols = existing_cols or {}
    row_count = int(con.execute("SELECT COUNT(*) FROM records").fetchone()[0])
    described = [row for row in con.execute("DESCRIBE records").fetchall() if row[0] != "_rid"]
    col_names = [row[0] for row in described]

    columns: list[dict] = []
    issues: list[dict] = []
    suggested_casts: dict[str, str] = {}
    unify_case_cols: list[str] = []
    total_na_tokens = 0
    total_whitespace = 0
    empty_col_ids: list[str] = []
    total_missing_cells = 0

    na_list_sql = ", ".join("'" + tok.replace("'", "''") + "'" for tok in NA_SQL_LITERALS)

    for c, typ, *_ in described:
        cid = f"{tid}.{c}"
        label = col_labels.get(c, c)
        kind = _kind_from_duckdb_type(typ)
        n, missing = con.execute(
            f"SELECT COUNT(DISTINCT {c}), COUNT(*) - COUNT({c}) FROM records"
        ).fetchone()
        n = int(n)
        missing = int(missing)
        total_missing_cells += missing

        prev = existing_cols.get(cid, {})
        meta: dict[str, Any] = {
            "id": cid,
            "name": str(label),
            "kind": kind,
            "distinct": n,
            "missing": missing,
        }
        if prev.get("role"):
            meta["role"] = prev["role"]
        if prev.get("description"):
            meta["description"] = prev["description"]

        if n == 0:
            empty_col_ids.append(cid)

        if kind == "date" and n:
            lo, hi = con.execute(f"SELECT MIN({c})::DATE, MAX({c})::DATE FROM records").fetchone()
            meta["start"] = str(lo)
            meta["end"] = str(hi)
            if lo and hi and (lo.year < 1950 or hi.year > 2100):
                issues.append(
                    {
                        "code": "suspicious_date_range",
                        "severity": "warning",
                        "title": f"Khoảng ngày bất thường ở cột {label}",
                        "detail": f"Giá trị ngày trải từ {lo} đến {hi}. Kiểm tra xem có ngày nhập sai định dạng không.",
                        "fixable": False,
                        "column_id": cid,
                        "count": n,
                    }
                )
        elif kind == "number" and n:
            mn, md, mx, zeros, negs = con.execute(
                f"SELECT MIN({c}), MEDIAN({c}), MAX({c}), "
                f"COUNT(*) FILTER (WHERE {c} = 0), COUNT(*) FILTER (WHERE {c} < 0) FROM records"
            ).fetchone()
            meta["min"] = _safe_float(mn)
            meta["median"] = _safe_float(md)
            meta["max"] = _safe_float(mx)
            meta["zeros"] = int(zeros)
            meta["negatives"] = int(negs)
            if negs and not is_identifier_name(label):
                norm_name = " " + normalize(label) + " "
                if any(
                    " " + kw + " " in norm_name
                    for kw in (
                        "price",
                        "gia",
                        "don gia",
                        "quantity",
                        "qty",
                        "so luong",
                        "revenue",
                        "doanh thu",
                        "sales",
                        "amount",
                        "thanh tien",
                        "cost",
                        "chi phi",
                        "age",
                        "tuoi",
                    )
                ):
                    issues.append(
                        {
                            "code": "negative_values",
                            "severity": "info",
                            "title": f"Cột {label} có {negs} giá trị âm",
                            "detail": "Kiểm tra xem đây là dữ liệu hoàn trả/điều chỉnh hay lỗi nhập liệu.",
                            "fixable": False,
                            "column_id": cid,
                            "count": int(negs),
                        }
                    )
        elif kind == "category" and n:
            top = con.execute(
                f"SELECT CAST({c} AS VARCHAR) AS v, COUNT(*) AS cnt FROM records "
                f"WHERE {c} IS NOT NULL GROUP BY 1 ORDER BY cnt DESC, v ASC LIMIT 10"
            ).fetchall()
            meta["top_values"] = [{"value": str(v)[:80], "count": int(cnt)} for v, cnt in top]

            # Check NA tokens, whitespace, and case variants in one fast pass
            na_cnt, ws_cnt = con.execute(
                f"SELECT "
                f"COUNT(*) FILTER (WHERE LOWER(TRIM(CAST({c} AS VARCHAR))) IN ({na_list_sql})), "
                f"COUNT(*) FILTER (WHERE CAST({c} AS VARCHAR) <> TRIM(CAST({c} AS VARCHAR)) "
                f"  OR REGEXP_MATCHES(CAST({c} AS VARCHAR), '  +')) "
                f"FROM records WHERE {c} IS NOT NULL"
            ).fetchone()
            na_cnt, ws_cnt = int(na_cnt), int(ws_cnt)
            total_na_tokens += na_cnt
            total_whitespace += ws_cnt

            if 1 < n <= 500:
                norm_distinct = int(
                    con.execute(
                        f"SELECT COUNT(DISTINCT LOWER(TRIM(CAST({c} AS VARCHAR)))) "
                        f"FROM records WHERE {c} IS NOT NULL"
                    ).fetchone()[0]
                )
                if 0 < norm_distinct < n:
                    unify_case_cols.append(cid)
                    issues.append(
                        {
                            "code": "case_whitespace_variants",
                            "severity": "warning",
                            "title": f"Cột {label} bị tách nhóm do chữ hoa/thường hoặc khoảng trắng",
                            "detail": f"Có {n} giá trị phân biệt nhưng gom chuẩn chỉ còn {norm_distinct} nhóm.",
                            "fixable": True,
                            "column_id": cid,
                            "count": n - norm_distinct,
                        }
                    )

            # Check dirty number / dirty date on a capped sample of distinct non-null strings
            sample_vals = [
                r[0]
                for r in con.execute(
                    f"SELECT CAST({c} AS VARCHAR) FROM records WHERE {c} IS NOT NULL LIMIT 300"
                ).fetchall()
            ]
            sample_series = pd.Series(sample_vals, dtype="object")
            non_na_sample = [v for v in sample_vals if not is_na_token(v)]
            if non_na_sample:
                date_like = sum(1 for v in non_na_sample if DATE_HINT_RE.match(str(v).strip()))
                if date_like / len(non_na_sample) >= 0.85:
                    _, non_na_cnt, parsed_cnt = clean_date_series(sample_series)
                    if non_na_cnt and parsed_cnt / non_na_cnt >= 0.85:
                        suggested_casts[cid] = "date"
                        bad_in_sample = non_na_cnt - parsed_cnt
                        issues.append(
                            {
                                "code": "dirty_date",
                                "severity": "warning",
                                "title": f"Cột {label} chứa ngày nhưng đang là văn bản",
                                "detail": (
                                    f"Khoảng {round(parsed_cnt * 100 / non_na_cnt)}% giá trị là ngày hợp lệ"
                                    + (
                                        f" (có giá trị lỗi/chuỗi trống như N/A cần bỏ qua)."
                                        if bad_in_sample or na_cnt
                                        else "."
                                    )
                                ),
                                "fixable": True,
                                "column_id": cid,
                                "count": parsed_cnt,
                            }
                        )
                elif not is_identifier_name(label):
                    _, non_na_cnt, parsed_cnt = clean_numeric_series(sample_series)
                    if non_na_cnt and parsed_cnt / non_na_cnt >= 0.85:
                        suggested_casts[cid] = "number"
                        issues.append(
                            {
                                "code": "dirty_number",
                                "severity": "warning",
                                "title": f"Cột {label} chứa số nhưng đang là văn bản",
                                "detail": (
                                    f"Khoảng {round(parsed_cnt * 100 / non_na_cnt)}% giá trị chuyển được sang số "
                                    "(sau khi bỏ ký hiệu tiền tệ, dấu phẩy hoặc N/A)."
                                ),
                                "fixable": True,
                                "column_id": cid,
                                "count": parsed_cnt,
                            }
                        )

        if row_count >= 5 and missing / row_count > 0.25 and n > 0:
            pct = round(missing * 100 / row_count, 1)
            issues.append(
                {
                    "code": "high_missing",
                    "severity": "info",
                    "title": f"Cột {label} thiếu {pct}% dữ liệu",
                    "detail": f"Có {missing:,} / {row_count:,} ô trống. Kết quả tổng hợp sẽ bỏ qua các ô trống này.",
                    "fixable": False,
                    "column_id": cid,
                    "count": missing,
                }
            )

        columns.append(meta)

    # Table-level structural and quality checks
    empty_rows = 0
    if col_names and row_count:
        all_null_expr = " AND ".join(
            f"({c} IS NULL OR TRIM(CAST({c} AS VARCHAR)) = '')" for c in col_names
        )
        empty_rows = int(con.execute(f"SELECT COUNT(*) FROM records WHERE {all_null_expr}").fetchone()[0])

    duplicate_rows = 0
    if col_names and row_count > 1:
        distinct_rows = int(
            con.execute("SELECT COUNT(*) FROM (SELECT DISTINCT * EXCLUDE(_rid) FROM records)").fetchone()[0]
        )
        duplicate_rows = max(0, row_count - distinct_rows)

    total_row_rids = detect_total_row_rids(con, col_names, row_count)

    # Structural (Red / Blocking) signals
    unnamed_cols = [
        c["id"]
        for c in columns
        if re.match(r"^(unnamed:\s*\d+|cột\s+\d+|column\s*\d+)$", c["name"].strip(), re.IGNORECASE)
    ]
    if len(unnamed_cols) >= 2 and len(unnamed_cols) >= len(columns) * 0.4:
        issues.append(
            {
                "code": "unnamed_columns",
                "severity": "error",
                "title": f"Có {len(unnamed_cols)}/{len(columns)} cột chưa có tên tiêu đề rõ ràng",
                "detail": "Dấu hiệu file Excel có nhiều dòng tiêu đề hoặc gộp ô (merge cells). Hãy giữ đúng 1 dòng tiêu đề duy nhất ở hàng đầu rồi tải lại.",
                "fixable": False,
                "count": len(unnamed_cols),
            }
        )

    total_cells = max(1, row_count * max(1, len(columns)))
    overall_missing_rate = total_missing_cells / total_cells
    if len(columns) >= 2 and (
        overall_missing_rate >= 0.55 or len(empty_col_ids) > len(columns) * 0.5
    ):
        issues.append(
            {
                "code": "mostly_empty",
                "severity": "error",
                "title": f"Bảng bị trống quá nhiều ({round(overall_missing_rate * 100)}% ô trống)",
                "detail": "Kiểm tra lại định dạng bảng gốc, bỏ các dòng ghi chú/ô gộp thừa hoặc tách đúng vùng dữ liệu bảng phẳng.",
                "fixable": False,
                "count": total_missing_cells,
            }
        )

    pivot_cols = [
        c["id"]
        for c in columns
        if c["kind"] == "number" and PIVOT_COL_RE.match(normalize(c["name"]))
    ]
    if len(pivot_cols) >= 4 and len(pivot_cols) >= len(columns) * 0.5:
        issues.append(
            {
                "code": "pivot_like",
                "severity": "error",
                "title": f"Bảng có {len(pivot_cols)} cột theo kỳ giống dạng bảng ngang (Pivot)",
                "detail": "Dữ liệu đang trải các tháng/quý/năm thành nhiều cột ngang. Hãy chuyển về dạng dọc (cột Kỳ + cột Giá trị) để vẽ xu hướng và lọc theo thời gian chính xác.",
                "fixable": False,
                "count": len(pivot_cols),
            }
        )

    # Fixable (Yellow) table-level issues
    if total_row_rids:
        issues.append(
            {
                "code": "total_row",
                "severity": "warning",
                "title": f"Phát hiện {len(total_row_rids)} dòng giống dòng Tổng cộng / Total ở cuối bảng",
                "detail": "Nếu giữ dòng Tổng cộng, phép tính tổng (SUM) sẽ bị cộng gấp đôi.",
                "fixable": True,
                "count": len(total_row_rids),
            }
        )
    if empty_rows:
        issues.append(
            {
                "code": "empty_rows",
                "severity": "warning",
                "title": f"Có {empty_rows:,} dòng trống hoàn toàn",
                "detail": "Nên loại bỏ để không làm sai lệch phép đếm dòng.",
                "fixable": True,
                "count": empty_rows,
            }
        )
    if duplicate_rows:
        issues.append(
            {
                "code": "duplicate_rows",
                "severity": "warning",
                "title": f"Có {duplicate_rows:,} dòng trùng lặp hoàn toàn",
                "detail": "Kiểm tra xem dữ liệu có bị xuất trùng hay không. Có thể bật khử dòng trùng lặp.",
                "fixable": True,
                "count": duplicate_rows,
            }
        )
    if total_na_tokens:
        issues.append(
            {
                "code": "na_tokens",
                "severity": "warning",
                "title": f"Có {total_na_tokens:,} ô chứa chuỗi rỗng dạng 'N/A', 'null', '-'",
                "detail": "Các chuỗi này đang bị tính như một nhóm văn bản bình thường thay vì ô trống.",
                "fixable": True,
                "count": total_na_tokens,
            }
        )
    if total_whitespace:
        issues.append(
            {
                "code": "extra_whitespace",
                "severity": "warning",
                "title": f"Có {total_whitespace:,} ô thừa khoảng trắng",
                "detail": "Khoảng trắng thừa ở đầu/cuối dễ làm tách nhóm sai hoặc không khớp khóa khi nối bảng.",
                "fixable": True,
                "count": total_whitespace,
            }
        )
    if empty_col_ids and len(empty_col_ids) <= len(columns) * 0.5:
        issues.append(
            {
                "code": "empty_columns",
                "severity": "warning",
                "title": f"Có {len(empty_col_ids)} cột trống hoàn toàn",
                "detail": "Có thể loại bỏ các cột không có dữ liệu cho bảng gọn hơn.",
                "fixable": True,
                "count": len(empty_col_ids),
            }
        )

    # Build suggested 1-click recipe from fixable issues
    suggested = CleaningRecipe(
        drop_empty_rows=empty_rows > 0,
        drop_total_rows=len(total_row_rids) > 0,
        deduplicate=duplicate_rows > 0,
        normalize_na=total_na_tokens > 0 or bool(suggested_casts),
        trim_text=total_whitespace > 0 or bool(unify_case_cols),
        unify_case=unify_case_cols,
        drop_empty_columns=bool(empty_col_ids) and len(empty_col_ids) < len(columns),
        cast_columns=suggested_casts,
    )
    has_fixable = any(i["fixable"] for i in issues)
    has_error = any(i["severity"] == "error" for i in issues)

    # Compute readiness score (0..100) and status
    score = 100
    for issue in issues:
        if issue["severity"] == "error":
            score -= 35
        elif issue["severity"] == "warning":
            score -= 10
        else:
            score -= 4
    score = max(10, min(100, score))

    if has_error:
        status = "blocked"
        summary = "Cần chỉnh nhẹ cấu trúc file gốc trước khi phân tích để tránh sai lệch."
    elif has_fixable:
        status = "needs_cleaning"
        fix_count = sum(1 for i in issues if i["fixable"])
        summary = f"Phát hiện {fix_count} điểm cần làm sạch nhẹ — hệ thống có thể tự tối ưu chỉ với 1 bấm."
    else:
        status = "ready"
        summary = "Bảng đạt chuẩn, sẵn sàng phân tích và tạo dashboard."

    quality = {
        "status": status,
        "score": score,
        "summary": summary,
        "duplicate_rows": duplicate_rows,
        "empty_rows": empty_rows,
        "total_rows_flagged": len(total_row_rids),
        "missing_rate": round(overall_missing_rate * 100, 1),
        "issues": issues,
        "suggested_recipe": suggested.model_dump() if has_fixable else None,
    }
    return row_count, columns, quality


def _unify_case_series(series: pd.Series) -> pd.Series:
    """Map case/whitespace variants to the most frequent spelling in the column."""
    s = series.astype("string")
    non_null = s.dropna()
    if non_null.empty:
        return s
    trimmed = non_null.str.strip().str.replace(r"\s+", " ", regex=True)
    counts = trimmed.value_counts()
    canonical: dict[str, str] = {}
    for val in counts.index:
        key = val.lower()
        if key not in canonical:
            canonical[key] = val
    mapped = s.str.strip().str.replace(r"\s+", " ", regex=True)
    return mapped.map(lambda v: canonical.get(v.lower(), v) if pd.notna(v) else pd.NA).astype("string")


def apply_recipe(path, table: dict, recipe: CleaningRecipe, protected_col_ids: set[str] | None = None) -> dict:
    """Re-build `records` from immutable `raw_records` in DuckDB using `recipe`, returning updated table metadata."""
    protected_col_ids = protected_col_ids or set()
    tid = table["id"]
    col_labels = table.get("raw_columns") or {
        c["id"].split(".")[1]: c["name"] for c in table["columns"]
    }
    existing_cols = {c["id"]: c for c in table["columns"]}

    with duckdb.connect(str(path)) as con:
        existing_tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        if "raw_records" not in existing_tables:
            con.execute("CREATE TABLE raw_records AS SELECT * FROM records")

        raw_df = con.execute("SELECT * EXCLUDE(_rid) FROM raw_records").df()
        df = raw_df.copy()

        # 1. Trim whitespace & normalize NA tokens on string/object columns
        if recipe.trim_text or recipe.normalize_na:
            for col in df.columns:
                if pd.api.types.is_string_dtype(df[col]) or df[col].dtype == object:
                    s = df[col].astype("string")
                    if recipe.trim_text:
                        s = s.str.strip().str.replace(r"  +", " ", regex=True)
                    if recipe.normalize_na:
                        mask = s.isna() | s.str.strip().str.lower().isin(NA_SQL_LITERALS)
                        s = s.mask(mask, pd.NA)
                    df[col] = s

        # 2. Drop completely empty rows
        if recipe.drop_empty_rows and not df.empty:
            non_empty = pd.Series(False, index=df.index)
            for col in df.columns:
                s = df[col]
                if pd.api.types.is_string_dtype(s) or s.dtype == object:
                    non_empty = non_empty | (s.notna() & (s.astype(str).str.strip() != ""))
                else:
                    non_empty = non_empty | s.notna()
            df = df.loc[non_empty]

        # 3. Drop total/subtotal rows near the bottom
        if recipe.drop_total_rows and len(df) >= 3:
            drop_indices = []
            for idx in df.index[-5:]:
                row_vals = df.loc[idx].tolist()
                first_non_null = next(
                    (v for v in row_vals if pd.notna(v) and str(v).strip() != ""), None
                )
                if first_non_null is not None and _is_total_marker(first_non_null):
                    drop_indices.append(idx)
            if drop_indices:
                df = df.drop(index=drop_indices)

        # 4. Column casts (number / date / category)
        for cid, target_kind in recipe.cast_columns.items():
            if not cid.startswith(tid + "."):
                continue
            slot = cid.split(".")[1]
            if slot not in df.columns:
                continue
            if target_kind == "number":
                parsed, _, _ = clean_numeric_series(df[slot])
                df[slot] = parsed
            elif target_kind == "date":
                parsed, _, _ = clean_date_series(df[slot])
                df[slot] = parsed
            elif target_kind == "category":
                s = df[slot].astype("string").str.strip()
                # Clean trailing .0 when converting integer-like floats to key strings
                s = s.str.replace(r"\.0$", "", regex=True)
                s = s.mask(s == "", pd.NA)
                df[slot] = s

        # 5. Unify case variants on selected category columns
        for cid in recipe.unify_case:
            if not cid.startswith(tid + "."):
                continue
            slot = cid.split(".")[1]
            if slot in df.columns and (
                pd.api.types.is_string_dtype(df[slot]) or df[slot].dtype == object
            ):
                df[slot] = _unify_case_series(df[slot])

        # 6. Deduplicate (full row or by specific key column)
        if recipe.deduplicate and not df.empty:
            df = df.drop_duplicates()
        if recipe.deduplicate_key:
            key_cid = recipe.deduplicate_key
            if key_cid.startswith(tid + "."):
                slot = key_cid.split(".")[1]
                if slot in df.columns:
                    df = df[df[slot].notna()]
                    if pd.api.types.is_string_dtype(df[slot]) or df[slot].dtype == object:
                        df = df[df[slot].astype(str).str.strip() != ""]
                    df = df.drop_duplicates(subset=[slot], keep="last")

        # 7. Drop completely empty columns (never drop protected columns or leave 0 columns)
        if recipe.drop_empty_columns and len(df.columns) > 1:
            keep = []
            for slot in df.columns:
                cid = f"{tid}.{slot}"
                if cid in protected_col_ids or df[slot].notna().any():
                    keep.append(slot)
            if keep:
                df = df[keep]

        if df.empty:
            raise ValueError("Sau khi áp dụng quy tắc làm sạch, bảng không còn dòng nào.")

        # Rewrite active `records` table while keeping `raw_records` intact
        con.register("cleaned_frame", df)
        con.execute("CREATE OR REPLACE TABLE records AS SELECT row_number() over () AS _rid, * FROM cleaned_frame")
        con.unregister("cleaned_frame")

        row_count, columns, quality = inspect_duckdb_table(con, tid, col_labels, existing_cols)

    updated = {
        **table,
        "rows": row_count,
        "columns": columns,
        "raw_columns": col_labels,
        "quality": quality,
        "recipe": recipe.model_dump(),
    }
    return updated
