"""Multi-CSV relationship discovery (Value Overlap on DuckDB) and split-file Union detection."""

import re
from collections import defaultdict

import pandas as pd

from . import analytics, ingest, profiles, quality
from .rag import normalize

NON_KEY_ROLES = {"date", "amount", "quantity", "average", "rate", "snapshot", "empty"}
DESC_RE = re.compile(
    r"\b(description|address|comment|ghi chu|dia chi|mo ta|noi dung|note|message|review|title)\b",
    re.IGNORECASE,
)


def _norm_col_tokens(name: str) -> set[str]:
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name))
    return set(normalize(raw).split())


def _table_stem(name: str) -> str:
    norm = normalize(re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name)))
    # Strip trailing plural 's' for simple matching (customers -> customer)
    parts = [p[:-1] if len(p) > 3 and p.endswith("s") else p for p in norm.split()]
    return " ".join(parts)


def _name_similarity(table_a: str, col_a: str, table_b: str, col_b: str) -> float:
    na = normalize(re.sub(r"([a-z])([A-Z])", r"\1 \2", col_a))
    nb = normalize(re.sub(r"([a-z])([A-Z])", r"\1 \2", col_b))
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    stem_b = _table_stem(table_b)
    # e.g. orders.customer_id -> customers.id  OR  don_hang.ma_kh -> khach_hang.ma
    if nb in ("id", "ma", "code", "key") and stem_b:
        if any(tok in na for tok in stem_b.split() if len(tok) >= 2):
            return 0.92
    if na in ("id", "ma", "code", "key") and _table_stem(table_a):
        if any(tok in nb for tok in _table_stem(table_a).split() if len(tok) >= 2):
            return 0.7
    ta, tb = _norm_col_tokens(col_a), _norm_col_tokens(col_b)
    # Shared meaningful tokens beyond generic 'id'/'ma'
    meaningful = (ta & tb) - {"id", "ma", "code", "key", "so"}
    if meaningful:
        return min(0.85, 0.55 + 0.15 * len(meaningful))
    if (ta & {"id", "ma", "code", "key"}) and (tb & {"id", "ma", "code", "key"}):
        return 0.35
    return 0.0


def _is_key_candidate(col: dict, table: dict) -> bool:
    if col["kind"] == "date" or not col["distinct"]:
        return False
    role = col.get("role") or profiles.meaning(col)
    if role in NON_KEY_ROLES:
        return False
    if DESC_RE.search(normalize(col["name"])):
        return False
    # Reject floating-point measurements (non-integer min/max; never check median since median of even integers can be .5)
    if col["kind"] == "number":
        for k in ("min", "max"):
            v = col.get(k)
            if v is not None and abs(v - round(v)) > 1e-6:
                return False
    return True


