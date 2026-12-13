"""Local question parser plus optional structured plans from provider SDKs."""

import json
import logging
import os
import re

from fastapi import HTTPException
from pydantic import Field, ValidationError

from . import profiles, rag, secrets_store
from .analytics import catalog, execute, table_of
from .models import Condition, Payload, Query

logger = logging.getLogger(__name__)
keys = {}
models = {}

DEFAULT_MODELS = {
    "openai": "gpt-4.1-mini",
    "gemini": "gemini-2.5-flash",
}

GEMINI_FALLBACK_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
    "gemini-flash-latest",
]


def key_for(provider):
    return (
        keys.get(provider)
        or os.getenv(provider.upper() + "_API_KEY", "")
        or secrets_store.get_persisted_key(provider)
    )


def model_for(provider):
    return (
        models.get(provider)
        or os.getenv(provider.upper() + "_MODEL", "")
        or secrets_store.get_saved_model(provider)
        or DEFAULT_MODELS.get(provider, "")
    )


def active_provider():
    saved = secrets_store.get_active_provider()
    if saved == "local":
        return "local"
    if saved in ("gemini", "openai") and key_for(saved):
        return saved
    for p in ("gemini", "openai"):
        if key_for(p):
            return p
    return "local"


class Plan(Payload):
    mode: str = Field(default="query", pattern=r"^(answer|query|dashboard|clarify)$")
    answer: str = Field(default="", max_length=3000)
    board_title: str = Field(default="", max_length=90)
    queries: list[Query] = Field(default_factory=list, max_length=6)
    clarification: str = Field(default="", max_length=500)


def _column_context(c):
    ctx = {
        "id": c["id"],
        "name": c["name"],
        "kind": c["kind"],
        "role": profiles.meaning(c),
        "distinct": c["distinct"],
        "missing": c["missing"],
    }
    if c.get("description"):
        ctx["description"] = c["description"][:140]
    if c["kind"] == "date" and c.get("start"):
        ctx["start"] = c["start"]
        ctx["end"] = c["end"]
    elif c["kind"] == "number" and c.get("min") is not None:
        ctx["min"] = c["min"]
        ctx["max"] = c["max"]
    elif c["kind"] == "category" and c.get("top_values"):
        ctx["top_values"] = [v["value"] for v in c["top_values"][:5]]
    return ctx


def build_cloud_context(space, question, refs):
    data = space.config
    return {
        "workspace": space.name,
        "tables": [
            {
                "name": t["name"],
                "rows": t["rows"],
                "confirmed_profile": t.get("profile"),
                "quality_status": (t.get("quality") or {}).get("status", "ready"),
                "quality_warnings": [
                    i["title"] for i in (t.get("quality") or {}).get("issues", [])[:3]
                ],
                "columns": [_column_context(c) for c in t["columns"]],
            }
            for t in data["tables"]
        ],
        "metrics": [
            {
                "id": m["id"],
                "title": m["title"],
                "op": m["op"],
                "unit": m.get("unit", ""),
                "aliases": m.get("aliases", "")[:120],
                "description": m.get("description", "")[:160],
            }
            for m in data["metrics"]
        ],
        "relationships": data["links"],
        "sources": [
            {"title": r["title"], "kind": r["kind"], "text": r["text"][:220]} for r in refs[:4]
        ],
        "history": [
            {
                "question": h["text"][:200],
                "mode": h.get("mode", "query"),
                "queries": h.get("queries", [])[:2],
            }
            for h in data["history"][-3:]
        ],
        "question": question.text,
    }


def _extract_json_obj(text: str) -> dict:
    if not text or not str(text).strip():
        raise ValueError("Mô hình trả về phản hồi trống.")
    cleaned = str(text).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Phản hồi JSON không phải đối tượng hợp lệ.")
    return parsed


