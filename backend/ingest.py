"""Materialize independent tables as local DuckDB files. The original upload is never executed."""

import csv
import io
import os
import re
import sqlite3
import zipfile
from pathlib import Path

import duckdb
import pandas as pd
from sqlalchemy import MetaData, Table, create_engine, inspect, select
from sqlalchemy.engine import make_url

from . import quality
from .db import DATA, uid

MAX_BYTES = 80 * 1024 * 1024
MAX_ROWS = 500_000
MAX_COLUMNS = 180
MAX_TABLES = 24


def normalize_frame(df):
    if df.empty:
        raise ValueError("Bảng trống. Hãy kiểm tra hàng tiêu đề và dữ liệu.")
    if len(df) > MAX_ROWS or len(df.columns) > MAX_COLUMNS:
        raise ValueError("Mỗi bảng hỗ trợ tối đa 500.000 dòng và 180 cột.")
    names = set()
    labels = []
    for i, c in enumerate(df.columns):
        name = str(c).strip()[:120] or f"Cột {i + 1}"
        while name.lower() in names:
            name += "_"
        names.add(name.lower())
        labels.append(name)
    df = df.copy(deep=False)
    df.columns = labels
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            if getattr(s.dt, "tz", None) is not None:
                df[col] = s.dt.tz_localize(None)
            continue
        if not (pd.api.types.is_string_dtype(s) or s.dtype == object):
            continue
        sample = s.dropna().astype(str).head(100)
        if not len(sample):
            df[col] = s.astype("string")
        elif sample.str.match(r"^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}(?:[ T].*)?$").all():
            dayfirst = not sample.iloc[0][:4].isdigit()
            parsed = pd.to_datetime(s, errors="coerce", format="mixed", dayfirst=dayfirst, utc=True)
            if parsed.notna().sum() == s.notna().sum():
                df[col] = parsed.dt.tz_localize(None)
        elif sample.str.fullmatch(r"[+-]?(?:0|[1-9]\d*)(?:\.\d+)?").all() and not re.search(
            r"(^id$|_id$|code|zip|phone|mã)", str(col), re.IGNORECASE
        ):
            converted = pd.to_numeric(s, errors="coerce")
            if converted.notna().sum() == s.notna().sum():
                df[col] = converted
        elif s.dtype == object:
            df[col] = s.astype("string")
    return df


def table_path(key, table):
    return DATA / key / (table + ".duckdb")


def materialize(key, name, frame, origin):
    df = normalize_frame(frame)
    tid = "t" + uid()
    path = table_path(key, tid)
    path.parent.mkdir(parents=True, exist_ok=True)
    labels = list(df.columns)
    col_labels = {f"c{i}": str(labels[i]) for i in range(len(labels))}
    df = df.copy(deep=False)
    df.columns = list(col_labels.keys())
    with duckdb.connect(str(path)) as con:
        con.register("frame", df)
        con.execute("CREATE TABLE raw_records AS SELECT row_number() over () AS _rid, * FROM frame")
        con.execute("CREATE TABLE records AS SELECT * FROM raw_records")
        row_count, cols, report = quality.inspect_duckdb_table(con, tid, col_labels)
    return {
        "id": tid,
        "name": str(name)[:100],
        "origin": origin,
        "rows": row_count,
        "columns": cols,
        "raw_columns": col_labels,
        "quality": report,
    }


def check_archive(z):
    if len(z.infolist()) > 600 or sum(f.file_size for f in z.infolist()) > MAX_BYTES * 3:
        raise ValueError("Nội dung giải nén quá lớn.")


