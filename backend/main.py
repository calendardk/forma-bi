"""Forma BI. Local, single-user server for the React build and JSON APIs."""

import io
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread
from typing import Annotated, Literal
from urllib.parse import urlsplit

import duckdb
from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi import Query as Param
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import analytics, assistant, ingest, profiles, quality, rag, relations, samples, secrets_store
from .db import (
    DATA,
    ROOT,
    Workspace,
    commit,
    create_space,
    public,
    require_space,
    session,
    summarize,
    uid,
)
from .models import (
    Board,
    CleaningRecipe,
    ColumnMetaPatch,
    DbInspect,
    Document,
    Metric,
    Payload,
    Query,
    Question,
    Relation,
    Snapshot,
    SpaceInput,
    UnionRequest,
)


@asynccontextmanager
async def lifespan(app):
    samples.initialize()
    Thread(target=rag.load_model, daemon=True).start()
    yield


app = FastAPI(title="Forma BI", lifespan=lifespan, docs_url="/api/docs", redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
DB = Annotated[Session, Depends(session)]
MEDIA = DATA / "media"
MEDIA.mkdir(exist_ok=True)


@app.middleware("http")
async def local_browser(request: Request, call_next):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Chỉ phục vụ trình duyệt cùng nguồn."}, 403)
    if int(request.headers.get("content-length", "0")) > ingest.MAX_BYTES + 1048576:
        return JSONResponse({"detail": "Dung lượng tối đa mỗi lần nhập là 80 MB."}, 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception(request, exc):
    error = exc.errors()[0]
    return JSONResponse(
        {"detail": "Dữ liệu không hợp lệ ở " + str(error["loc"][-1]) + ". " + error["msg"]}, 422
    )


@app.exception_handler(ValueError)
async def invalid(request, exc):
    return JSONResponse({"detail": str(exc)[:400]}, 422)


@app.exception_handler(StaleDataError)
async def outdated(request, exc):
    return JSONResponse({"detail": "Workspace vừa được cập nhật. Tải lại trang rồi thử lại."}, 409)


@app.exception_handler(duckdb.Error)
async def db_error(request, exc):
    return JSONResponse(
        {"detail": "Không chạy được truy vấn. Kiểm tra kiểu cột, giá trị lọc hoặc giới hạn thời gian."},
        422,
    )


def status():
    return {
        "rag": rag.state,
        "providers": {p: bool(assistant.key_for(p)) for p in ["openai", "gemini"]},
        "persisted": {p: secrets_store.has_persisted_key(p) for p in ["openai", "gemini"]},
        "models": {p: assistant.model_for(p) for p in ["openai", "gemini"]},
        "active_provider": assistant.active_provider(),
        "supports_secure_save": secrets_store.supports_secure_save(),
        "db": {s: bool(os.getenv("FORMA_" + s.upper() + "_URL")) for s in ("mysql", "postgresql")},
    }


@app.get("/api/status")
def get_status():
    return status()


class Key(Payload):
    provider: Literal["openai", "gemini"]
    key: SecretStr | None = None
    model: str | None = None
    persist: bool = False


@app.post("/api/key")
def set_key(p: Key):
    if p.key is not None:
        key = p.key.get_secret_value().strip()
        if len(key) > 1500 or "\n" in key or "\r" in key:
            raise ValueError("API key không hợp lệ.")
        assistant.keys[p.provider] = key
        if key:
            if p.persist:
                secrets_store.set_persisted_key(p.provider, key)
            secrets_store.set_active_provider(p.provider)
        else:
            secrets_store.set_persisted_key(p.provider, "")
            if not assistant.key_for(p.provider) and secrets_store.get_active_provider() == p.provider:
                secrets_store.set_active_provider("local")
    if p.model is not None:
        model = p.model.strip()
        if len(model) > 120 or "\n" in model or "\r" in model:
            raise ValueError("Tên model không hợp lệ.")
        assistant.models[p.provider] = model
        secrets_store.set_saved_model(p.provider, model)
    return status()


class ActiveProvider(Payload):
    provider: Literal["local", "openai", "gemini"]


@app.post("/api/provider")
def set_provider(p: ActiveProvider):
    secrets_store.set_active_provider(p.provider)
    return status()


class ProviderCheck(Payload):
    provider: Literal["openai", "gemini"]


@app.post("/api/key/test")
def check_key(p: ProviderCheck):
    return assistant.test_provider(p.provider)


@app.get("/api/spaces")
def spaces(db: DB):
    return [summarize(w) for w in db.scalars(select(Workspace))]


@app.post("/api/spaces")
def new_space(db: DB, p: SpaceInput):
    ws = create_space(p.name, p.cover)
    commit(db, ws)
    return public(ws)


@app.get("/api/spaces/{key}")
def details(key: str, db: DB):
    return public(require_space(db, key))


def add_tables(db, ws, sources):
    tables = ws.config["tables"].copy()
    original = len(tables)
    metadata = {}
    try:
        for origin, stream in sources:
            for name, frame in stream:
                if len(tables) >= ingest.MAX_TABLES:
                    raise ValueError("Mỗi workspace chứa tối đa 24 bảng.")
                if len(frame) > ingest.MAX_ROWS or len(frame.columns) > ingest.MAX_COLUMNS:
                    raise ValueError("Bảng vượt giới hạn 500.000 dòng hoặc 180 cột.")
                label = name
                i = 2
                while label in {t["name"] for t in tables}:
                    label = f"{name} ({i})"
                    i += 1
                tables.append(ingest.materialize(ws.id, label, frame, origin))
                if batch := frame.attrs.get("batch"):
                    metadata[(batch, name)] = (tables[-1], frame.attrs.get("refs", []))
        # Bind only imported names in this same SQL snapshot to generated field IDs.
        for (batch, _), (source, refs) in metadata.items():
            own = {c["name"]: c["id"] for c in source["columns"]}
            for src, parent, dest in refs:
                if (batch, parent) not in metadata or src not in own:
                    continue
                target = metadata[batch, parent][0]
                key = next((c["id"] for c in target["columns"] if c["name"] == dest), None)
                if key and target is not source:
                    source.setdefault("foreign_keys", []).append({"many": own[src], "one": key})
        if len(tables) == original:
            raise ValueError("Không có bảng dữ liệu đọc được.")
        commit(db, ws, tables=tables)
    except Exception as exc:
        db.rollback()
        for t in tables[original:]:
            ingest.table_path(ws.id, t["id"]).unlink(missing_ok=True)
        if isinstance(exc, (ValueError, StaleDataError)):
            raise
        raise HTTPException(
            422, "Không thể đọc nguồn. Kiểm tra định dạng, cấu trúc bảng hoặc kết nối."
        ) from exc
    return public(ws)


@app.post("/api/spaces/{key}/import")
def upload(key: str, db: DB, files: list[UploadFile]):
    ws = require_space(db, key)
    if sum(f.size or 0 for f in files) > ingest.MAX_BYTES:
        raise HTTPException(413, "Tổng dung lượng vượt quá 80 MB.")
    return add_tables(
        db,
        ws,
        (
            (Path(f.filename or "upload").name, ingest.read_tables(f.filename or "", f.file.read()))
            for f in files
        ),
    )


def _db_error_message(exc: Exception, url_str: str = "") -> str:
    msg = str(exc) or type(exc).__name__
    if url_str:
        msg = msg.replace(url_str, "[URL đã ẩn]")
    low = msg.lower()
    if any(k in low for k in ("access denied", "password authentication failed", "authentication failed")):
        return "Sai tài khoản hoặc mật khẩu cơ sở dữ liệu."
    if any(k in low for k in ("unknown database", "does not exist")):
        return "Không tìm thấy tên cơ sở dữ liệu trong URL."
    if any(k in low for k in ("timed out", "timeout", "can't connect", "connection refused", "getaddrinfo", "could not translate host")):
        return "Không kết nối được tới máy chủ SQL. Kiểm tra địa chỉ host, cổng (port), tường lửa hoặc Internet."
    return "Không thể kết nối cơ sở dữ liệu. Kiểm tra URL và tài khoản chỉ đọc."


@app.post("/api/sources/tables")
def inspect_db_tables(p: DbInspect):
    url_str = p.url.get_secret_value().strip() if p.url else ""
    try:
        return ingest.tables_of(p.source, url_str or None)
    except ValueError:
        raise
    except Exception as exc:
        raise HTTPException(422, _db_error_message(exc, url_str)) from exc


@app.get("/api/sources/{source}")
def list_tables(source: Literal["mysql", "postgresql"]):
    try:
        return ingest.tables_of(source)["tables"]
    except ValueError:
        raise
    except Exception as exc:
        raise HTTPException(422, _db_error_message(exc)) from exc


@app.post("/api/spaces/{key}/snapshot")
def copy_tables(key: str, db: DB, p: Snapshot):
    url_str = p.url.get_secret_value().strip() if p.url else ""
    parsed = ingest.parse_db_url(p.source, url_str or None)
    origin = f"{p.source} · {parsed.database}"
    try:
        return add_tables(
            db,
            require_space(db, key),
            [(origin, ingest.snapshot(p.source, p.names, url_str or None, p.row_limit))],
        )
    except ValueError:
        raise
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, _db_error_message(exc, url_str)) from exc


@app.get("/api/spaces/{key}/tables/{tid}")
def preview(key: str, tid: str, db: DB):
    return analytics.preview(require_space(db, key), tid)


@app.post("/api/spaces/{key}/tables/{tid}/analysis")
def suggest_analysis(key: str, tid: str, db: DB, p: profiles.Profile | None = None):
    ws = require_space(db, key)
    return profiles.preview(ws, profiles.table_for(ws, tid), p)


@app.post("/api/spaces/{key}/tables/{tid}/profile")
def save_profile(key: str, tid: str, p: profiles.Profile, db: DB):
    ws = require_space(db, key)
    table = profiles.table_for(ws, tid)
    profiles.preview(ws, table, p)
    tables = [{**t, "profile": p.model_dump()} if t["id"] == tid else t for t in ws.config["tables"]]
    commit(db, ws, tables=tables, default_table=tid)
    return public(ws)


def _protected_columns(ws):
    used = set()
    for link in ws.config["links"]:
        used.add(link["many"])
        used.add(link["one"])
    for m in ws.config["metrics"]:
        used.add(m["field"])
        if m.get("other"):
            used.add(m["other"])
        for f in m.get("filters", []):
            used.add(f["field"])
    for t in ws.config["tables"]:
        if p := t.get("profile"):
            for k in ("metric", "entity", "time", "group", "secondary"):
                if p.get(k) and "." in str(p[k]):
                    used.add(p[k])
    for b in ws.config["boards"]:
        for f in b.get("filters", []):
            used.add(f["field"])
        for w in b.get("widgets", []):
            if q := w.get("query"):
                if "." in str(q.get("metric", "")):
                    used.add(q["metric"])
                if q.get("dimension"):
                    used.add(q["dimension"])
                for f in q.get("filters", []):
                    used.add(f["field"])
    return used


@app.post("/api/spaces/{key}/tables/{tid}/clean")
def clean_table(key: str, tid: str, recipe: CleaningRecipe, db: DB):
    ws = require_space(db, key)
    table = profiles.table_for(ws, tid)
    protected = _protected_columns(ws)
    updated = quality.apply_recipe(ingest.table_path(ws.id, tid), table, recipe, protected)
    tables = [updated if t["id"] == tid else t for t in ws.config["tables"]]
    ws.config = {**ws.config, "tables": tables}
    # Refresh matched counts and ensure existing confirmed links remain valid
    refreshed_links = []
    for link in ws.config["links"]:
        if tid in (analytics.table_of(link["many"]), analytics.table_of(link["one"])):
            cols = analytics.catalog(ws)
            one_col = cols.get(link["one"])
            many_col = cols.get(link["many"])
            one_tbl = profiles.table_for(ws, analytics.table_of(link["one"]))
            if not one_col or not many_col:
                raise ValueError("Quy tắc làm sạch ảnh hưởng cột đang được dùng để liên kết bảng.")
            if one_col["kind"] != many_col["kind"]:
                raise ValueError("Đổi kiểu cột làm lệch kiểu với liên kết hiện có. Hãy gỡ liên kết hoặc đồng bộ cả hai bên.")
            if one_col["missing"] or one_col["distinct"] != one_tbl["rows"]:
                raise ValueError("Cột khóa phía 1 phải duy nhất và không trống cho liên kết hiện có.")
            a, b = analytics.table_of(link["many"]), analytics.table_of(link["one"])
            with analytics.reader(ws.id, [a, b]) as con:
                matched = con.execute(
                    f"SELECT count(*) FROM {a}.records {a} JOIN {b}.records {b} ON {link['many']}={link['one']}"
                ).fetchone()[0]
            refreshed_links.append({**link, "matched": int(matched)})
        else:
            refreshed_links.append(link)
    analytics.aggregate.cache_clear()
    analytics.aggregate_matrix.cache_clear()
    commit(db, ws, tables=tables, links=refreshed_links)
    return public(ws)


@app.post("/api/spaces/{key}/tables/{tid}/columns")
def update_column_meta(key: str, tid: str, patch: ColumnMetaPatch, db: DB):
    ws = require_space(db, key)
    table = profiles.table_for(ws, tid)
    valid_roles = {
        "",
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
    }
    if patch.role not in valid_roles:
        raise ValueError("Vai trò cột không hợp lệ.")
    found = False
    new_cols = []
    for c in table["columns"]:
        if c["id"] == patch.column_id:
            found = True
            updated_col = {**c}
            if patch.role:
                updated_col["role"] = patch.role
            else:
                updated_col.pop("role", None)
            if patch.description:
                updated_col["description"] = patch.description
            else:
                updated_col.pop("description", None)
            new_cols.append(updated_col)
        else:
            new_cols.append(c)
    if not found:
        raise ValueError("Cột không thuộc bảng này.")
    tables = [{**t, "columns": new_cols} if t["id"] == tid else t for t in ws.config["tables"]]
    commit(db, ws, tables=tables)
    return public(ws)


@app.delete("/api/spaces/{key}/tables/{tid}")
def remove_table(key: str, tid: str, db: DB):
    ws = require_space(db, key)
    profiles.table_for(ws, tid)
    if any(
        tid in (analytics.table_of(l["many"]), analytics.table_of(l["one"]))
        for l in ws.config["links"]
    ):
        raise ValueError("Bảng đang có liên kết. Hãy gỡ liên kết trong Mô hình dữ liệu trước.")
    if any(analytics.table_of(m["field"]) == tid for m in ws.config["metrics"]):
        raise ValueError("Bảng đang được dùng trong Chỉ số. Hãy sửa hoặc xóa chỉ số trước.")
    for board in ws.config["boards"]:
        for w in board.get("widgets", []):
            q = w.get("query") or {}
            if str(q.get("metric", "")).startswith(tid + ".") or str(
                q.get("dimension", "")
            ).startswith(tid + "."):
                raise ValueError(f"Bảng đang được dùng trên dashboard “{board['title']}”.")
    tables = [t for t in ws.config["tables"] if t["id"] != tid]
    changes = {"tables": tables}
    if ws.config.get("default_table") == tid:
        changes["default_table"] = ""
    analytics.aggregate.cache_clear()
    analytics.aggregate_matrix.cache_clear()
    commit(db, ws, **changes)
    ingest.table_path(ws.id, tid).unlink(missing_ok=True)
    return public(ws)


@app.get("/api/spaces/{key}/relations/suggestions")
def suggest_relations(key: str, db: DB):
    ws = require_space(db, key)
    return {
        "links": relations.discover_relationships(ws),
        "unions": relations.detect_union_candidates(ws.config["tables"]),
    }


@app.post("/api/spaces/{key}/tables/union")
def union_tables_endpoint(key: str, p: UnionRequest, db: DB):
    ws = require_space(db, key)
    selected = [profiles.table_for(ws, tid) for tid in dict.fromkeys(p.table_ids)]
    if len(selected) < 2:
        raise ValueError("Cần chọn ít nhất 2 bảng khác nhau để gộp.")
    existing_tables = ws.config["tables"].copy()
    if not p.remove_sources and len(existing_tables) >= ingest.MAX_TABLES:
        raise ValueError("Mỗi workspace chứa tối đa 24 bảng.")
    label = p.name
    i = 2
    existing_names = {t["name"] for t in existing_tables}
    while label in existing_names:
        label = f"{p.name} ({i})"
        i += 1
    merged = relations.union_tables(ws.id, selected, label)
    try:
        removed_ids = set()
        if p.remove_sources:
            protected_tids = {
                analytics.table_of(cid) for cid in _protected_columns(ws) if "." in cid
            }
            for t in selected:
                if t["id"] not in protected_tids:
                    removed_ids.add(t["id"])
        tables = [t for t in existing_tables if t["id"] not in removed_ids] + [merged]
        changes = {"tables": tables}
        if ws.config.get("default_table") in removed_ids:
            changes["default_table"] = merged["id"]
        analytics.aggregate.cache_clear()
        analytics.aggregate_matrix.cache_clear()
        commit(db, ws, **changes)
        for tid in removed_ids:
            ingest.table_path(ws.id, tid).unlink(missing_ok=True)
    except Exception:
        ingest.table_path(ws.id, merged["id"]).unlink(missing_ok=True)
        raise
    return public(ws)


@app.post("/api/spaces/{key}/tables/{tid}/ai-describe")
def ai_describe(key: str, tid: str, provider: Literal["openai", "gemini"], db: DB):
    ws = require_space(db, key)
    table = profiles.table_for(ws, tid)
    return assistant.ai_describe_table(ws, table, provider).model_dump()


@app.post("/api/spaces/{key}/links")
def add_link(key: str, p: Relation, db: DB):
    ws = require_space(db, key)
    tables = ws.config["tables"].copy()
    if p.auto_fix:
        cols = analytics.catalog(ws)
        left = analytics.check_field(cols, p.many)
        right = analytics.check_field(cols, p.one)
        a, b = analytics.table_of(left), analytics.table_of(right)
        protected = _protected_columns(ws)
        changed = False
        if cols[left]["kind"] != cols[right]["kind"]:
            for tid, cid in ((a, left), (b, right)):
                tbl = next(t for t in tables if t["id"] == tid)
                rec = CleaningRecipe(**(tbl.get("recipe") or {}))
                rec.cast_columns[cid] = "category"
                rec.trim_text = True
                updated = quality.apply_recipe(ingest.table_path(ws.id, tid), tbl, rec, protected)
                tables = [updated if t["id"] == tid else t for t in tables]
                changed = True
        one_tbl = next(t for t in tables if t["id"] == b)
        one_col = next(c for c in one_tbl["columns"] if c["id"] == right)
        if one_col["missing"] or one_col["distinct"] != one_tbl["rows"]:
            rec = CleaningRecipe(**(one_tbl.get("recipe") or {}))
            rec.deduplicate_key = right
            rec.trim_text = True
            updated = quality.apply_recipe(ingest.table_path(ws.id, b), one_tbl, rec, protected)
            tables = [updated if t["id"] == b else t for t in tables]
            changed = True
        if changed:
            ws.config = {**ws.config, "tables": tables}
            analytics.aggregate.cache_clear()
            analytics.aggregate_matrix.cache_clear()
    n = analytics.check_link(ws, p)
    link_entry = {"many": p.many, "one": p.one, "matched": n}
    commit(db, ws, tables=tables, links=[*ws.config["links"], link_entry])
    return public(ws)


@app.delete("/api/spaces/{key}/links/{field}")
def remove_link(key: str, field: str, db: DB, one: str):
    ws = require_space(db, key)
    links = [r for r in ws.config["links"] if (r["many"], r["one"]) != (field, one)]
    ws.config = {**ws.config, "links": links}
    for t in ws.config["tables"]:
        if t.get("profile"):
            profiles.validate(ws, t, profiles.Profile(**t["profile"]))
    for board in ws.config["boards"]:
        for w in board["widgets"]:
            if w["query"]:
                query = Query(**w["query"])
                query.filters.extend(Board(**board).filters)
                analytics.compile_plan(ws, query)
    commit(db, ws)
    return public(ws)


@app.post("/api/spaces/{key}/metrics")
def save_metric(key: str, db: DB, p: Metric):
    ws = require_space(db, key)
    metrics = ws.config["metrics"].copy()
    if p.id and not any(m["id"] == p.id for m in metrics):
        raise ValueError("Chỉ số không còn tồn tại.")
    p.id = p.id or uid()
    cols = analytics.catalog(ws)
    analytics.expression(p, cols)
    for f in p.filters:
        analytics.check_field(cols, f.field)
    metrics = [p.model_dump() if m["id"] == p.id else m for m in metrics]
    if not any(m["id"] == p.id for m in metrics):
        metrics.append(p.model_dump())
    for table in ws.config["tables"]:
        profile = table.get("profile")
        if profile and profile["metric"] == p.id and analytics.table_of(p.field) != table["id"]:
            raise ValueError("Chỉ số đang dùng trong cấu hình phân tích của bảng khác.")
    commit(db, ws, metrics=metrics)
    return public(ws)


@app.post("/api/spaces/{key}/query")
def run_query(key: str, db: DB, p: Query):
    return analytics.execute(require_space(db, key), p)


@app.post("/api/spaces/{key}/boards")
def save_board(key: str, db: DB, p: Board):
    ws = require_space(db, key)
    if len({w.id for w in p.widgets}) != len(p.widgets):
        raise ValueError("Mã biểu đồ bị trùng.")
    if p.id and not any(b["id"] == p.id for b in ws.config["boards"]):
        raise ValueError("Dashboard không tồn tại.")
    p.id = p.id or uid()
    for w in p.widgets:
        if w.query:
            q = w.query.model_copy(deep=True)
            q.filters.extend(p.filters)
            analytics.compile_plan(ws, q)
        if w.image and (w.image.startswith(".") or ".." in w.image):
            raise ValueError("Đường dẫn ảnh không hợp lệ.")
    commit(db, ws, boards=[p.model_dump()] + [b for b in ws.config["boards"] if b["id"] != p.id])
    return public(ws)


@app.delete("/api/spaces/{key}/boards/{bid}")
def remove_board(key: str, bid: str, db: DB):
    ws = require_space(db, key)
    commit(db, ws, boards=[b for b in ws.config["boards"] if b["id"] != bid])
    return public(ws)


@app.post("/api/spaces/{key}/image")
def upload_image(key: str, db: DB, file: UploadFile):
    require_space(db, key)
    content = file.file.read(5_000_001)
    ext = (
        "png"
        if content.startswith(b"\x89PNG\r\n\x1a\n")
        else "jpg"
        if content.startswith(b"\xff\xd8\xff")
        else "webp"
        if content[:4] == b"RIFF" and content[8:12] == b"WEBP"
        else None
    )
    if not ext or len(content) > 5_000_000:
        raise ValueError("Ảnh phải là PNG, JPEG hoặc WebP tối đa 5 MB.")
    filename = "user-" + uid() + "." + ext
    (MEDIA / filename).write_bytes(content)
    return {"file": filename}


def save_doc(ws, db, p):
    if len(p.text) + sum(len(d["text"]) for d in ws.config["docs"]) > 500000:
        raise ValueError("Kho tri thức cục bộ hỗ trợ tối đa 500.000 ký tự mỗi workspace.")
    commit(db, ws, docs=[*ws.config["docs"], dict(id=uid(), **p.model_dump())])
    return public(ws)


@app.post("/api/spaces/{key}/docs")
def add_doc(key: str, db: DB, p: Document):
    return save_doc(require_space(db, key), db, p)


@app.post("/api/spaces/{key}/document")
def upload_doc(key: str, db: DB, file: UploadFile):
    raw = file.file.read(10_000_001)
    if len(raw) > 10_000_000:
        raise ValueError("Tài liệu tối đa 10 MB.")
    filename = Path(file.filename or "Tài liệu")
    try:
        if filename.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            text = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(raw)).pages)
        elif filename.suffix.lower() == ".docx":
            import docx

            d = docx.Document(io.BytesIO(raw))
            text = "\n".join(
                [p.text for p in d.paragraphs]
                + [" | ".join(c.text for c in row.cells) for t in d.tables for row in t.rows]
            )
        else:
            text = raw.decode("utf-8-sig")
    except Exception as exc:
        raise HTTPException(422, "Không đọc được văn bản trong tài liệu.") from exc
    if not text.strip() or len(text) > 120000:
        raise ValueError("Cần tài liệu có văn bản, tối đa 120.000 ký tự.")
    return save_doc(require_space(db, key), db, Document(title=filename.name[:120], text=text))


