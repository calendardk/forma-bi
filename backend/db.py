import os
from pathlib import Path
from typing import ClassVar
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import JSON, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("FORMA_DATA", ROOT / "storage" / "forma")).resolve()
DATA.mkdir(parents=True, exist_ok=True)
engine = create_engine(os.environ.get("FORMA_APP_DB") or f"sqlite:///{DATA / 'app.sqlite3'}")


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(90))
    cover: Mapped[str] = mapped_column(String(40))
    config: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__: ClassVar[dict] = {"version_id_col": revision}


def uid():
    return uuid4().hex[:12]


def create_space(name, cover, key=None):
    return Workspace(
        id=key or uid(),
        name=name,
        cover=cover,
        config={"tables": [], "links": [], "metrics": [], "boards": [], "docs": [], "history": []},
    )


def session():
    with Session(engine, expire_on_commit=False) as db:
        yield db


def require_space(db, key):
    ws = db.get(Workspace, key)
    if not ws:
        raise HTTPException(404, "Không tìm thấy workspace.")
    return ws


def commit(db, ws, **changes):
    ws.config = {**ws.config, **changes}
    db.add(ws)
    db.commit()


def summarize(ws):
    return {
        "id": ws.id,
        "name": ws.name,
        "cover": ws.cover,
        "revision": ws.revision,
        "tables": len(ws.config["tables"]),
        "boards": len(ws.config["boards"]),
    }


def public(ws):
    return {
        **summarize(ws),
        **ws.config,
        "docs": [
            {"title": d["title"], "id": d["id"], "size": len(d["text"])} for d in ws.config["docs"]
        ],
    }