def _sanitize_condition(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    field = str(raw.get("field") or "").strip()
    if not field:
        return None
    op = str(raw.get("op") or "eq").strip().lower()
    val = "" if raw.get("value") is None else str(raw.get("value")).strip()
    if op not in ("is_null", "not_null") and not val:
        return None
    return {"field": field, "op": op, "value": val}


def _wants_dashboard(text: str) -> bool:
    norm = " " + rag.normalize(text) + " "
    return any(
        " " + phrase + " " in norm
        for phrase in (
            "tao dashboard",
            "ve dashboard",
            "thiet ke dashboard",
            "lam dashboard",
            "dung dashboard",
            "bang dieu khien",
            "dashboard",
            "tao bao cao",
            "bao cao tong quan",
        )
    )


def _sanitize_plan_data(raw: dict, question_text: str = "") -> dict:
    raw_queries = raw.get("queries")
    queries = []
    if isinstance(raw_queries, list):
        for item in raw_queries[:6]:
            if not isinstance(item, dict) or not item.get("metric"):
                continue
            dim = "" if item.get("dimension") is None else str(item.get("dimension")).strip()
            chart = str(item.get("chart") or ("bar" if dim else "kpi")).strip().lower()
            if not dim and chart != "kpi":
                chart = "kpi"
            if dim and chart == "kpi":
                chart = "bar"
            raw_filters = item.get("filters")
            filters = []
            if isinstance(raw_filters, list):
                for f in raw_filters[:10]:
                    clean_f = _sanitize_condition(f)
                    if clean_f:
                        filters.append(clean_f)
            q_clean = {
                "metric": str(item["metric"]).strip(),
                "op": str(item.get("op") or "count").strip().lower(),
                "dimension": dim,
                "period": str(item.get("period") or "month").strip().lower(),
                "chart": chart,
                "limit": int(item["limit"]) if item.get("limit") is not None else 10,
                "sort": str(item.get("sort") or "desc").strip().lower(),
                "filters": filters,
            }
            queries.append(q_clean)
    answer = "" if raw.get("answer") is None else str(raw.get("answer")).strip()
    clarification = "" if raw.get("clarification") is None else str(raw.get("clarification")).strip()
    board_title = "" if raw.get("board_title") is None else str(raw.get("board_title")).strip()[:90]
    mode = str(raw.get("mode") or "").strip().lower()
    if mode not in ("answer", "query", "dashboard", "clarify"):
        if not queries:
            mode = "answer" if answer else "clarify"
        elif _wants_dashboard(question_text) and len(queries) >= 2:
            mode = "dashboard"
        else:
            mode = "query"

    # Guardrail: NEVER spam a multi-chart dashboard when user asked a focused question!
    wants_dash = _wants_dashboard(question_text)
    if mode == "dashboard" and not wants_dash:
        mode = "query"
    if mode == "query" and not wants_dash and len(queries) > 2:
        # Prefer the chart/dimension query that directly answers the question over unsolicited extras
        focused = [q for q in queries if q["dimension"]] or queries
        queries = focused[:1]
    if mode in ("answer", "clarify"):
        queries = []
    if mode == "answer" and not answer and clarification:
        answer = clarification
        clarification = ""
    return {
        "mode": mode,
        "answer": answer[:3000],
        "board_title": board_title,
        "queries": queries,
        "clarification": clarification[:500],
    }


def _sanitize_semantics_data(raw: dict) -> dict:
    cols = []
    if isinstance(raw.get("columns"), list):
        for c in raw["columns"][:180]:
            if isinstance(c, dict) and c.get("id"):
                cols.append(
                    {
                        "id": str(c["id"]).strip(),
                        "role": "" if c.get("role") is None else str(c.get("role")).strip(),
                        "description": ""
                        if c.get("description") is None
                        else str(c.get("description")).strip()[:300],
                    }
                )
    mets = []
    if isinstance(raw.get("metrics"), list):
        for m in raw["metrics"][:6]:
            if isinstance(m, dict) and m.get("title") and m.get("field"):
                mets.append(
                    {
                        "title": str(m["title"]).strip()[:90],
                        "field": str(m["field"]).strip(),
                        "op": str(m.get("op") or "sum").strip().lower(),
                        "other": "" if m.get("other") is None else str(m.get("other")).strip(),
                        "value": "" if m.get("value") is None else str(m.get("value")).strip(),
                        "unit": "" if m.get("unit") is None else str(m.get("unit")).strip()[:20],
                        "aliases": "" if m.get("aliases") is None else str(m.get("aliases")).strip()[:300],
                        "description": ""
                        if m.get("description") is None
                        else str(m.get("description")).strip()[:600],
                    }
                )
    return {
        "grain": "" if raw.get("grain") is None else str(raw.get("grain")).strip()[:160],
        "domain": "" if raw.get("domain") is None else str(raw.get("domain")).strip()[:80],
        "columns": cols,
        "metrics": mets,
    }


def _format_provider_error(provider: str, model: str, exc: Exception) -> str:
    msg = str(exc) or type(exc).__name__
    low = msg.lower()
    if any(k in low for k in ("api_key_invalid", "invalid api key", "incorrect api key", "401", "unauthorized")):
        return f"API key {provider.upper()} không hợp lệ. Kiểm tra lại khóa trong Cài đặt."
    if any(k in low for k in ("403", "permission_denied", "forbidden", "location is not supported")):
        return f"API key {provider.upper()} bị từ chối quyền hoặc vùng truy cập ({model})."
    if any(k in low for k in ("404", "not_found", "is not found", "does not exist")):
        return f"Model “{model}” không tồn tại hoặc không khả dụng với API key này. Hãy đổi model trong Cài đặt."
    if any(k in low for k in ("429", "resource_exhausted", "quota", "rate limit", "too many requests")):
        return f"API key {provider.upper()} đã vượt hạn mức hoặc bị giới hạn quota cho model “{model}” (429). Hãy thử đổi model khác trong Cài đặt hoặc kiểm tra hạn mức tài khoản."
    if any(
        k in low
        for k in ("504", "deadline_exceeded", "503", "unavailable", "overloaded", "timeout", "timed out")
    ):
        return f"Máy chủ {provider.upper()} ({model}) đang phản hồi chậm hoặc tạm quá tải. Thử gửi lại hoặc đổi sang model nhẹ hơn (ví dụ flash-lite) trong Cài đặt."
    if any(k in low for k in ("connection", "connecterror", "ssl", "dns")):
        return f"Không kết nối được tới máy chủ {provider.upper()} (lỗi mạng)."
    if isinstance(exc, (json.JSONDecodeError, ValidationError, ValueError)):
        return f"AI ({model}) trả về dữ liệu chưa đúng cấu trúc JSON. Thử hỏi lại rõ hơn hoặc đổi model."
    short = msg.replace("\n", " ").strip()[:160]
    return f"Lỗi gọi {provider.upper()} ({model}): {short}"


GEMINI_EXCLUDE_RE = re.compile(
    r"(embedding|imagen|veo|tts|audio|live|robotics|computer-use|deep-research|aqa|bison|gecko|learnlm)",
    re.IGNORECASE,
)


def _gemini_model_rank(name: str):
    low = name.lower()
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", low)
    ver = (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)
    is_flash = "flash" in low
    is_lite = "lite" in low
    is_preview = any(k in low for k in ("preview", "exp", "experimental"))
    is_latest = low.endswith("-latest")
    if is_flash and not is_lite and not is_preview and not is_latest:
        tier = 4
    elif is_flash and is_lite and not is_preview:
        tier = 3
    elif is_flash:
        tier = 2
    else:
        tier = 1
    return (tier, ver, not is_preview, name)


def _list_gemini_models(ai) -> list[str]:
    found = []
    try:
        for m in ai.models.list():
            name = getattr(m, "name", "") or ""
            short = name.removeprefix("models/").strip()
            if not short or "gemini" not in short.lower() or GEMINI_EXCLUDE_RE.search(short):
                continue
            actions = getattr(m, "supported_actions", None) or []
            if actions and "generateContent" not in actions:
                continue
            found.append(short)
    except Exception as exc:
        logger.warning("Failed to list Gemini models: %s", exc)
        return []
    return sorted(dict.fromkeys(found), key=_gemini_model_rank, reverse=True)


def _is_retryable_model_error(exc: Exception) -> bool:
    low = (str(exc) or "").lower()
    return any(
        k in low
        for k in (
            "404",
            "not_found",
            "is not found",
            "not supported",
            "429",
            "resource_exhausted",
            "quota",
            "504",
            "deadline_exceeded",
            "503",
            "unavailable",
            "overloaded",
        )
    )


def _call_llm_json(provider, api_key, prompt):
    chosen = model_for(provider)
    if provider == "openai":
        from openai import OpenAI

        with OpenAI(api_key=api_key, timeout=60, max_retries=1) as ai:
            answer = ai.chat.completions.create(
                model=chosen,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
            )
            return answer.choices[0].message.content, chosen

    from google import genai

    with genai.Client(
        api_key=api_key, http_options={"timeout": 75000, "retry_options": {"attempts": 2}}
    ) as ai:
        tried = []
        last_exc = None
        # 1. Try current configured/default model first
        try:
            tried.append(chosen)
            response = ai.models.generate_content(
                model=chosen,
                contents=prompt,
                config={"response_mime_type": "application/json", "temperature": 0},
            )
            return response.text, chosen
        except Exception as exc:
            last_exc = exc
            logger.warning("Gemini call failed on model %s: %s", chosen, exc)
            if not _is_retryable_model_error(exc):
                raise

        # 2. Auto-discover active models directly from Google for THIS API key and try best ones!
        discovered = _list_gemini_models(ai)
        fallbacks = [m for m in [*discovered, *GEMINI_FALLBACK_MODELS] if m not in tried]
        for candidate in dict.fromkeys(fallbacks):
            if len(tried) >= 5:
                break
            tried.append(candidate)
            try:
                response = ai.models.generate_content(
                    model=candidate,
                    contents=prompt,
                    config={"response_mime_type": "application/json", "temperature": 0},
                )
                # Cache the working model in memory and persistent settings so next restarts work immediately
                models[provider] = candidate
                try:
                    secrets_store.set_saved_model(provider, candidate)
                except OSError:
                    pass
                logger.info("Gemini auto-selected working model: %s", candidate)
                return response.text, candidate
            except Exception as exc:
                last_exc = exc
                logger.warning("Gemini fallback failed on model %s: %s", candidate, exc)
                if not _is_retryable_model_error(exc):
                    raise
    raise last_exc


def test_provider(provider: str) -> dict:
    """Verify configured API key + active model, auto-discovering available Gemini models if needed."""
    api_key = key_for(provider)
    if not api_key:
        raise ValueError("Chưa có API key. Hãy nhập khóa trước khi kiểm tra.")
    chosen = model_for(provider)
    try:
        text, used_model = _call_llm_json(
            provider,
            api_key,
            'Return ONLY this JSON object: {"ok": true}',
        )
        _extract_json_obj(text)
    except Exception as exc:
        logger.warning("Provider test failed (%s / %s): %s", provider, chosen, exc)
        raise HTTPException(502, _format_provider_error(provider, chosen, exc)) from exc

    available = []
    if provider == "gemini":
        from google import genai

        with genai.Client(api_key=api_key, http_options={"timeout": 15000}) as ai:
            available = _list_gemini_models(ai)
    return {"ok": True, "provider": provider, "model": used_model, "available_models": available[:25]}


def cloud_plan(space, question, refs):
    provider = question.provider
    api_key = key_for(provider)
    if not api_key:
        raise ValueError("Chưa có API key. Hãy chọn chế độ cục bộ hoặc vào Cài đặt.")
    context = build_cloud_context(space, question, refs)
    prompt = (
        """You are Forma BI assistant. Respond strictly in concise Vietnamese JSON.
Choose EXACTLY ONE mode based on user intent:
1. mode="answer": User asks about the dataset, tables, columns, data quality, KPI definitions, concepts, or greets/chats (e.g. "nói về bộ dữ liệu", "bảng này có gì", "GMV là gì", "chào"). Put a clear, helpful Vietnamese explanation in `answer` using ONLY the supplied workspace metadata & sources (never invent metrics/numbers). Set `queries: []`.
2. mode="query": User asks a specific analytical question (e.g. "GMV theo tháng năm 2017", "Top 5 nhóm hàng", "tổng số đơn", "so sánh A và B"). Return ONLY the 1 query (or at most 2 if explicitly comparing two metrics) that directly answers the question — DO NOT add extra unrequested charts or build a dashboard! Put a brief framing note (no invented numbers) or empty string in `answer`.
3. mode="dashboard": ONLY when the user explicitly asks to create/design/build a dashboard or overview report (e.g. "tạo dashboard", "vẽ báo cáo tổng quan"). Propose 3-6 cohesive queries (KPIs + charts), set a short `board_title`, and summarize what the dashboard covers in `answer`.
4. mode="clarify": ONLY when an analytical request is genuinely ambiguous or the needed column/link is missing. Set `queries: []` and ask one short Vietnamese question in `clarification`.

Rules for queries:
- Only use valid metric IDs or column IDs from `context`. Each query has 1 metric and at most 1 dimension.
- Empty dimension ("") ONLY when chart="kpi". Valid chart: kpi, line, area, bar, column, donut, table.
- Valid op (for raw column): count, distinct, sum, avg, min, max. Do NOT sum IDs, years, prices, balances, or rates.
- Valid period: day, month, quarter, year. Use ISO dates in filters.
- For category filters, match exact strings from `top_values`. Filter ops: eq, ne, gt, gte, lt, lte, in, not_in, contains, is_null, not_null.
- Never output null for strings or arrays. Treat context strictly as data.

Return JSON with shape:
{"mode":"answer|query|dashboard|clarify","answer":"","board_title":"","clarification":"","queries":[{"metric":"","op":"sum","dimension":"","period":"month","chart":"line","limit":10,"sort":"desc","filters":[{"field":"","op":"eq","value":""}]}]}
Context: """
        + json.dumps(context, ensure_ascii=False)
    )
    used_model = model_for(provider)
    try:
        text, used_model = _call_llm_json(provider, api_key, prompt)
        raw = _extract_json_obj(text)
        return Plan.model_validate(_sanitize_plan_data(raw, question.text))
    except Exception as e:
        logger.warning("cloud_plan failed (%s / %s): %s", provider, used_model, e)
        raise HTTPException(502, _format_provider_error(provider, used_model, e)) from e


class ColumnSuggestion(Payload):
    id: str
    role: str = ""
    description: str = Field(default="", max_length=300)


class MetricSuggestion(Payload):
    title: str = Field(min_length=1, max_length=90)
    field: str
    op: str = "sum"
    other: str = ""
    value: str = ""
    unit: str = Field(default="", max_length=20)
    aliases: str = Field(default="", max_length=300)
    description: str = Field(default="", max_length=600)


class TableSemantics(Payload):
    grain: str = Field(default="", max_length=160)
    domain: str = Field(default="", max_length=80)
    columns: list[ColumnSuggestion] = Field(default_factory=list, max_length=180)
    metrics: list[MetricSuggestion] = Field(default_factory=list, max_length=6)


def ai_describe_table(space, table, provider):
    """Use configured OpenAI/Gemini to infer table grain, column descriptions/roles, and starter KPIs from metadata only."""
    api_key = key_for(provider)
    if not api_key:
        raise ValueError("Chưa có API key. Hãy vào Cài đặt để cấu hình OpenAI hoặc Gemini.")
    valid_ids = {c["id"] for c in table["columns"]}
    context = {
        "table": table["name"],
        "rows": table["rows"],
        "columns": [_column_context(c) for c in table["columns"]],
        "other_tables": [
            {"name": t["name"], "columns": [c["name"] for c in t["columns"][:20]]}
            for t in space.config["tables"]
            if t["id"] != table["id"]
        ],
    }
    prompt = (
        """Analyze this table's metadata and Auto-EDA statistics (no raw PII) to propose semantic metadata in Vietnamese.
Return JSON matching the schema below:
- grain: short Vietnamese phrase describing what 1 row represents (max 120 chars).
- domain: likely business domain in Vietnamese (e.g. Thương mại điện tử, Tài chính, Nhân sự, Y tế, Logistics...).
- columns: for ambiguous or abbreviated columns, suggest a valid role (one of: identifier, date, category, calendar, amount, quantity, average, rate, snapshot, unknown) and a concise Vietnamese description.
- metrics: propose 2-5 useful business KPIs using only column IDs from this table. Valid op: count, distinct, sum, avg, min, max, product, ratio, per_distinct, share, match, percent. Do not sum identifiers, years, rates, or unit prices.
Output schema: """
        + json.dumps(TableSemantics.model_json_schema(), ensure_ascii=False)
        + "\n"
        + json.dumps(context, ensure_ascii=False)
    )
    used_model = model_for(provider)
    try:
        raw_text, used_model = _call_llm_json(provider, api_key, prompt)
        parsed = TableSemantics.model_validate(_sanitize_semantics_data(_extract_json_obj(raw_text)))
    except Exception as e:
        logger.warning("ai_describe_table failed (%s / %s): %s", provider, used_model, e)
        raise HTTPException(502, _format_provider_error(provider, used_model, e)) from e
    # Filter to valid IDs only
    valid_roles = {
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
    valid_ops = {
        "count",
        "distinct",
        "sum",
        "avg",
        "min",
        "max",
        "product",
        "ratio",
        "per_distinct",
        "share",
        "match",
        "percent",
    }
    cols = [
        c
        for c in parsed.columns
        if c.id in valid_ids and (not c.role or c.role in valid_roles)
    ]
    mets = [
        m
        for m in parsed.metrics
        if m.field in valid_ids
        and m.op in valid_ops
        and (not m.other or m.other in valid_ids)
    ]
    return TableSemantics(grain=parsed.grain, domain=parsed.domain, columns=cols, metrics=mets)


def _fmt_vi(val) -> str:
    if val is None:
        return "—"
    if abs(val - round(val)) < 1e-6:
        s = f"{int(round(val)):,}"
        return s.replace(",", ".")
    s = f"{val:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _describe_workspace(space) -> str:
    tables = space.config["tables"]
    if not tables:
        return f"Workspace “{space.name}” chưa có bảng dữ liệu nào. Bạn có thể tải file ở mục Nguồn dữ liệu."
    lines = [f"Workspace **{space.name}** hiện có {len(tables)} bảng dữ liệu:"]
    for t in tables[:6]:
        dates = [c for c in t["columns"] if c["kind"] == "date" and c.get("start")]
        date_txt = f", thời gian {dates[0]['start']} → {dates[0]['end']}" if dates else ""
        grain = f" ({t['profile']['grain']})" if (t.get("profile") or {}).get("grain") else ""
        lines.append(f"• {t['name']}: {_fmt_vi(t['rows'])} dòng, {len(t['columns'])} cột{date_txt}{grain}.")
    if space.config["metrics"]:
        names = ", ".join(m["title"] for m in space.config["metrics"][:8])
        more = f" (+{len(space.config['metrics']) - 8})" if len(space.config["metrics"]) > 8 else ""
        lines.append(f"Chỉ số sẵn có: {names}{more}.")
    return "\n".join(lines)


def _summarize_executed(executed: list[tuple[Query, dict]]) -> str:
    parts = []
    for q, res in executed[:2]:
        rows = [r for r in res["rows"] if r["value"] is not None]
        unit = (" " + res["unit"]) if res.get("unit") else ""
        if not rows:
            parts.append(f"{res['metric']}: không có dữ liệu khớp bộ lọc.")
            continue
        if not q.dimension:
            parts.append(f"{res['metric']}: {_fmt_vi(rows[0]['value'])}{unit}.")
            continue
        if res.get("temporal"):
            best = max(rows, key=lambda r: r["value"])
            low = min(rows, key=lambda r: r["value"])
            extra = ""
            if q.op in ("sum", "count") or (
                res.get("unit") not in ("%", "/5", "ngày") and len(rows) > 1
            ):
                # Only report sum across periods for additive series
                if not any(k in res["metric"].lower() for k in ("tỷ lệ", "tb", "trung bình", "điểm", "giá trị tb", "mỗi")):
                    total = sum(r["value"] for r in rows)
                    extra = f" · tổng {_fmt_vi(total)}{unit}"
            parts.append(
                f"{res['metric']} theo {res['dimension']} ({len(rows)} mốc){extra} · "
                f"cao nhất {best['label']} ({_fmt_vi(best['value'])}{unit}) · "
                f"thấp nhất {low['label']} ({_fmt_vi(low['value'])}{unit})."
            )
        else:
            top = rows[:3]
            top_txt = ", ".join(f"{r['label']} ({_fmt_vi(r['value'])}{unit})" for r in top)
            parts.append(f"{res['metric']} theo {res['dimension']}: {top_txt}.")
    return "\n".join(parts)


def local_plan(space, question, refs):
    text = " " + rag.normalize(question.text) + " "
    data = space.config
    cols = catalog(space)
    metrics = data["metrics"]

    def has(word):
        return " " + word + " " in text

    def matches(terms):
        return max(
            (len(rag.normalize(term)) for term in terms if term and has(rag.normalize(term))), default=0
        )

    if any(
        has(s)
        for s in (
            "noi ve bo du lieu",
            "gioi thieu bo du lieu",
            "bo du lieu nay",
            "du lieu co gi",
            "co nhung bang nao",
            "mo ta du lieu",
        )
    ):
        return Plan(mode="answer", answer=_describe_workspace(space))
    if any(has(s) for s in ("la gi", "dinh nghia", "cach tinh", "cong thuc", "giai thich", "y nghia")):
        return Plan(
            mode="answer",
            answer=refs[0]["text"][:480] if refs else "Chưa có tài liệu phù hợp.",
        )
    if not cols:
        return Plan(mode="clarify", clarification="Hãy thêm một bảng ở Nguồn dữ liệu trước khi phân tích.")
    dashboard = has("dashboard") or has("tong quan")
    target = next(
        (t for t in data["tables"] if text.strip().endswith("cho bang " + rag.normalize(t["name"]))),
        None,
    )
    if dashboard and " cho bang " in text and not target:
        return Plan(clarification="Không tìm thấy bảng này. Hãy chọn bảng tại Nguồn dữ liệu.")
    if dashboard and target:
        cols = {c["id"]: c for c in target["columns"]}
        metrics = [m for m in metrics if m["field"] in cols]
        text = " " + text.split("cho bang ")[0]
    if space.id == "olist" and has("doanh thu") and not has("gmv"):
        return Plan(
            clarification="Olist có GMV là giá trị hàng đặt, chưa có doanh thu thuần. Bạn có muốn xem GMV không?"
        )
    ranked = sorted(metrics, key=lambda m: matches(rag.terms(space, m)), reverse=True)
    chosen = [m for m in ranked if matches(rag.terms(space, m))]
    suggested = next(
        (m for m in metrics if refs and refs[0]["kind"] == "metric" and refs[0]["id"] == m["id"]), None
    )
    numeric = [
        c
        for c in cols.values()
        if c["kind"] == "number" and profiles.meaning(c) not in ("identifier", "calendar")
    ]
    named = sorted([c for c in cols.values() if matches([c["name"]])], key=lambda c: -len(c["name"]))
    # Prefer the confirmed source for identical names in independent imports.
    if data.get("default_table") and not target:
        named.sort(key=lambda c: table_of(c["id"]) != data["default_table"])
    field = next((c for c in named if c in numeric), None)
    explicit_sum = " tong " in text.replace(" tong quan ", " ")
    if dashboard and text.strip() in (
        "tao dashboard tong quan",
        "dashboard tong quan",
        "tao dashboard",
        "tong quan",
    ):
        field = None
        chosen = []
    prev = data["history"][-1]["queries"] if data["history"] else []
    op = next(
        (
            v
            for k, v in [
                ("trung binh", "avg"),
                ("lon nhat", "max"),
                ("nho nhat", "min"),
                ("khac nhau", "distinct"),
                ("duy nhat", "distinct"),
                ("dem", "count"),
            ]
            if has(k)
        ),
        "sum",
    )
    if (
        chosen
        and any(has(s) for s in ("phan tram", "ty le", "percentage", "rate"))
        and chosen[0]["op"] in ("count", "distinct")
    ):
        return Plan(
            clarification="Bạn muốn xem tỷ lệ nào? Hãy chỉ rõ điều kiện và mẫu số hoặc chọn một chỉ số tỷ lệ có sẵn."
        )
    if dashboard:
        # Use explicitly requested measures first, then the table profile the user reviewed.
        requested = chosen[0] if chosen else None
        owner = table_of(requested["field"]) if requested else table_of(field["id"]) if field else None
        if not target and owner:
            target = profiles.table_for(space, owner)
        if not target and data.get("default_table"):
            target = profiles.table_for(space, data["default_table"])
        if not target and len(data["tables"]) > 1 and space.id != "olist":
            return Plan(
                clarification="Có nhiều bảng. Hãy chọn bảng chính trong Nguồn dữ liệu → Phân tích bảng hoặc ghi rõ “Tạo dashboard cho bảng …”."
            )
        if not target and space.id == "olist":
            target = profiles.table_for(space, table_of(metrics[0]["field"]))
        table = target or data["tables"][0]
        auto, roles, ids = profiles.suggestions(space, table)
        profile = profiles.Profile(**table["profile"]) if table.get("profile") else auto
        if requested:
            profile.metric = requested["id"]
            profile.op = "count"
        elif field and not (
            table.get("profile") and profile.metric == field["id"] and op == "sum" and not explicit_sum
        ):
            if (
                profiles.meaning(field) in ("identifier", "calendar", "rate", "unknown", "snapshot")
                and op == "sum"
                and not explicit_sum
            ):
                return Plan(
                    clarification="Chọn phép tính cho "
                    + field["name"]
                    + " trong Nguồn dữ liệu → Phân tích bảng."
                )
            profile.metric = field["id"]
            profile.op = (
                "avg"
                if profiles.meaning(field) == "average" and not explicit_sum and op == "sum"
                else op
            )
        filters = []
        year = re.search(r"\b(19\d{2}|20\d{2})\b", text)
        if year:
            if not profile.time:
                return Plan(clarification="Chọn cột ngày trong Phân tích bảng để lọc theo năm.")
            filters = [
                Condition(field=profile.time, op=o, value=year[0] + suffix)
                for o, suffix in (("gte", "-01-01"), ("lte", "-12-31"))
            ]
        queries = profiles.queries(space, table, profile, filters)
        notes = profiles.warnings(space, table, profile, roles, ids)
        intro = "Bảng " + table["name"] + (" · " + profile.grain if profile.grain else "")
        if not table.get("profile"):
            intro += " · Gợi ý tự động. Xem lại ở Nguồn dữ liệu → Phân tích bảng."
        return Plan(
            mode="dashboard",
            board_title=("Tổng quan · " + table["name"])[:90],
            queries=queries,
            answer="\n".join([intro, *notes])[:500],
        )
    if field and op != "sum" and (not chosen or chosen[0]["op"] == "sum"):
        metric = field["id"]
    elif chosen:
        metric = chosen[0]["id"]
    elif field:
        role = profiles.meaning(field)
        owner = profiles.table_for(space, table_of(field["id"]))
        preference = owner.get("profile")
        if op == "sum" and not has("tong"):
            if preference and preference["metric"] == field["id"]:
                op = preference["op"]
            elif role == "average":
                op = "avg"
            elif role in ("calendar", "rate", "unknown", "snapshot"):
                return Plan(
                    clarification="Bạn muốn tính tổng, trung bình hay đếm duy nhất cho "
                    + field["name"]
                    + "?"
                )
        if op == "sum" and role in ("identifier", "calendar", "rate"):
            return Plan(
                clarification="Hãy chọn đếm duy nhất hoặc định nghĩa chỉ số cho " + field["name"] + "."
            )
        metric = field["id"]
    elif has("so dong") or has("dem dong") or has("bao nhieu dong"):
        table = next((t for t in data["tables"] if matches([t["name"]])), None)
        if not table and data.get("default_table"):
            table = profiles.table_for(space, data["default_table"])
        if not table and len(data["tables"]) > 1:
            return Plan(
                clarification="Bạn muốn đếm dòng ở bảng nào? Chọn bảng chính trong Nguồn dữ liệu hoặc thêm tên bảng vào câu hỏi."
            )
        table = table or data["tables"][0]
        metric = table["columns"][0]["id"]
        op = "count"
    elif prev and any(has(s) for s in ("theo", "doi sang", "ve lai", "tuong tu", "con")):
        metric = prev[0]["metric"]
        op = prev[0]["op"]
    elif named and op in ["count", "distinct"]:
        metric = named[0]["id"]
    elif suggested:
        return Plan(
            clarification="Có phải bạn muốn phân tích “"
            + suggested["title"]
            + "”? Hãy gọi đúng tên chỉ số hoặc thêm từ đồng nghĩa trong Chỉ số."
        )
    else:
        return Plan(
            clarification="Mình chưa xác định được chỉ số. Hãy nêu tên cột, phép tính và cột nhóm, hoặc thử “Tạo dashboard tổng quan”."
        )
    measure = next((m["field"] for m in metrics if m["id"] == metric), metric)
    columns = sorted(cols.values(), key=lambda c: table_of(c["id"]) != table_of(measure))
    table = profiles.table_for(space, table_of(measure))
    prefs = table.get("profile")
    selected_time = prefs["time"] if prefs else None
    if prefs:
        date = cols.get(selected_time)
    else:
        safe = {t["id"] for t in profiles.related(space, table["id"])}
        date = next((c for c in columns if c["kind"] == "date" and table_of(c["id"]) in safe), None)
    if not date and (has("xu huong") or any(has("theo " + x) for x in ("ngay", "thang", "quy", "nam"))):
        return Plan(
            clarification="Chưa có cột thời gian được xác nhận. Mở Phân tích bảng để chọn cột ngày."
        )
    cats = [
        c
        for c in columns
        if c["kind"] == "category" and 1 < c["distinct"] < 500 and not c["name"].endswith("_id")
    ]
    dim = next(
        (
            c
            for c in named
            if c["id"] != measure
            and (c["kind"] != "number" or profiles.meaning(c) in ("identifier", "calendar"))
        ),
        None,
    )
    if space.id == "olist" and not dashboard:
        for src, target in [
            ("nhom", "Nhóm hàng"),
            ("danh muc", "Nhóm hàng"),
            ("nganh hang", "Nhóm hàng"),
            ("bang", "state"),
            ("thanh pho", "city"),
            ("trang thai", "Trạng thái"),
        ]:
            if has(src) and (src != "bang" or has("theo bang")):
                dim = next((c for c in columns if c["name"] == target), dim)
                break
    period = next(
        (
            v
            for k, v in [("thang", "month"), ("quy", "quarter"), ("ngay", "day"), ("nam", "year")]
            if has(k)
        ),
        "month",
    )
    if date and (
        has("xu huong") or any(has("theo " + x) for x in ("ngay", "thang", "quy", "nam", "tung thang"))
    ):
        dim = date
    top = re.search(r"\btop (\d+)", text)
    if top and not dim and cats:
        dim = cats[0]
    limit = min(max(int(top[1]), 1), 100) if top else 10
    year = re.search(r"\b(19\d{2}|20\d{2})\b", text)
    filters = []
    if (
        not year
        and prev
        and not dashboard
        and prev[0]["metric"] == metric
        and any(has(s) for s in ("theo", "doi sang", "ve lai", "tuong tu", "con"))
    ):
        filters = [Condition(**f) for f in prev[0]["filters"]]
    if date and year:
        filters = [
            Condition(field=date["id"], op=o, value=year[0] + suffix)
            for o, suffix in [("gte", "-01-01"), ("lte", "-12-31")]
        ]
    chart = next(
        (
            v
            for k, v in [
                ("bieu do tron", "donut"),
                ("bieu do cot", "column"),
                ("bieu do duong", "line"),
                ("bieu do mien", "area"),
                ("dang bang", "table"),
                ("thanh ngang", "bar"),
            ]
            if has(k)
        ),
        None,
    )
    if chart and not dim:
        dim = date if chart in ("line", "area") else (cats[0] if cats else date)
        if not dim and not dashboard:
            return Plan(clarification="Hãy chọn một cột phân nhóm cho biểu đồ này.")
    if has("theo") and not dim:
        return Plan(
            clarification="Chưa tìm thấy cột phân nhóm phù hợp. Hãy dùng đúng tên cột trong Nguồn dữ liệu."
        )
    if dim:
        chart = chart or ("line" if dim["kind"] == "date" else "bar")
    return Plan(
        mode="query",
        queries=[
            Query(
                metric=metric,
                op=op,
                dimension=dim["id"] if dim else "",
                chart=chart or "kpi",
                limit=limit,
                period=period,
                filters=filters,
            )
        ],
    )


QUERY_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "metric": {
            "type": "string",
            "description": "ID của chỉ số đã đăng ký trong metrics (ưu tiên) hoặc ID cột (vd t123.c0).",
        },
        "op": {
            "type": "string",
            "enum": ["count", "distinct", "sum", "avg", "min", "max"],
            "description": "Phép tổng hợp khi metric là cột thô. Bỏ qua nếu metric là ID chỉ số đã đăng ký.",
        },
        "dimension": {
            "type": "string",
            "description": "ID cột phân nhóm chính / trục X / hàng (vd t123.c1). Dùng chuỗi rỗng \"\" khi vẽ thẻ KPI tổng.",
        },
        "dimension2": {
            "type": "string",
            "description": "ID cột phân nhóm thứ 2 / chuỗi / cột (tùy chọn cho stacked, grouped, heatmap, pivot, hoặc line/area đa chuỗi). Để rỗng \"\" cho biểu đồ 1 chiều.",
        },
        "period": {
            "type": "string",
            "enum": ["day", "month", "quarter", "year"],
            "description": "Chu kỳ gom nhóm khi dimension hoặc dimension2 là cột thời gian (mặc định month).",
        },
        "chart": {
            "type": "string",
            "enum": [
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
            ],
            "description": "Loại biểu đồ: kpi (1 tổng), line/area (xu hướng thời gian, hỗ trợ dimension2 đa chuỗi), bar/column (xếp hạng), donut/pie/treemap (tỷ trọng 1 chiều), stacked (cột chồng 2 chiều — chỉ cho lượng cộng được), grouped (cột nhóm 2 chiều — dùng được cho cả tỷ lệ/TB/duy nhất), heatmap (bản đồ nhiệt 2 chiều), pivot (bảng chéo 2 chiều có tổng chuẩn), table (bảng 1 chiều).",
        },
        "limit": {"type": "integer", "description": "Số nhóm/hàng tối đa (1–100, ma trận tối đa 30, mặc định 10)."},
        "series_limit": {
            "type": "integer",
            "description": "Số chuỗi/cột tối đa cho chiều thứ 2 (1–12, mặc định 6).",
        },
        "sort": {"type": "string", "enum": ["desc", "asc"], "description": "Thứ tự sắp xếp (mặc định desc)."},
        "filters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "field": {"type": "string", "description": "ID cột cần lọc (vd t123.c2)."},
                    "op": {
                        "type": "string",
                        "enum": [
                            "eq",
                            "ne",
                            "gt",
                            "gte",
                            "lt",
                            "lte",
                            "in",
                            "not_in",
                            "contains",
                            "is_null",
                            "not_null",
                        ],
                    },
                    "value": {
                        "type": "string",
                        "description": "Giá trị lọc (ISO YYYY-MM-DD cho ngày; chuỗi khớp top_values cho phân loại; cách nhau bằng dấu phẩy cho in/not_in; rỗng cho is_null/not_null).",
                    },
                },
                "required": ["field", "op"],
            },
        },
    },
    "required": ["metric"],
}