def read_tables(filename, content, inside=False):
    path = Path(filename)
    ext = path.suffix.lower()
    raw = io.BytesIO(content)
    if ext in [".csv", ".tsv"]:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeError:
            text = content.decode("cp1252")
        try:
            delim = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
        except csv.Error:
            delim = "\t" if ext == ".tsv" else ","
        yield (
            path.stem,
            pd.read_csv(
                io.StringIO(text),
                sep=delim,
                nrows=MAX_ROWS + 1,
                dtype="string",
                keep_default_na=False,
                na_values=[""],
            ),
        )
    elif ext in [".json", ".jsonl"]:
        yield path.stem, pd.read_json(raw, lines=ext == ".jsonl")
    elif ext == ".parquet":
        with duckdb.connect(config={"threads": "2", "memory_limit": "768MB"}) as con:
            yield path.stem, con.read_parquet(raw).limit(MAX_ROWS + 1).df()
    elif ext == ".xlsx":
        with zipfile.ZipFile(raw) as z:
            check_archive(z)
        with pd.ExcelFile(raw, engine="openpyxl") as book:
            for sheet in book.sheet_names:
                frame = pd.read_excel(book, sheet_name=sheet, nrows=MAX_ROWS + 1)
                if not frame.empty:
                    yield sheet, frame
    elif ext in [".sqlite", ".sqlite3", ".db"]:
        db = sqlite3.connect(":memory:")
        try:
            db.deserialize(content)
            batch = uid()
            db.execute("PRAGMA trusted_schema=off")
            db.execute("PRAGMA query_only=on")
            for (table,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql NOT LIKE 'CREATE VIRTUAL%'"
            ):
                name = table.replace('"', '""')
                frame = pd.read_sql_query(f'SELECT * FROM "{name}" LIMIT {MAX_ROWS + 1}', db)
                # Only propose single-column keys. A composite FK must never be split into joins.
                refs = db.execute(
                    'SELECT id, "from", "table", "to" FROM pragma_foreign_key_list(?)', (table,)
                ).fetchall()
                frame.attrs["batch"] = batch
                frame.attrs["refs"] = [
                    (src, parent, dest)
                    for key, src, parent, dest in refs
                    if dest and sum(row[0] == key for row in refs) == 1
                ]
                yield table, frame
        finally:
            db.close()
    elif ext == ".zip" and not inside:
        with zipfile.ZipFile(raw) as z:
            check_archive(z)
            for f in z.infolist():
                if (
                    not f.is_dir()
                    and not f.filename.startswith("__MACOSX")
                    and Path(f.filename).suffix.lower()
                    in {
                        ".csv",
                        ".tsv",
                        ".xlsx",
                        ".json",
                        ".jsonl",
                        ".parquet",
                        ".sqlite3",
                        ".db",
                        ".sqlite",
                    }
                ):
                    yield from read_tables(f.filename, z.read(f), True)
    else:
        raise ValueError("Chưa hỗ trợ định dạng " + ext)


def parse_db_url(source, url_str=None):
    raw = (url_str or "").strip() or os.getenv("FORMA_" + source.upper() + "_URL", "").strip()
    if not raw or source not in ("mysql", "postgresql"):
        raise ValueError("Cần nhập URL kết nối hoặc cấu hình biến môi trường trên máy chủ.")
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    try:
        url = make_url(raw)
    except Exception as exc:
        raise ValueError("URL kết nối không đúng định dạng SQLAlchemy.") from exc
    backend = url.get_backend_name()
    if backend != source:
        raise ValueError(
            f"URL đang là {backend}, không khớp nguồn {source}. Hãy chọn đúng tab {backend.upper()}."
        )
    if not url.host or not url.database:
        raise ValueError("URL kết nối cần có đầy đủ địa chỉ máy chủ (host) và tên cơ sở dữ liệu.")
    return url


def database(source, url_str=None):
    url = parse_db_url(source, url_str)
    driver = {"mysql": "mysql+pymysql", "postgresql": "postgresql+psycopg"}[source]
    return create_engine(
        url.set(drivername=driver),
        connect_args={"connect_timeout": 10},
    )


def tables_of(source, url_str=None):
    url = parse_db_url(source, url_str)
    engine = database(source, url_str)
    try:
        names = sorted(inspect(engine).get_table_names())
        return {
            "tables": names,
            "host": url.host,
            "database": url.database,
        }
    finally:
        engine.dispose()


def snapshot(source, names, url_str=None, row_limit=50000):
    limit = max(100, min(int(row_limit), MAX_ROWS))
    engine = database(source, url_str)
    try:
        with engine.connect() as con:
            if source == "postgresql":
                con.exec_driver_sql("SET TRANSACTION READ ONLY")
                con.exec_driver_sql("SET LOCAL statement_timeout='30s'")
            else:
                # Support both MySQL (>=5.7.8) and MariaDB gracefully
                try:
                    con.exec_driver_sql("SET SESSION MAX_EXECUTION_TIME=30000")
                except Exception:
                    try:
                        con.exec_driver_sql("SET SESSION max_statement_time=30")
                    except Exception:
                        pass
                con.exec_driver_sql("START TRANSACTION READ ONLY")
            inspector = inspect(con)
            batch = uid()
            allowed = set(inspector.get_table_names())
            for name in names:
                if name not in allowed:
                    raise ValueError(f"Bảng “{name}” không tồn tại.")
                t = Table(name, MetaData(), autoload_with=con, resolve_fks=False)
                frame = pd.read_sql(select(t).limit(limit), con)
                frame.attrs["batch"] = batch
                frame.attrs["refs"] = [
                    (fk["constrained_columns"][0], fk["referred_table"], fk["referred_columns"][0])
                    for fk in inspector.get_foreign_keys(name)
                    if len(fk["constrained_columns"]) == len(fk["referred_columns"]) == 1
                    and fk.get("referred_schema") in (None, inspector.default_schema_name)
                ]
                yield name, frame
    finally:
        engine.dispose()