def _connected_pairs(links: list[dict]) -> set[tuple[str, str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    for link in links:
        a, b = analytics.table_of(link["many"]), analytics.table_of(link["one"])
        adj[a].add(b)
        adj[b].add(a)
    connected = set()
    for start in list(adj):
        visited = {start}
        stack = [start]
        while stack:
            cur = stack.pop()
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        for node in visited:
            if node != start:
                connected.add((min(start, node), max(start, node)))
    return connected


def _pair_overlap(
    space_id: str, ta_id: str, ca_slot: str, tb_id: str, cb_slot: str
) -> tuple[int, int, int, int]:
    """Compute value overlap between ta.ca (many) and tb.cb (one) using normalized string keys."""
    sql = (
        f"WITH a_vals AS ("
        f"  SELECT REGEXP_REPLACE(TRIM(CAST({ca_slot} AS VARCHAR)), '\\.0$', '') AS k, COUNT(*) AS cnt "
        f"  FROM {ta_id}.records WHERE {ca_slot} IS NOT NULL AND TRIM(CAST({ca_slot} AS VARCHAR)) <> '' "
        f"  GROUP BY 1"
        f"), b_vals AS ("
        f"  SELECT DISTINCT REGEXP_REPLACE(TRIM(CAST({cb_slot} AS VARCHAR)), '\\.0$', '') AS k "
        f"  FROM {tb_id}.records WHERE {cb_slot} IS NOT NULL AND TRIM(CAST({cb_slot} AS VARCHAR)) <> ''"
        f") "
        f"SELECT "
        f"  (SELECT COUNT(*) FROM a_vals), "
        f"  COALESCE((SELECT SUM(cnt) FROM a_vals), 0), "
        f"  COALESCE(SUM(CASE WHEN b_vals.k IS NOT NULL THEN 1 ELSE 0 END), 0), "
        f"  COALESCE(SUM(CASE WHEN b_vals.k IS NOT NULL THEN a_vals.cnt ELSE 0 END), 0) "
        f"FROM a_vals LEFT JOIN b_vals ON a_vals.k = b_vals.k"
    )
    with analytics.reader(space_id, [ta_id, tb_id]) as db:
        row = db.execute(sql).fetchone()
    return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0), int(row[3] or 0)


def discover_relationships(ws) -> list[dict]:
    """Suggest N->1 and 1->1 links across tables using SQL FKs + DuckDB Value Overlap."""
    tables = ws.config["tables"]
    if len(tables) < 2:
        return []

    by_id = {t["id"]: t for t in tables}
    cols_by_id = {c["id"]: (t, c) for t in tables for c in t["columns"]}
    blocked_pairs = _connected_pairs(ws.config["links"])
    suggestions: dict[tuple[str, str], dict] = {}

    def record(item: dict):
        pair_key = (
            min(item["many"], item["one"]),
            max(item["many"], item["one"]),
        )
        prev = suggestions.get(pair_key)
        if prev is None or item["confidence"] > prev["confidence"]:
            suggestions[pair_key] = item

    # 1. Explicit foreign keys captured from SQLite / PostgreSQL / MySQL
    for t in tables:
        for fk in t.get("foreign_keys", []):
            many_id, one_id = fk["many"], fk["one"]
            if many_id not in cols_by_id or one_id not in cols_by_id:
                continue
            ta, ca = cols_by_id[many_id]
            tb, cb = cols_by_id[one_id]
            pair = (min(ta["id"], tb["id"]), max(ta["id"], tb["id"]))
            if pair in blocked_pairs:
                continue
            a_dist, a_non_null, matched_dist, matched_rows = _pair_overlap(
                ws.id, ta["id"], ca["id"].split(".")[1], tb["id"], cb["id"].split(".")[1]
            )
            if not matched_rows:
                continue
            one_dups = max(0, tb["rows"] - cb["missing"] - cb["distinct"])
            one_needs_dedup = bool(cb["missing"] or one_dups)
            match_rate = round(matched_rows / max(1, ta["rows"]), 4)
            is_one_to_one = (
                ca["missing"] == 0
                and ca["distinct"] == ta["rows"]
                and cb["missing"] == 0
                and cb["distinct"] == tb["rows"]
            )
            record(
                {
                    "many": many_id,
                    "one": one_id,
                    "many_table": ta["name"],
                    "many_column": ca["name"],
                    "one_table": tb["name"],
                    "one_column": cb["name"],
                    "cardinality": "1:1" if is_one_to_one else "N:1",
                    "confidence": 0.99,
                    "matched_rows": matched_rows,
                    "total_many_rows": ta["rows"],
                    "match_rate": match_rate,
                    "source": "foreign_key",
                    "type_mismatch": ca["kind"] != cb["kind"],
                    "one_needs_dedup": one_needs_dedup,
                    "one_duplicates": one_dups,
                    "one_missing": cb["missing"],
                    "reason": f"Khóa ngoại SQL · khớp {round(match_rate * 100, 1)}% dòng",
                }
            )

    # 2. Value-Overlap discovery across all unlinked table pairs (works for arbitrary CSVs)
    pk_candidates: dict[str, list[dict]] = {}
    fk_candidates: dict[str, list[dict]] = {}
    for t in tables:
        pks = []
        fks = []
        for c in t["columns"]:
            if not _is_key_candidate(c, t):
                continue
            fks.append(c)
            non_null = max(1, t["rows"] - c["missing"])
            dups = max(0, non_null - c["distinct"])
            uniqueness = c["distinct"] / non_null
            missing_rate = c["missing"] / max(1, t["rows"])
            small_ok = t["rows"] <= 20 and dups <= 1 and c["missing"] <= 1 and uniqueness >= 0.7
            if (uniqueness >= 0.95 and missing_rate <= 0.05) or small_ok:
                pks.append(c)
        pk_candidates[t["id"]] = pks
        fk_candidates[t["id"]] = fks

    for tb in tables:
        for cb in pk_candidates[tb["id"]]:
            for ta in tables:
                if ta["id"] == tb["id"]:
                    continue
                pair = (min(ta["id"], tb["id"]), max(ta["id"], tb["id"]))
                if pair in blocked_pairs:
                    continue
                for ca in fk_candidates[ta["id"]]:
                    # Quick cardinality guard: many-side distinct should not drastically exceed one-side
                    if ca["distinct"] > max(cb["distinct"] * 1.25, cb["distinct"] + 5):
                        continue
                    sim = _name_similarity(ta["name"], ca["name"], tb["name"], cb["name"])
                    both_keyish = quality.is_identifier_name(ca["name"]) or quality.is_identifier_name(
                        cb["name"]
                    )
                    # Skip unrelated low-cardinality pairs with no name similarity
                    if sim == 0 and not both_keyish and cb["distinct"] < 3:
                        continue
                    # Avoid redundant checks if already recorded as SQL FK
                    existing = suggestions.get((min(ca["id"], cb["id"]), max(ca["id"], cb["id"])))
                    if existing and existing["source"] == "foreign_key":
                        continue

                    a_dist, a_non_null, matched_dist, matched_rows = _pair_overlap(
                        ws.id, ta["id"], ca["id"].split(".")[1], tb["id"], cb["id"].split(".")[1]
                    )
                    if not a_dist or not matched_dist or not matched_rows:
                        continue
                    dist_contain = matched_dist / a_dist
                    row_match = matched_rows / max(1, a_non_null)
                    if dist_contain < 0.5:
                        continue
                    if a_dist <= 2 and sim == 0 and not both_keyish:
                        continue
                    # Guard against generic 1-2 word strings accidentally overlapping small tables
                    if cb["distinct"] <= 3 and sim == 0 and dist_contain < 1.0:
                        continue

                    confidence = round(0.55 * dist_contain + 0.25 * row_match + 0.20 * sim, 3)
                    if confidence < 0.58:
                        continue

                    one_dups = max(0, tb["rows"] - cb["missing"] - cb["distinct"])
                    one_needs_dedup = bool(cb["missing"] or one_dups)
                    is_one_to_one = (
                        ca["missing"] == 0
                        and ca["distinct"] == ta["rows"]
                        and cb["missing"] == 0
                        and cb["distinct"] == tb["rows"]
                    )
                    # For 1:1, prefer placing the table with more rows (or more columns) on the many/fact side
                    if is_one_to_one and tb["rows"] > ta["rows"]:
                        continue

                    source = "column_name" if sim >= 0.99 else "value_overlap"
                    parts = [f"Khớp {round(row_match * 100, 1)}% dòng ({matched_rows:,}/{ta['rows']:,})"]
                    if sim >= 0.99:
                        parts.append("trùng tên cột")
                    elif sim >= 0.7:
                        parts.append("tên cột tương đồng")
                    else:
                        parts.append("tự dò theo giá trị thực tế")
                    if ca["kind"] != cb["kind"]:
                        parts.append("lệch kiểu dữ liệu")
                    if one_needs_dedup:
                        parts.append("phía 1 có dòng trùng/trống")

                    record(
                        {
                            "many": ca["id"],
                            "one": cb["id"],
                            "many_table": ta["name"],
                            "many_column": ca["name"],
                            "one_table": tb["name"],
                            "one_column": cb["name"],
                            "cardinality": "1:1" if is_one_to_one else "N:1",
                            "confidence": confidence,
                            "matched_rows": matched_rows,
                            "total_many_rows": ta["rows"],
                            "match_rate": round(matched_rows / max(1, ta["rows"]), 4),
                            "source": source,
                            "type_mismatch": ca["kind"] != cb["kind"],
                            "one_needs_dedup": one_needs_dedup,
                            "one_duplicates": one_dups,
                            "one_missing": cb["missing"],
                            "reason": " · ".join(parts),
                        }
                    )

    # Keep at most one best suggestion per table pair
    by_table_pair: dict[tuple[str, str], dict] = {}
    for item in suggestions.values():
        tp = (
            min(analytics.table_of(item["many"]), analytics.table_of(item["one"])),
            max(analytics.table_of(item["many"]), analytics.table_of(item["one"])),
        )
        if tp not in by_table_pair or item["confidence"] > by_table_pair[tp]["confidence"]:
            by_table_pair[tp] = item

    ranked = sorted(
        by_table_pair.values(),
        key=lambda x: (x["source"] == "foreign_key", x["confidence"], x["matched_rows"]),
        reverse=True,
    )
    return ranked[:15]


def detect_union_candidates(tables: list[dict]) -> list[dict]:
    """Find groups of tables with >=85% identical normalized column names (e.g. monthly CSV splits)."""
    if len(tables) < 2:
        return []
    sigs = [
        (t, {normalize(c["name"]) for c in t["columns"] if normalize(c["name"])})
        for t in tables
        if len(t["columns"]) >= 2
    ]
    used: set[str] = set()
    groups = []
    for i, (t1, s1) in enumerate(sigs):
        if t1["id"] in used or not s1:
            continue
        group = [t1]
        common = set(s1)
        for t2, s2 in sigs[i + 1 :]:
            if t2["id"] in used or not s2:
                continue
            jaccard = len(s1 & s2) / len(s1 | s2)
            if jaccard >= 0.85:
                group.append(t2)
                common &= s2
        if len(group) >= 2:
            for t in group:
                used.add(t["id"])
            # Derive clean suggested name from common prefix
            names = [t["name"] for t in group]
            prefix = names[0]
            for nm in names[1:]:
                j = 0
                while j < min(len(prefix), len(nm)) and prefix[j].lower() == nm[j].lower():
                    j += 1
                prefix = prefix[:j]
            prefix = re.sub(r"[\s_\-.(]+$", "", prefix).strip()
            suggested_name = (prefix + " (gộp)") if len(prefix) >= 2 else (names[0] + " (gộp)")
            groups.append(
                {
                    "table_ids": [t["id"] for t in group],
                    "table_names": names,
                    "common_columns": sorted(common),
                    "suggested_name": suggested_name[:100],
                    "total_rows": sum(t["rows"] for t in group),
                }
            )
    return groups


def union_tables(ws_id: str, tables: list[dict], name: str) -> dict:
    """Vertically combine multiple compatible tables into one materialized table with source column."""
    if len(tables) < 2:
        raise ValueError("Cần chọn ít nhất 2 bảng để gộp.")
    frames = []
    canonical_names: dict[str, str] = {}
    for t in tables:
        tid = t["id"]
        with analytics.reader(ws_id, [tid]) as db:
            df = db.execute(f"SELECT * EXCLUDE(_rid) FROM {tid}.records").df()
        slot_to_label = {c["id"].split(".")[1]: c["name"] for c in t["columns"]}
        renamed = []
        for slot in df.columns:
            label = slot_to_label.get(slot, slot)
            norm = normalize(label)
            if norm and norm in canonical_names:
                renamed.append(canonical_names[norm])
            else:
                if norm:
                    canonical_names[norm] = label
                renamed.append(label)
        df.columns = renamed
        if "Nguồn dữ liệu" not in df.columns:
            df["Nguồn dữ liệu"] = t["name"]
        frames.append(df)

    combined = pd.concat(frames, ignore_index=True)
    if len(combined) > ingest.MAX_ROWS:
        raise ValueError("Bảng sau khi gộp vượt giới hạn 500.000 dòng.")
    origin = "Gộp từ " + ", ".join(t["name"] for t in tables[:4]) + (
        f" (+{len(tables) - 4})" if len(tables) > 4 else ""
    )
    return ingest.materialize(ws_id, name, combined, origin[:140])