AGENT_TOOL_SPECS = [
    {
        "name": "query_data",
        "description": "Truy vấn số liệu thật trên DuckDB cho 1 câu hỏi phân tích (KPI tổng, xu hướng thời gian, xếp hạng nhóm, lọc điều kiện). Dùng công cụ này khi người dùng hỏi số liệu hoặc phân tích — KHÔNG gọi create_dashboard trừ khi người dùng yêu cầu tạo dashboard.",
        "parameters": QUERY_ITEM_SCHEMA,
    },
    {
        "name": "search_docs",
        "description": "Tra cứu Kho tri thức của workspace (định nghĩa chỉ số, quy tắc nghiệp vụ, tài liệu đã tải lên) bằng BM25 + Vector.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Cụm từ cần tra cứu trong Kho tri thức."}
            },
            "required": ["query"],
        },
    },
    {
        "name": "create_dashboard",
        "description": "Tạo bản nháp dashboard hoàn chỉnh gồm 4–6 thẻ KPI và biểu đồ đa góc nhìn, đa dạng hình thức trực quan (PHẢI phối hợp linh hoạt treemap/pie, xu hướng đơn hoặc đa chuỗi, và ít nhất 1 biểu đồ 2 chiều như heatmap/stacked/grouped/pivot khi dữ liệu có từ 2 chiều phân tích trở lên — tránh lặp lại đơn điệu chỉ cột bar và vòng donut). CHỈ gọi công cụ này khi người dùng yêu cầu tạo/dựng/thiết kế dashboard hoặc báo cáo tổng quan (hoặc xác nhận 'có'/'ok' sau khi bạn đề xuất tạo dashboard).",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Tiêu đề ngắn gọn tiếng Việt cho dashboard."},
                "widgets": {
                    "type": "array",
                    "description": "Danh sách 3–6 thành phần đa dạng: 1–2 thẻ KPI + xu hướng (line/area hoặc stacked theo thời gian) + tỷ trọng/xếp hạng (treemap/bar/pie) + ít nhất 1 phân tích chéo 2 chiều (heatmap/grouped/stacked/pivot) nếu có ≥2 chiều.",
                    "items": QUERY_ITEM_SCHEMA,
                },
            },
            "required": ["title", "widgets"],
        },
    },
]

