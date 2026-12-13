"""Schemas exchanged with React and the optional AI providers."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class SpaceInput(Payload):
    name: str = Field(min_length=1, max_length=70)
    cover: str = Field(default="digital", pattern=r"^[a-z-]{1,36}$")


class Relation(Payload):
    many: str
    one: str
    auto_fix: bool = False


class Condition(Payload):
    field: str
    op: Literal[
        "eq",
        "gte",
        "lte",
        "gt",
        "lt",
        "ne",
        "in",
        "not_in",
        "contains",
        "is_null",
        "not_null",
    ] = "eq"
    value: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def require_value(self):
        if self.op not in ("is_null", "not_null") and not self.value:
            raise ValueError("Cần nhập giá trị cho điều kiện lọc.")
        return self


class Metric(Payload):
    id: str = ""
    title: str = Field(min_length=1, max_length=90)
    field: str
    op: Literal[
        "count",
        "distinct",
        "sum",
        "avg",
        "min",
        "max",
        "product",
        "ratio",
        "percent",
        "per_distinct",
        "share",
        "match",
        "low",
    ]
    other: str = ""
    value: str = Field(default="", max_length=150)
    unit: str = Field(default="", max_length=20)
    aliases: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=1500)
    filters: list[Condition] = Field(default_factory=list, max_length=5)


class CleaningRecipe(Payload):
    drop_empty_rows: bool = False
    drop_total_rows: bool = False
    deduplicate: bool = False
    deduplicate_key: str = ""
    normalize_na: bool = False
    trim_text: bool = False
    unify_case: list[str] = Field(default_factory=list, max_length=60)
    drop_empty_columns: bool = False
    cast_columns: dict[str, Literal["number", "date", "category"]] = Field(default_factory=dict)


class ColumnMetaPatch(Payload):
    column_id: str
    role: str = Field(default="", max_length=32)
    description: str = Field(default="", max_length=400)


class UnionRequest(Payload):
    table_ids: list[str] = Field(min_length=2, max_length=24)
    name: str = Field(min_length=1, max_length=100)
    remove_sources: bool = False


class Query(Payload):
    metric: str
    op: Literal["count", "distinct", "sum", "avg", "min", "max"] = "count"
    dimension: str = ""
    dimension2: str = ""
    period: Literal["day", "month", "quarter", "year"] = "month"
    chart: Literal[
        "kpi",
        "line",
        "area",
        "bar",
        "column",
        "donut",
        "pie",
        "treemap",
        "stacked",
        "grouped",
        "heatmap",
        "pivot",
        "table",
    ] = "kpi"
    limit: int = Field(default=10, ge=1, le=100)
    series_limit: int = Field(default=6, ge=1, le=12)
    sort: Literal["asc", "desc"] = "desc"
    filters: list[Condition] = Field(default_factory=list, max_length=10)


class Widget(Payload):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,70}$")
    title: str = Field(default="", max_length=150)
    kind: Literal["chart", "text", "image"] = "chart"
    query: Query | None = None
    text: str = Field(default="", max_length=3000)
    image: str = Field(default="", pattern=r"^[a-z0-9._-]*$")
    color: str = Field(default="#7163E8", pattern=r"^#[a-fA-F0-9]{6}$")
    # Fractions preserve pixel edits without invalidating the original 12-column boards.
    x: float = Field(ge=0, lt=12)
    y: float = Field(ge=0, le=5000)
    w: float = Field(ge=0.35, le=12)
    h: float = Field(ge=1, le=60)

    @model_validator(mode="after")
    def valid(self):
        if self.x + self.w > 12 + 1e-8 or (self.kind == "chart" and not self.query):
            raise ValueError("Bố cục hoặc cấu hình biểu đồ chưa hợp lệ.")
        return self


class Board(Payload):
    id: str = ""
    title: str = Field(min_length=1, max_length=90)
    background: Literal["", "frost", "paper", "silk", "stone"] = ""
    widgets: list[Widget] = Field(default_factory=list, max_length=60)
    filters: list[Condition] = Field(default_factory=list, max_length=5)


class Document(Payload):
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=120000)


class Question(Payload):
    text: str = Field(min_length=1, max_length=1600)
    provider: Literal["local", "openai", "gemini"] = "local"


class DbInspect(Payload):
    source: Literal["mysql", "postgresql"]
    url: SecretStr | None = None


class Snapshot(Payload):
    source: Literal["mysql", "postgresql"]
    names: list[str] = Field(min_length=1, max_length=10)
    url: SecretStr | None = None
    row_limit: int = Field(default=50000, ge=100, le=500000)