@app.delete("/api/spaces/{key}/docs/{doc}")
def remove_doc(key: str, doc: str, db: DB):
    ws = require_space(db, key)
    commit(db, ws, docs=[d for d in ws.config["docs"] if d["id"] != doc])
    return public(ws)


@app.get("/api/spaces/{key}/search")
def search(key: str, db: DB, q: str = Param(min_length=1, max_length=1600)):
    return rag.search(require_space(db, key), q)


def answer_steps(db, ws, p):
    for step in assistant.steps(ws, p):
        if isinstance(step, str):
            yield {"progress": step}
        else:
            commit(db, ws, history=[*ws.config["history"][-29:], step])
            yield {"workspace": public(ws)}


def event_stream(steps):
    def event(payload):
        return "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"

    try:
        for step in steps:
            yield event(step)
    except HTTPException as exc:
        yield event({"detail": exc.detail})
    except ValueError as exc:
        yield event({"detail": str(exc)[:400]})
    except (StaleDataError, duckdb.Error):
        yield event({"detail": "Truy vấn chưa hoàn thành. Hãy kiểm tra bộ lọc hoặc tải lại workspace."})


@app.post("/api/spaces/{key}/ask")
def ask(key: str, db: DB, p: Question, request: Request):
    steps = answer_steps(db, require_space(db, key), p)
    if "text/event-stream" in request.headers.get("accept", ""):
        return StreamingResponse(
            event_stream(steps), media_type="text/event-stream", headers={"Cache-Control": "no-store"}
        )
    for step in steps:
        if "workspace" in step:
            return step["workspace"]


@app.delete("/api/spaces/{key}/history")
def clear_history(key: str, db: DB):
    ws = require_space(db, key)
    commit(db, ws, history=[])
    return public(ws)


app.mount("/media", StaticFiles(directory=MEDIA))
if (ROOT / "frontend/dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True), name="frontend")