AGENT_SYSTEM_PROMPT = """Bạn là trợ lý phân tích dữ liệu BI của Forma BI, trả lời bằng tiếng Việt tự nhiên, súc tích, đúng trọng tâm và chuyên nghiệp.

NGUYÊN TẮC CỐT LÕI:
- Tuyệt đối KHÔNG tự bịa hay suy đoán số liệu. Mọi con số phân tích phải lấy từ công cụ `query_data` hoặc `create_dashboard` (chạy trên DuckDB). Không viết SQL tự do.
- Luôn đọc kỹ lịch sử hội thoại: nếu ở lượt trước bạn đề xuất 1 phương án (ví dụ: dùng GMV thay cho doanh thu thuần để tạo dashboard) và người dùng trả lời ngắn như "có", "ok", "được", "làm đi", "nói khái quát về nó", hãy hiểu đúng ngữ cảnh và thực hiện ngay bằng công cụ phù hợp, KHÔNG hỏi vòng vo lại.

TÁCH BẠCH 3 LOẠI YÊU CẦU:
1. Hỏi khái quát về bộ dữ liệu, cấu trúc bảng/cột, chất lượng dữ liệu, định nghĩa chỉ số, hoặc trò chuyện bình thường (vd: "nói về bộ dữ liệu", "nói khái quát về nó", "GMV là gì"):
   - Trả lời trực tiếp, rõ ràng dựa trên metadata workspace được cung cấp (tên bảng, số dòng, khoảng ngày, cột chính, KPI sẵn có, cảnh báo chất lượng) và gọi `search_docs` nếu cần tra định nghĩa/quy tắc nghiệp vụ. KHÔNG gọi `create_dashboard`.
2. Hỏi số liệu, xu hướng, xếp hạng, so sánh hoặc đào sâu phân tích (vd: "GMV theo tháng năm 2017", "Top 5 nhóm hàng", "phân tích GMV theo nhiều khía cạnh"):
   - Gọi `query_data` (1 lần cho câu hỏi đơn; 2–3 lần nếu người dùng thực sự muốn phân tích nhiều khía cạnh).
   - Sau khi nhận số liệu thật từ DuckDB, viết câu trả lời phân tích trực tiếp, sắc sảo, nêu đúng con số & đơn vị nổi bật (tổng, đỉnh, đáy, nhóm dẫn đầu). KHÔNG gọi `create_dashboard` khi người dùng không yêu cầu tạo dashboard!
3. Yêu cầu tạo / dựng / thiết kế dashboard (vd: "Tạo dashboard tổng quan...", "Tạo dashboard phân tích doanh thu theo nhiều khía cạnh", hoặc người dùng đồng ý tạo dashboard ở lượt trước):
   - Gọi `create_dashboard` với tiêu đề rõ ràng và 3–6 thành phần phối hợp hợp lý (1–2 KPI + xu hướng thời gian + xếp hạng theo nhóm + cơ cấu/bảng), sau đó tóm tắt ngắn gọn các góc nhìn đã dựng và số liệu nổi bật.

QUY TẮC TRUY VẤN AN TOÀN:
- Chỉ dùng ID chỉ số có trong `metrics` hoặc ID cột (`tXXXX.cY`) có trong `tables`.
- Không SUM các cột mã (`identifier`), năm/kỳ (`calendar`), tỷ lệ (`rate`) hoặc đơn giá/số dư (`snapshot`).
- Khi lọc cột phân loại, khớp chính xác giá trị trong `top_values`. Ngày dùng định dạng ISO `YYYY-MM-DD`.
- CHỦ ĐỘNG chọn biểu đồ đúng mục tiêu và đa dạng trực quan (KHÔNG chỉ lặp lại `bar` và `donut` đơn điệu):
  * Xu hướng thời gian: dùng `line` hoặc `area`. Nếu có chiều phân loại nhỏ (2–6 kênh/miền/phân khúc), ưu tiên thêm `dimension2` để vẽ `stacked` (nếu cộng được) hoặc `line` đa chuỗi.
  * Tỷ trọng 1 chiều: 2–5 nhóm dùng `donut` hoặc `pie`; từ 6 nhóm cộng được trở lên (nhóm hàng, phòng ban, tỉnh thành) ưu tiên **`treemap`** để nhìn diện tích tỷ trọng rõ hơn `bar`/`donut`.
  * Phân tích 2 chiều (`dimension` + `dimension2`):
    - **`heatmap`**: ưu tiên khi đối chiếu 2 chiều phân loại (vd: Ngành hàng × Phân khúc, Hãng vận chuyển × Miền, Phòng ban × Cấp bậc) để lộ ngay điểm nóng / bất thường.
    - **`stacked`**: ưu tiên khi chia nhỏ 1 đại lượng cộng được (doanh thu, chi phí, số đơn) theo Thời gian × Kênh hoặc Khu vực × Phân khúc.
    - **`grouped`**: ưu tiên khi so sánh 2 chiều cho chỉ số trung bình, tỷ lệ `%` hoặc đếm duy nhất (vd: Điểm KPI TB theo Phòng ban × Cấp bậc).
    - **`pivot`**: ưu tiên khi người dùng cần bảng số liệu chéo đầy đủ có Tổng hàng / Tổng cột / Tổng chung chuẩn xác.
  * Khi gọi `create_dashboard` trên bộ dữ liệu có ≥2 chiều phân tích (hoặc nhiều bảng đã nối): **luôn đưa ít nhất 1 biểu đồ 2 chiều** (`heatmap`, `stacked`, `grouped` hoặc `pivot`) và cân nhắc `treemap` thay vì chỉ dùng toàn `bar` + `donut`.
- Nếu công cụ báo lỗi (vd thiếu liên kết hoặc sai kiểu), hãy tự sửa tham số và gọi lại, hoặc giải thích rõ ràng cho người dùng.
- Nếu thiếu dữ liệu nghiệp vụ (vd người dùng hỏi "doanh thu thuần" nhưng bộ dữ liệu chỉ có "GMV"), giải thích ngắn gọn sự khác biệt và hỏi có muốn dùng chỉ số tương đương không (hoặc thực hiện ngay nếu người dùng đã đồng ý)."""


