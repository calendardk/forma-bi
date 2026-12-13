"""Workspace-scoped retrieval. Fuse FTS5/BM25 and multilingual dense nearest neighbours."""

import logging
import os
import re
import sqlite3
import unicodedata
from functools import lru_cache
from threading import Lock

import numpy as np

logger = logging.getLogger(__name__)
model = None
state = "loading"
lock = Lock()
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Bilingual glossary for the sample only. User-created workspaces own their aliases.
OLIST_TERMS = {
    "gmv": ["gross merchandise value", "merchandise total"],
    "orders": ["orders", "order count", "total orders"],
    "customers": ["unique buyers", "distinct customers"],
    "avg_order_value": ["average order value"],
    "items": ["items purchased", "item count"],
    "freight": ["shipping cost", "freight charges"],
    "products": ["distinct products", "unique product count"],
    "late_rate": [
        "late delivery rate",
        "percentage of late orders",
        "delivered late",
        "after the promised date",
        "received after the estimated delivery date",
    ],
    "avg_delivery_days": ["average delivery time", "average shipping time"],
    "avg_review": ["average rating", "mean review score"],
    "low_review_rate": ["low rating percentage", "negative review rate"],
    "cancel_rate": ["cancellation rate", "percentage of canceled orders"],
    "delivered_orders": ["delivered orders", "completed deliveries"],
}


def terms(space, m):
    extra = OLIST_TERMS.get(m["id"], []) if space.id == "olist" else []
    return [m["title"], *m["aliases"].split(","), *extra]


def normalize(text):
    clean = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return " ".join(
        re.findall(r"[a-z0-9]+", "".join(c for c in clean if unicodedata.category(c) != "Mn"))
    )


def load_model():
    global model, state
    if os.getenv("FORMA_VECTOR", "1") == "0":
        state = "off"
        return
    try:
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(2)
        model = SentenceTransformer(MODEL, local_files_only=True, device="cpu")
        state = "ready"
    except Exception as exc:  # noqa: BLE001 - optional model must never block lexical search
        state = "unavailable"
        logger.warning("Vector model unavailable (%s). Falling back to BM25.", type(exc).__name__)


def knowledge(space):
    data = space.config
    pieces = []
    for m in data["metrics"]:
        body = " · ".join(t.strip() for t in terms(space, m) if t.strip()) + "\n" + m["description"]
        pieces.append((m["title"], body, "metric", m["id"]))
    for t in data["tables"]:
        if p := t.get("profile"):
            labels = {c["id"]: c["name"] for source in data["tables"] for c in source["columns"]}
            labels.update({m["id"]: m["title"] for m in data["metrics"]})
            grain = p["grain"] or "chưa mô tả từng dòng"
            metric = labels.get(p["metric"], "Số dòng")
            axes = ", ".join(labels[k] for k in (p["time"], p["group"], p["secondary"]) if k in labels)
            body = f"Mỗi dòng · {grain}. Chỉ số · {metric}. Phân tích theo {axes or 'toàn bảng'}."
            pieces.append((t["name"], body, "table", t["id"]))
        for i in range(0, len(t["columns"]), 16):
            body = ", ".join(
                c["name"]
                + " ("
                + c["kind"]
                + (": " + c["description"][:80] if c.get("description") else "")
                + ")"
                for c in t["columns"][i : i + 16]
            )
            pieces.append((t["name"], body, "table", t["id"]))
    for d in data["docs"]:
        for part in re.split(r"(?m)^#{1,4}\s+", d["text"]):
            for start in range(0, len(part), 490):
                text = part[start : start + 560].strip()
                if text:
                    pieces.append((d["title"], text, "doc", d["id"]))
    return tuple(pieces)


@lru_cache(maxsize=6)
def vectors(space_id, texts):
    return model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)


def search(space, query, limit=5):
    pieces = knowledge(space)
    if not pieces:
        return []
    texts = tuple(title + " " + body for title, body, *_ in pieces)
    skip = {
        "toi",
        "minh",
        "voi",
        "nhung",
        "cua",
        "la",
        "cho",
        "bao",
        "nhieu",
        "gi",
        "va",
        "hay",
        "ve",
        "theo",
        "cac",
        "mot",
        "tai",
        "thi",
    }
    words = list(dict.fromkeys(w for w in normalize(query).split() if w not in skip))[:40]
    score = {}
    if words:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE idx USING fts5(body)")
            conn.executemany(
                "INSERT INTO idx(rowid,body) VALUES(?,?)", enumerate(normalize(x) for x in texts)
            )
            expr = " OR ".join('"' + word + '"' for word in words)
            ids = conn.execute(
                "SELECT rowid FROM idx WHERE idx MATCH ? ORDER BY bm25(idx) LIMIT 20", (expr,)
            )
            for pos, (i,) in enumerate(ids):
                score[i] = 1 / (12 + pos)
        finally:
            conn.close()
    if state == "ready":
        with lock:
            embeddings = vectors(space.id, texts)
            needle = model.encode([query], normalize_embeddings=True, show_progress_bar=False)[0]
        sim = embeddings @ needle
        for pos, i in enumerate(np.argsort(-sim)[:20]):
            if sim[i] > 0.22:
                score[int(i)] = score.get(i, 0) + 1 / (12 + pos)
    query_norm = " " + normalize(query) + " "
    for i, m in enumerate(space.config["metrics"]):
        # Longer exact phrases carry more information than generic nouns such as 'orders'.
        matches = [
            normalize(t)
            for t in terms(space, m)
            if t.strip() and " " + normalize(t) + " " in query_norm
        ]
        if matches:
            specificity = max(len(t.split()) for t in matches)
            score[i] = score.get(i, 0) + min(0.36, 0.06 + 0.07 * specificity)
    return [
        {
            "title": pieces[i][0],
            "text": pieces[i][1],
            "kind": pieces[i][2],
            "id": pieces[i][3],
            "rank": pos + 1,
        }
        for pos, i in enumerate(sorted(score, key=score.get, reverse=True)[:limit])
    ]