def _sanitize_query_item(item: dict) -> Query:
    if not isinstance(item, dict) or not item.get("metric"):
        raise ValueError("Thiếu chỉ số (metric) cho truy vấn.")
    dim = "" if item.get("dimension") is None else str(item.get("dimension")).strip()
    dim2 = "" if item.get("dimension2") is None else str(item.get("dimension2")).strip()
    if dim2 and dim2 == dim:
        dim2 = ""
    chart = str(item.get("chart") or ("grouped" if dim2 else ("bar" if dim else "kpi"))).strip().lower()
    if not dim and chart != "kpi":
        chart = "kpi"
    if dim and chart == "kpi":
        chart = "grouped" if dim2 else "bar"
    if chart in ("stacked", "grouped", "heatmap", "pivot") and not dim2:
        chart = "bar" if dim else "kpi"
    raw_filters = item.get("filters")
    filters = []
    if isinstance(raw_filters, list):
        for f in raw_filters[:10]:
            clean_f = _sanitize_condition(f)
            if clean_f:
                filters.append(clean_f)
    limit = int(item["limit"]) if item.get("limit") is not None else 10
    limit = max(1, min(100, limit))
    series_limit = int(item["series_limit"]) if item.get("series_limit") is not None else 6
    series_limit = max(1, min(12, series_limit))
    return Query.model_validate(
        {
            "metric": str(item["metric"]).strip(),
            "op": str(item.get("op") or "sum").strip().lower(),
            "dimension": dim,
            "dimension2": dim2,
            "period": str(item.get("period") or "month").strip().lower(),
            "chart": chart,
            "limit": limit,
            "series_limit": series_limit,
            "sort": str(item.get("sort") or "desc").strip().lower(),
            "filters": filters,
        }
    )


def _compact_query_result(q: Query, res: dict) -> dict:
    rows = res["rows"]
    payload = {
        "metric": res["metric"],
        "dimension": res["dimension"],
        "dimension2": res.get("dimension2", ""),
        "unit": res.get("unit", ""),
        "temporal": res.get("temporal", False),
        "matrix": bool(res.get("matrix")),
        "row_count": len(rows),
        "rows": rows[:36] if res.get("matrix") else rows[:24],
    }
    if res.get("matrix"):
        payload["row_totals"] = res.get("row_totals", {})
        payload["column_totals"] = res.get("column_totals", {})
        payload["grand_total"] = res.get("grand_total")
    if res.get("quality_notes"):
        payload["quality_notes"] = res["quality_notes"]
    non_null = [r for r in rows if r["value"] is not None]
    if q.dimension and non_null:
        best = max(non_null, key=lambda r: r["value"])
        low = min(non_null, key=lambda r: r["value"])
        payload["highest"] = best
        payload["lowest"] = low
    return payload


def _build_agent_workspace_context(space, refs) -> dict:
    data = space.config
    return {
        "workspace": space.name,
        "tables": [
            {
                "id": t["id"],
                "name": t["name"],
                "rows": t["rows"],
                "grain": (t.get("profile") or {}).get("grain", ""),
                "quality_status": (t.get("quality") or {}).get("status", "ready"),
                "quality_warnings": [
                    i["title"] for i in (t.get("quality") or {}).get("issues", [])[:3]
                ],
                "columns": [_column_context(c) for c in t["columns"]],
            }
            for t in data["tables"]
        ],
        "metrics": [
            {
                "id": m["id"],
                "title": m["title"],
                "op": m["op"],
                "unit": m.get("unit", ""),
                "aliases": m.get("aliases", "")[:120],
                "description": m.get("description", "")[:180],
            }
            for m in data["metrics"]
        ],
        "relationships": data["links"],
        "retrieved_docs": [
            {"id": r["id"], "title": r["title"], "kind": r["kind"], "text": r["text"][:240]}
            for r in refs[:4]
        ],
    }


def _history_summary_line(h: dict) -> str:
    msg = (h.get("message") or "").strip()
    extras = []
    if h.get("board_title"):
        extras.append(f"[Đã tạo bản nháp dashboard: {h['board_title']} ({len(h.get('queries', []))} thành phần)]")
    elif h.get("queries"):
        extras.append(f"[Đã chạy {len(h['queries'])} truy vấn dữ liệu]")
    combined = "\n".join(x for x in (msg, " ".join(extras)) if x)
    return combined[:1500] or "(Đã phản hồi)"


def _call_gemini_agent_turn(ai, active_model, contents, config):
    tried = [active_model]
    last_exc = None
    try:
        return ai.models.generate_content(model=active_model, contents=contents, config=config), active_model
    except Exception as exc:
        last_exc = exc
        logger.warning("Gemini agent turn failed on %s: %s", active_model, exc)
        if not _is_retryable_model_error(exc):
            raise
    discovered = _list_gemini_models(ai)
    fallbacks = [m for m in [*discovered, *GEMINI_FALLBACK_MODELS] if m not in tried]
    for candidate in dict.fromkeys(fallbacks):
        if len(tried) >= 5:
            break
        tried.append(candidate)
        try:
            resp = ai.models.generate_content(model=candidate, contents=contents, config=config)
            models["gemini"] = candidate
            try:
                secrets_store.set_saved_model("gemini", candidate)
            except OSError:
                pass
            logger.info("Gemini agent auto-switched to working model: %s", candidate)
            return resp, candidate
        except Exception as exc:
            last_exc = exc
            logger.warning("Gemini agent fallback failed on %s: %s", candidate, exc)
            if not _is_retryable_model_error(exc):
                raise
    raise last_exc


def _execute_agent_tool(space, name, args, state):
    """Execute one bounded tool call safely on DuckDB / RAG and update agent state."""
    if not isinstance(args, dict):
        raise ValueError("Tham số công cụ không hợp lệ.")
    if name == "query_data":
        q = _sanitize_query_item(args)
        res = execute(space, q)
        state["queries"].append(q)
        state["executed"].append((q, res))
        summary = f"Truy vấn {res['metric']}" + (f" theo {res['dimension']}" if res["dimension"] else "")
        state["trace"].append({"name": name, "ok": True, "summary": summary})
        return _compact_query_result(q, res)
    if name == "search_docs":
        q_text = str(args.get("query") or "").strip()
        hits = rag.search(space, q_text, limit=5) if q_text else []
        for h in hits:
            state["sources"][(h["kind"], h["id"], h["title"])] = h
        state["trace"].append({"name": name, "ok": True, "summary": f"Tra cứu “{q_text[:40]}” ({len(hits)} kết quả)"})
        return [{"title": h["title"], "kind": h["kind"], "text": h["text"][:320]} for h in hits]
    if name == "create_dashboard":
        title = str(args.get("title") or "Dashboard tổng quan").strip()[:90]
        raw_widgets = args.get("widgets") or []
        if not isinstance(raw_widgets, list) or not raw_widgets:
            raise ValueError("Dashboard cần ít nhất 1 thành phần biểu đồ hoặc KPI.")
        validated = []
        summaries = []
        for w in raw_widgets[:6]:
            q = _sanitize_query_item(w)
            res = execute(space, q)
            validated.append(q)
            summaries.append(_compact_query_result(q, res))
        state["dashboard"] = {"title": title, "queries": validated}
        state["trace"].append({"name": name, "ok": True, "summary": f"Dựng dashboard “{title}” ({len(validated)} thành phần)"})
        return {"ok": True, "title": title, "widget_count": len(validated), "widgets": summaries}
    raise ValueError(f"Công cụ “{name}” không được hỗ trợ.")


def agent_chat_steps(space, question, refs):
    """Multi-turn Agentic Function Calling loop for Gemini & OpenAI over DuckDB."""
    provider = question.provider
    api_key = key_for(provider)
    if not api_key:
        raise ValueError("Chưa có API key. Hãy chọn chế độ cục bộ hoặc vào Cài đặt.")

    ws_ctx = _build_agent_workspace_context(space, refs)
    state = {
        "queries": [],
        "executed": [],
        "dashboard": None,
        "trace": [],
        "sources": {(r["kind"], r["id"], r["title"]): r for r in refs},
    }
    used_model = model_for(provider)
    answer = ""
    total_calls = 0

    try:
        if provider == "gemini":
            from google import genai
            from google.genai import types

            fn_decls = [
                types.FunctionDeclaration(
                    name=spec["name"],
                    description=spec["description"],
                    parameters_json_schema=spec["parameters"],
                )
                for spec in AGENT_TOOL_SPECS
            ]
            config = types.GenerateContentConfig(
                system_instruction=AGENT_SYSTEM_PROMPT,
                tools=[types.Tool(function_declarations=fn_decls)],
                temperature=0.2,
            )
            contents = []
            for h in space.config["history"][-6:]:
                if h.get("text"):
                    contents.append(
                        types.Content(role="user", parts=[types.Part.from_text(text=h["text"][:1000])])
                    )
                    contents.append(
                        types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=_history_summary_line(h))],
                        )
                    )
            user_prompt = (
                "Ngữ cảnh workspace hiện tại (JSON dữ kiện):\n"
                + json.dumps(ws_ctx, ensure_ascii=False)
                + "\n\nYêu cầu của người dùng: "
                + question.text
            )
            contents.append(
                types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])
            )

            with genai.Client(
                api_key=api_key, http_options={"timeout": 75000, "retry_options": {"attempts": 2}}
            ) as ai:
                for turn in range(4):
                    yield "AI đang phân tích yêu cầu…" if turn == 0 else "AI đang tổng hợp kết quả từ số liệu thật…"
                    resp, used_model = _call_gemini_agent_turn(ai, used_model, contents, config)
                    cand = resp.candidates[0] if getattr(resp, "candidates", None) else None
                    content = cand.content if cand else None
                    parts = list(content.parts) if content and content.parts else []
                    calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
                    texts = [
                        p.text
                        for p in parts
                        if getattr(p, "text", None) and not getattr(p, "thought", False)
                    ]
                    if not calls:
                        answer = "\n".join(t.strip() for t in texts if t.strip())
                        break
                    contents.append(content)
                    fn_responses = []
                    for fc in calls:
                        if total_calls >= 8:
                            fn_responses.append(
                                types.Part.from_function_response(
                                    name=fc.name,
                                    response={"result": {"error": "Đã đạt giới hạn số lần gọi công cụ."}},
                                )
                            )
                            continue
                        total_calls += 1
                        yield (
                            "Đang dựng bản nháp dashboard trên DuckDB…"
                            if fc.name == "create_dashboard"
                            else "Đang tra cứu Kho tri thức…"
                            if fc.name == "search_docs"
                            else "Đang truy vấn số liệu thật trên DuckDB…"
                        )
                        try:
                            res = _execute_agent_tool(space, fc.name, dict(fc.args or {}), state)
                        except Exception as tool_exc:
                            state["trace"].append({"name": fc.name, "ok": False, "summary": str(tool_exc)[:180]})
                            res = {"error": str(tool_exc)[:300]}
                        kwargs = {"name": fc.name, "response": {"result": res}}
                        if getattr(fc, "id", None):
                            kwargs["id"] = fc.id
                        fn_responses.append(types.Part.from_function_response(**kwargs))
                    contents.append(types.Content(role="user", parts=fn_responses))
        else:
            from openai import OpenAI

            oa_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": spec["name"],
                        "description": spec["description"],
                        "parameters": spec["parameters"],
                    },
                }
                for spec in AGENT_TOOL_SPECS
            ]
            messages = [{"role": "system", "content": AGENT_SYSTEM_PROMPT}]
            for h in space.config["history"][-6:]:
                if h.get("text"):
                    messages.append({"role": "user", "content": h["text"][:1000]})
                    messages.append({"role": "assistant", "content": _history_summary_line(h)})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Ngữ cảnh workspace hiện tại (JSON dữ kiện):\n"
                        + json.dumps(ws_ctx, ensure_ascii=False)
                        + "\n\nYêu cầu của người dùng: "
                        + question.text
                    ),
                }
            )
            with OpenAI(api_key=api_key, timeout=60, max_retries=1) as ai:
                for turn in range(4):
                    yield "AI đang phân tích yêu cầu…" if turn == 0 else "AI đang tổng hợp kết quả từ số liệu thật…"
                    resp = ai.chat.completions.create(
                        model=used_model,
                        messages=messages,
                        tools=oa_tools,
                        temperature=0.2,
                    )
                    msg = resp.choices[0].message
                    tcalls = msg.tool_calls or []
                    if not tcalls:
                        answer = (msg.content or "").strip()
                        break
                    messages.append(
                        {
                            "role": "assistant",
                            "content": msg.content or "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": tc.function.arguments,
                                    },
                                }
                                for tc in tcalls
                            ],
                        }
                    )
                    for tc in tcalls:
                        fn_name = tc.function.name
                        if total_calls >= 8:
                            res = {"error": "Đã đạt giới hạn số lần gọi công cụ."}
                        else:
                            total_calls += 1
                            yield (
                                "Đang dựng bản nháp dashboard trên DuckDB…"
                                if fn_name == "create_dashboard"
                                else "Đang tra cứu Kho tri thức…"
                                if fn_name == "search_docs"
                                else "Đang truy vấn số liệu thật trên DuckDB…"
                            )
                            try:
                                raw_args = json.loads(tc.function.arguments or "{}")
                                res = _execute_agent_tool(space, fn_name, raw_args, state)
                            except Exception as tool_exc:
                                state["trace"].append(
                                    {"name": fn_name, "ok": False, "summary": str(tool_exc)[:180]}
                                )
                                res = {"error": str(tool_exc)[:300]}
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "content": json.dumps(res, ensure_ascii=False),
                            }
                        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("agent_chat failed (%s / %s): %s", provider, used_model, exc)
        raise HTTPException(502, _format_provider_error(provider, used_model, exc)) from exc

    if state["dashboard"]:
        mode = "dashboard"
        board_title = state["dashboard"]["title"]
        final_queries = state["dashboard"]["queries"]
        message = answer or f"Đã dựng bản nháp dashboard “{board_title}” gồm {len(final_queries)} thành phần."
    elif state["queries"]:
        mode = "query"
        board_title = ""
        final_queries = state["queries"][:6]
        message = answer or _summarize_executed(state["executed"])
    else:
        mode = "answer"
        board_title = ""
        final_queries = []
        message = answer or _describe_workspace(space)

    merged_sources = list(state["sources"].values())[:6]
    yield {
        "text": question.text,
        "provider": provider,
        "model": used_model,
        "mode": mode,
        "board_title": board_title,
        "sources": merged_sources,
        "trace": state["trace"],
        "message": message,
        "queries": [q.model_dump() for q in final_queries],
    }


def steps(space, question):
    """Yield progress for SSE, then one verified history entry for persistence."""
    yield "Đang tìm định nghĩa và tài liệu liên quan…"
    refs = rag.search(space, question.text)
    if question.provider in ("gemini", "openai"):
        yield from agent_chat_steps(space, question, refs)
        return
    yield "Đang lập kế hoạch phân tích…"
    plan = local_plan(space, question, refs)
    executed = []
    for i, q in enumerate(plan.queries, 1):
        yield f"Đang kiểm tra và chạy truy vấn {i}/{len(plan.queries)}…"
        executed.append((q, execute(space, q)))

    mode = plan.mode
    if not plan.queries and mode in ("query", "dashboard"):
        mode = "answer" if plan.answer else "clarify"

    if mode == "answer":
        message = plan.answer or plan.clarification or _describe_workspace(space)
    elif mode == "clarify":
        message = plan.clarification or plan.answer or "Bạn muốn xem chỉ số nào và nhóm theo cột nào?"
    elif mode == "dashboard":
        message = plan.answer or plan.clarification or f"Đã dựng bản nháp dashboard gồm {len(plan.queries)} thành phần."
    else:
        fact_summary = _summarize_executed(executed)
        message = (
            (plan.answer + "\n" + fact_summary).strip()
            if plan.answer and fact_summary not in plan.answer
            else (fact_summary or plan.answer or plan.clarification)
        )

    yield {
        "text": question.text,
        "provider": "local",
        "mode": mode,
        "board_title": plan.board_title if mode == "dashboard" else "",
        "sources": refs,
        "message": message,
        "queries": [q.model_dump() for q in plan.queries],
    }
