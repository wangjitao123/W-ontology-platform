"""方案 B：按问题类型路由 —— "受治理口径" 还是 "临时分析"。

核心思路：
    Cube 答不了任意 SQL（它只能拼 measure/dimension/filter），但它的数是受治理的。
    Auto-Ontology 能编任意 SQL，但它的数不属于任何口径。

    所以不做"串起来"，而是**分流 + 标注**：
        能用已定义指标回答的问题 → Cube      → governed = true
        其余问题                 → Auto-Ontology → governed = false（明确标注）
        兜底引擎不可用           → 如实报告 unavailable，绝不伪造答案

分类器用项目已有的 LLM 客户端（DeepSeek），而不是硬编码关键词——
因为"资产总额"和"总资产"这种同义表述靠字符串匹配很容易漏。
LLM 只做"选指标 + 填参数"，不做 SQL 生成：SQL 仍由 Cube 按模型生成，
所以哪怕是 LLM 也无法绕过口径。
"""
from __future__ import annotations

import datetime
import json
import logging
import re
import time
from typing import Any

from sqlalchemy.orm import Session

from app.services import adhoc_client
from app.services.adhoc_client import AdHocUnavailable
from app.services.metrics_cube import CubeClient, CubeError, query_client

logger = logging.getLogger(__name__)

# 交给 LLM 的目录最多列多少个指标/维度（避免 prompt 过长）
_MAX_MEASURES_PER_CUBE = 60
_MAX_DIMENSIONS_PER_CUBE = 40

_CLASSIFY_SYSTEM = """你是数据平台的问数路由器。你的唯一任务是判断问题该由哪个引擎回答，并给出查询参数。

有两个引擎：
1. cube —— 指标层。只能查"已定义的指标 + 维度 + 过滤"。数是受治理的、口径统一的。
2. ad_hoc —— 临时分析。能写任意 SQL。数不受治理，只能作为探索参考。

判断规则：
- 如果问题能用下面目录里**已存在的指标**回答（哪怕需要按维度分组、按时间聚合），选 cube。
- 如果问题需要目录里没有的计算（窗口函数、跨行比较、自定义公式、关联多表的新口径），选 ad_hoc。
- **优先 cube**：目录里能对上一个指标就选 cube。不要因为"这个词可能有好几种业务含义"
  就退到 ad_hoc —— 口径歧义该由指标定义和语义约束去解释，不是一个不回答的理由。
- **维度在目录里找不到时，不要整题转 ad_hoc**。比如问"A班产量"，目录里没有班组维度：
  仍然选 cube、只用产量指标（不加班组过滤），把"未按班组过滤"写进 reason。
  平台会把这个缺口显式提示给用户 —— 给一个标好口径的数是可用的，不给数只能算失败。
- 只有当你确认目录里**没有任何指标**能做这个计算时，才选 ad_hoc。
- 如果用户**不是在问数据**（打招呼、道谢、问你能做什么、随便聊一句），选 chat：
  输出 {"route":"chat","reply":"一句简短回应 + 2~3 个能问的例子"}，**不要填 query**。
  ⚠️ 绝不要为了凑一个指标就把寒暄映射成某个业务指标 —— 那会答出莫名其妙的数字。

输出严格 JSON，不要多余文字：
{"route":"cube"|"ad_hoc"|"chat","reason":"一句话理由","query":{"measures":["cube.measure"],"dimensions":["cube.dimension"],"filters":[{"member":"cube.dimension","operator":"equals","values":["值"]}],"timeDimensions":[{"dimension":"cube.dim","granularity":"month"}],"limit":50}}

约束：
- 选 cube 时 measures 必须来自目录，且至少一个。
- dimensions/filters/timeDimensions 可选，成员也必须来自目录。
- 数字类过滤用 equals；时间不要写死成 filters，优先用 timeDimensions。
- **问题里出现了时间词（今天/昨天/本月/近7天…）时，timeDimensions 必须带 dateRange**
  （today / yesterday / this month / last month / last 7 days …），只写 granularity 不算。
- 维度过滤的 values 用库里可能的值；拿不准就把值写成问题里的原词，平台会去对齐真实枚举。
"""


def _format_catalog(cubes: list[dict[str, Any]]) -> str:
    """把 Cube 目录压成紧凑文本喂给 LLM。"""
    lines: list[str] = []
    for c in cubes:
        measures = c.get("measures") or []
        dims = c.get("dimensions") or []
        if not measures:
            continue
        lines.append(f"\n## {c['name']} — {c.get('title') or ''}")
        for m in measures[:_MAX_MEASURES_PER_CUBE]:
            term = _short_title(m.get("title"), c.get("title") or "")
            lines.append(f"- M {m['name']} = {term}")
        for d in dims[:_MAX_DIMENSIONS_PER_CUBE]:
            term = _short_title(d.get("title"), c.get("title") or "")
            lines.append(f"- D {d['name']} = {term} ({d.get('type')})")
    return "\n".join(lines)


def _short_title(title: str | None, cube_title: str) -> str:
    """Cube 的 title 是 "{cube标题} {成员标题}"，去掉前缀留下可读的中文名。"""
    t = (title or "").strip()
    if cube_title and t.startswith(cube_title):
        t = t[len(cube_title):].strip()
    return t or "(未命名)"


def _parse_json(text: str) -> dict[str, Any] | None:
    """从模型输出里抠出 JSON（容忍 ```json 包裹）。"""
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.split("```")[1] if "```" in s[3:] else s
        s = s.lstrip("json").strip()
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(s[start:end + 1])
    except json.JSONDecodeError:
        return None


def _validate_query(
    query: dict[str, Any], catalog_by_cube: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """校验 LLM 给的查询：指标/维度必须真实存在，否则拒绝。

    这一步是"LLM 不能越过口径"的保证——它只能选已定义的成员，
    编不出一个新指标。Cube 本身也会拒绝未知成员，这里提前给出可读原因。
    """
    measures = [m for m in (query.get("measures") or []) if isinstance(m, str)]
    if not measures:
        return None, "没有选出任何指标"

    valid_measures: set[str] = set()
    valid_dims: set[str] = set()
    for c in catalog_by_cube.values():
        valid_measures.update(m["name"] for m in (c.get("measures") or []))
        valid_dims.update(d["name"] for d in (c.get("dimensions") or []))

    bad = [m for m in measures if m not in valid_measures]
    if bad:
        return None, f"指标不存在: {', '.join(bad[:3])}"

    dims = [d for d in (query.get("dimensions") or []) if isinstance(d, str)]
    bad_dims = [d for d in dims if d not in valid_dims]
    if bad_dims:
        return None, f"维度不存在: {', '.join(bad_dims[:3])}"

    filters = []
    for f in (query.get("filters") or []):
        if isinstance(f, dict) and f.get("member") in valid_dims and f.get("values"):
            filters.append({
                "member": f["member"],
                "operator": f.get("operator") or "equals",
                "values": f["values"],
            })

    time_dims = []
    for t in (query.get("timeDimensions") or []):
        if isinstance(t, dict) and t.get("dimension") in valid_dims:
            entry = {"dimension": t["dimension"]}
            if t.get("granularity"):
                entry["granularity"] = t["granularity"]
            if t.get("dateRange"):
                # 模型可能给 ["today"] 这种单元素数组，Cube 会当区间解析 → 0 行
                fixed = _normalize_date_range(t["dateRange"])
                if fixed is not None:
                    entry["dateRange"] = fixed
            time_dims.append(entry)

    clean: dict[str, Any] = {"measures": measures, "limit": min(int(query.get("limit") or 50), 500)}
    if dims:
        clean["dimensions"] = dims
    if filters:
        clean["filters"] = filters
    if time_dims:
        clean["timeDimensions"] = time_dims
    return clean, None


# ── 问题里的相对时间 → Cube dateRange ─────────────────────────
# 为什么放在平台侧、而不是让 LLM 直接填：
#   实测模型给出的是 timeDimensions:[{dimension:..., granularity:"day"}]，
#   **没有 dateRange** —— 于是"今天做了多少台"变成"按天列出全部历史"，
#   用户拿到的是空结果或一长串无关日期。时间词是确定性信息，不该交给模型猜。
_TIME_RANGES: list[tuple[tuple[str, ...], str]] = [
    (("近7天", "近七天", "最近7天", "过去7天", "近一周", "最近一周"), "last 7 days"),
    (("近30天", "近三十天", "最近30天", "过去30天", "近一个月", "最近一个月"), "last 30 days"),
    (("近3个月", "最近3个月", "近三个月", "过去3个月"), "last 3 months"),
    (("近半年", "最近半年", "过去半年"), "last 6 months"),
    (("今天", "今日", "当天", "本日"), "today"),
    (("昨天", "昨日"), "yesterday"),
    (("上周", "上一周", "上个星期"), "last week"),
    (("本周", "这周", "这星期", "本星期"), "this week"),
    (("上月", "上个月", "上一月"), "last month"),
    (("本月", "这个月", "当月", "这月"), "this month"),
    (("去年", "上一年", "上年度"), "last year"),
    (("今年", "本年度", "本年", "年初至今"), "this year"),
]


def _infer_date_range(question: str) -> tuple[str, str] | None:
    """从问题里认出相对时间。返回 (Cube dateRange, 命中的原词)。"""
    for words, rng in _TIME_RANGES:
        for w in words:
            if w in question:
                return rng, w
    return None


def _apply_time_range(
    question: str,
    query: dict[str, Any],
    catalog_by_cube: dict[str, dict[str, Any]],
) -> str | None:
    """把问题里的"今天/本月"落到 Cube 的 dateRange 上。

    两种情况：
      · 模型已经给了 timeDimensions → 只补缺失的 dateRange，不动它的 granularity
      · 模型没给（常见）→ 用该 cube 模型里**第一个 time 维度**补一个
        （模型 YAML 里时间维度是按"主时间"在前写的，比如 mom_output 是 real_end_time）

    返回一句给用户看的说明，没命中返回 None。
    """
    hit = _infer_date_range(question)
    if not hit:
        return None
    rng, word = hit

    time_dims = query.get("timeDimensions") or []
    if time_dims:
        patched = False
        for t in time_dims:
            if not isinstance(t, dict):
                continue
            # 模型可能已经给了 dateRange，但可能是 ["today"] 这种数组 → 规整掉
            if t.get("dateRange"):
                fixed = _normalize_date_range(t["dateRange"])
                if fixed is not None and fixed != t["dateRange"]:
                    t["dateRange"] = fixed
            else:
                t["dateRange"] = rng
                patched = True
        if patched:
            # 只说了"今天"就是一天，再按天分组没意义，去掉 granularity
            if rng in ("today", "yesterday"):
                for t in time_dims:
                    if isinstance(t, dict):
                        t.pop("granularity", None)
            return f"时间按「{word}」理解为 {rng}"
        return None

    measures = query.get("measures") or []
    if not measures or not isinstance(measures[0], str):
        return None
    cube_name = measures[0].split(".", 1)[0]
    dims = (catalog_by_cube.get(cube_name) or {}).get("dimensions") or []
    time_dim = next((d for d in dims if d.get("type") == "time"), None)
    if not time_dim:
        return None

    query["timeDimensions"] = [{"dimension": time_dim["name"], "dateRange": rng}]
    short = time_dim["name"].split(".", 1)[-1]
    return f"时间按「{word}」理解为 {rng}（过滤 {short}）"


# ── 维度枚举值解析 ───────────────────────────────────────────
# 为什么必须有这一层：
#   用户问"今天总装车间做了多少台"，模型填的是 workshop_name = "总装车间"，
#   而库里实际叫「深途总装车间」。equals 精确匹配 → 0 行 → 界面显示"没有查到数据"。
#   数据其实在（今天 69 台）。这类"名字差一个字"的问题靠调 prompt 治不住，
#   必须在执行前拿真实枚举值对一遍。
_ENUM_TTL_SECONDS = 300
_ENUM_CACHE: dict[str, tuple[float, list[str]]] = {}
_ENUM_MAX_VALUES = 500


def _distinct_values(client: CubeClient, member: str) -> list[str]:
    """取某个维度的全部取值（带 5 分钟缓存，避免每问一次就打一遍库）。"""
    now = time.monotonic()
    cached = _ENUM_CACHE.get(member)
    if cached and now - cached[0] < _ENUM_TTL_SECONDS:
        return cached[1]
    try:
        result = client.load({"dimensions": [member], "limit": _ENUM_MAX_VALUES})
    except CubeError as e:
        logger.warning("取维度枚举失败 %s: %s", member, e.message)
        return []
    values = [
        str(row.get(member))
        for row in (result.get("data") or [])
        if row.get(member) is not None
    ]
    _ENUM_CACHE[member] = (now, values)
    return values


def _is_subsequence(needle: str, haystack: str) -> bool:
    """needle 的字符是否按顺序出现在 haystack 里（不要求连续）。"""
    it = iter(haystack)
    return all(ch in it for ch in needle)


def _match_enum_values(asked: str, actual: list[str]) -> list[str]:
    """把一个用户说法对到真实枚举值，可能对到多个。返回 [] 表示完全对不上。

    中文说法和库里的值常常差一两个字，实测过的三种情况：
      「深途总装车间」→ 精确命中
      「总装车间」    → 库里两个车间都含这四个字（深途总装 / 自卸车总装），
                        按两个一起过滤才是用户的本意，所以返回 2 个 → IN
      「自卸车车间」  → 库里叫「自卸车总装车间」，省了中间两个字 → 子序列匹配

    最后一步要求覆盖率 ≥0.6，否则「车间」这种泛词会把所有车间都当命中。
    """
    a = (asked or "").strip()
    if not a or not actual:
        return []

    def norm(s: str) -> str:
        return (s or "").strip().lower().replace(" ", "")

    if a in actual:
        return [a]

    na = norm(a)
    eq = [v for v in actual if norm(v) == na]
    if eq:
        return eq

    contains = [v for v in actual if na in norm(v) or norm(v) in na]
    if contains:
        return contains

    if len(na) >= 3:
        subs = [
            v for v in actual
            if _is_subsequence(na, norm(v)) and len(na) / max(len(norm(v)), 1) >= 0.6
        ]
        if subs:
            return subs
    return []


def _resolve_filters(
    query: dict[str, Any],
    catalog_by_cube: dict[str, dict[str, Any]],
    client: CubeClient,
) -> list[str]:
    """把 filters 里的枚举值对到真实取值；对不上的过滤条件直接摘掉并说明。

    摘掉而不是保留：保留会让查询返回 0 行，用户看到"没有查到数据"，
    比"没按车间过滤，但告诉你为什么"更误导。这里宁可给出全量并解释。
    """
    notes: list[str] = []
    filters = query.get("filters") or []
    if not filters:
        return notes

    kept: list[dict[str, Any]] = []
    for f in filters:
        member = f.get("member")
        values = f.get("values") or []
        cube_name = (member or "").split(".", 1)[0]
        dims = (catalog_by_cube.get(cube_name) or {}).get("dimensions") or []
        dim = next((d for d in dims if d.get("name") == member), None)
        if dim is None or dim.get("type") != "string":
            kept.append(f)
            continue

        actual = _distinct_values(client, member)
        if not actual:
            # 取不到枚举（数据源异常/维度基数过大）→ 不动，交给 Cube 自己判断
            kept.append(f)
            continue

        short_member = member.split(".", 1)[-1]
        resolved: list[str] = []
        missed: list[str] = []
        for v in values:
            hit = _match_enum_values(str(v), actual)
            if not hit:
                missed.append(str(v))
            elif len(hit) > 1:
                resolved.extend(hit)
                notes.append(
                    f"「{v}」匹配到 {len(hit)} 个{short_member}：{'、'.join(hit)}，"
                    f"已按这几个一起过滤"
                )
            elif hit[0] != str(v):
                resolved.extend(hit)
                notes.append(f"「{v}」按{short_member}的实际取值匹配为「{hit[0]}」")
            else:
                resolved.extend(hit)

        # 去重且保序
        resolved = list(dict.fromkeys(resolved))

        if resolved:
            kept.append({**f, "values": resolved})
        elif missed:
            sample = "、".join(actual[:6])
            notes.append(
                f"过滤条件 {short_member}={'/'.join(missed)} 在库里没有对应值"
                f"（实际取值如：{sample}），已忽略该过滤条件"
            )

    if kept:
        query["filters"] = kept
    else:
        query.pop("filters", None)
    return notes


def _normalize_cube_query(
    question: str,
    query: dict[str, Any],
    catalog_by_cube: dict[str, dict[str, Any]],
) -> list[str]:
    """执行前的最后一道确定性修正：补时间范围、校枚举值。"""
    notes: list[str] = []
    time_note = _apply_time_range(question, query, catalog_by_cube)
    if time_note:
        notes.append(time_note)
    try:
        notes.extend(_resolve_filters(query, catalog_by_cube, CubeClient()))
    except Exception as e:  # noqa: BLE001 - 枚举层挂了不该让问数失败
        logger.warning("枚举值解析失败: %s", e)
    return notes


def _classify(db: Session, question: str, cubes: list[dict[str, Any]]) -> dict[str, Any]:
    """让 LLM 判断走哪条路，并给出 cube 查询。"""
    from app.services.llm_resolver import get_llm_client, get_model_name

    catalog_text = _format_catalog(cubes)
    client = get_llm_client(db, scene="data")
    model = get_model_name(db, scene="data")

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _CLASSIFY_SYSTEM},
            {
                "role": "user",
                "content": (
                    # 必须给当前日期：不给的话模型会把"11月1日"猜成 2024 年（实测过），
                    # 于是查出一片空数据，用户以为没数，其实是查错年份。
                    f"今天是 {datetime.date.today():%Y-%m-%d}。"
                    "问题里的相对时间按今天换算；只写到月日（如「11月1日」）时按今年算。\n\n"
                    f"指标目录：{catalog_text}\n\n问题：{question}"
                ),
            },
        ],
        temperature=0,
        # 推理型模型（如 GLM-5.3-Flash、DeepSeek-R1）会把 token 花在思考上：
        # 实测 36 个 cube / 2 万字目录做路由时，思考就用了 566~909 个 token。
        # 原来写 800，复杂问法会把预算耗光、content 返回空，
        # 于是 _parse_json 失败 → 悄悄降级成 ad_hoc。给到 2000 留足余量。
        max_tokens=2000,
    )
    text = (resp.choices[0].message.content or "") if resp.choices else ""
    parsed = _parse_json(text)
    if not parsed:
        return {"route": "ad_hoc", "reason": "模型输出无法解析为 JSON", "raw": text[:300]}
    return parsed


def answer(
    db: Session,
    question: str,
    target_db: str | None = None,
    force: bool = False,
    user_token: str | None = None,
) -> dict[str, Any]:
    """回答一个问题：先试受治理的指标层，再退到临时分析，全程标注来源。

    `target_db` 只影响临时分析路径（Cube 路径与具体库无关，它查的是已定义指标）。

    `force=True` 时跳过语义护栏的硬拦截（用于人工复核时查看原始结果）。

    `user_token` 是调用方的 SSO/dev token。配了 ``ADG_GATEWAY_URL`` 时，
    Cube 数据查询走 adg 权限网关（认人+准入+脱敏+审计），而非直连 Cube。
    留空则直连 Cube（无权限治理）。元数据（list_cubes）始终直连 Cube。
    """
    question = (question or "").strip()
    if not question:
        return {"ok": False, "reason": "empty_question", "message": "问题不能为空"}

    # 0) 寒暄直接答，不路由、不查库。
    #    不拦的话会被"必须选一个指标"的约束硬掰成业务问题，答出无关数字。
    if _is_chitchat(question):
        return {
            "ok": True,
            "route": "chat",
            "governed": None,
            "source": "对话",
            "answer": _CHAT_REPLY,
            "rowCount": 0,
            "data": [],
            "suggestions": [
                "今天总装车间做了多少台",
                "本月一次合格率多少",
                "今天设备停机多久",
            ],
        }

    # 1) 拉目录
    try:
        cubes = CubeClient().list_cubes()
    except CubeError as e:
        return {
            "ok": False, "route": "cube", "governed": True,
            "reason": e.reason, "message": e.message,
        }

    catalog_by_cube = {c["name"]: c for c in cubes}

    # 2) 分类
    try:
        decision = _classify(db, question, cubes)
    except Exception as e:  # noqa: BLE001 - LLM 挂了就退到临时分析，不阻塞
        logger.warning("分类器调用失败: %s", e)
        decision = {"route": "ad_hoc", "reason": f"分类器不可用：{e}"}

    route = decision.get("route") if decision.get("route") in ("cube", "ad_hoc", "chat") else "ad_hoc"
    reason = decision.get("reason") or ""

    # 2.5) 模型也判成"不是在问数据"（关键词没覆盖到的说法，比如"你能干点啥"）
    if route == "chat":
        reply = (decision.get("reply") or "").strip() or _CHAT_REPLY
        return {
            "ok": True,
            "route": "chat",
            "governed": None,
            "source": "对话",
            "answer": reply,
            "decision": reason,
            "rowCount": 0,
            "data": [],
            "suggestions": [
                "今天总装车间做了多少台",
                "本月一次合格率多少",
                "今天设备停机多久",
            ],
        }

    # 3) Cube 路径
    if route == "cube":
        raw_query = decision.get("query") or {}
        raw_measures = [m for m in (raw_query.get("measures") or []) if isinstance(m, str)]

        # 0) 语义层已定性"不支持"的指标，先于执行返回原因（见 _refusal_for）。
        #    必须带上 cube 目标，否则 WMS 的「不支持产线/工位」会拦掉 MOM 的工位节拍。
        cubes_in_query = {m.split(".", 1)[0] for m in raw_measures if "." in m}
        refusal = _refusal_for(db, question, [("cube", c) for c in cubes_in_query])
        if refusal:
            return {
                "ok": False,
                "route": "cube",
                "governed": True,
                "source": "语义层（该指标明确不支持）",
                "reason": "metric_not_supported",
                "message": refusal.get("remedy") or refusal.get("description") or refusal.get("name"),
                "guardrails": [refusal],
                "blocked": True,
                "bypassable": False,
            }

        # 跨 cube 混查：Cube 只有在模型里显式定义了 join path 才能一起查，
        # 否则直接抛 SQL 错误（实测报 "Can't find join path to join 'mom_plan','mom_output'"）。
        # 与其把这条底层报错甩给用户，不如说清"这两个指标不在同一张模型里，请分开问"。
        if len(cubes_in_query) > 1:
            return {
                "ok": False,
                "route": "cube",
                "governed": True,
                "reason": "cross_cube_query",
                "message": (
                    f"一次只能查同一组模型里的指标：这次选了 "
                    f"{'、'.join(sorted(cubes_in_query))}，它们之间没有预先定义的关联路径。"
                    "请分开问（比如先问实际产量，再问计划产量）。"
                ),
                "query": raw_query,
                "guardrails": _guardrails(db, question, [("cube", c) for c in cubes_in_query]),
            }

        query, bad = _validate_query(raw_query, catalog_by_cube)
        if query is None:
            # LLM 选的指标不存在 → 不硬查，直接退到临时分析并说明原因
            return _answer_adhoc(db, question, f"指标层无法承接（{bad}）", target_db, force)

        # 执行前的确定性修正：补 dateRange、把枚举值对到真实取值。
        # 不做这两步，会出现"路由正确但答案是没有查到数据"（实测过）。
        norm_notes = _normalize_cube_query(question, query, catalog_by_cube)

        # 未来年份直接拦住：实测问"2027年产量"因为模型没给时间窗，
        # Cube 把全量历史加总（117,185 台）当成 2027 年的答案返回。
        # 一个错的确定数字比"没有数据"危险得多。
        future_year = _future_year_in(question)
        if future_year:
            return {
                "ok": True, "route": "cube", "governed": True,
                "source": "Cube（受治理口径）",
                "note": "结果来自已定义的指标口径，不同人问同一个问题会得到同一个数。",
                "answer": (
                    f"{future_year} 年还没到，没有可查的数据"
                    f"（现在是 {datetime.date.today().year} 年 "
                    f"{datetime.date.today().month} 月）。"
                ),
                "query": query, "data": [], "rowCount": 0,
                "notes": norm_notes, "guardrails": [],
                "decision": reason,
            }

        # 问句里点了名、但库里对不上的维度值，不能"丢掉过滤条件照常出数"。
        # 实测：「自卸车间上月产量」→ 过滤被丢弃后返回全车间数据，
        # 用户看到的是全厂的数却以为是自卸车间的；「装配车间」这种根本不存在的
        # 名字同样会返回全量。宁可回一句"没找到这个车间"，也不给一个错归属的数。
        dropped = [n for n in norm_notes if "已忽略该过滤条件" in n]
        if dropped:
            asked = "、".join(
                f"{f.get('member', '').split('.')[-1]}={('、'.join(map(str, f.get('values') or [])))}"
                for f in (query.get("filters") or []) if isinstance(f, dict)
            )
            valid: list[str] = []
            for note in dropped:
                m = re.search(r"实际取值如：([^）)]+)", note)
                if m:
                    valid = [v.strip() for v in re.split(r"[、,，]", m.group(1)) if v.strip()]
                    break
            tip = f"可选值：{'、'.join(valid)}。" if valid else ""
            return {
                "ok": True, "route": "cube", "governed": True,
                "source": "Cube（受治理口径）",
                "note": "结果来自已定义的指标口径，不同人问同一个问题会得到同一个数。",
                "answer": (
                    f"没找到你说的这个取值（{asked or '过滤条件'}），"
                    f"所以没有出数 —— 换个写法或换个值再问一次。{tip}"
                ),
                "query": query, "data": [], "rowCount": 0,
                "notes": norm_notes, "guardrails": [],
                "decision": reason,
            }

        # 问句要的维度/指标有没有被兑现？没有就明说，不能静默返回全量。
        caveat_notes, caveat_warn = _dimension_caveats(question, query)
        norm_notes.extend(caveat_notes)

        # 语义层护栏：**执行前**检查。这里能拦住已经证实的错数类型
        # （如对跨 143 天的快照表直接 SUM，实测膨胀 89 倍）。
        cube_name_for_guard = ""
        measures_for_guard = query.get("measures") or []
        if measures_for_guard and isinstance(measures_for_guard[0], str):
            cube_name_for_guard = measures_for_guard[0].split(".", 1)[0]

        verdict = _check_cube_guardrails(db, query, cube_name_for_guard)
        if verdict.blocking and not force:
            return _blocked_response(
                question, "cube", query, reason, verdict,
            )

        try:
            result = query_client(user_token).load(query)
        except CubeError as e:
            return {
                "ok": False, "route": "cube", "governed": True,
                "reason": e.reason, "message": e.message,
                "query": query, "decision": reason,
            }

        rows = result.get("data") or []

        # 空结果兜底：问题里没提时间、但模型自己加了相对时间窗（且结果为空）时，
        # 说明那个时间窗里压根没数据 —— 典型是 T+1 指标（资金余额、库龄快照）
        # 问"今天"必然是空。这时退回"最近一天"，比甩一句"没有查到数据"有用得多。
        if not rows:
            retried_rows, retry_note = _retry_without_invented_range(question, query, user_token)
            if retried_rows:
                rows = retried_rows
                result = {"data": rows}
                if retry_note:
                    norm_notes.append(retry_note)

        # 语义层：把与这个问题相关的约束挂上去。
        # 指标口径能保证"数怎么算"，约束保证"别这么用"——两者缺一，
        # agent 仍然可能得到结构合法、业务错误的结论。
        cube_name = ""
        measures = query.get("measures") or []
        if measures and isinstance(measures[0], str):
            cube_name = measures[0].split(".", 1)[0]
        guardrails = _guardrails(
            db, question, [("cube", cube_name)] if cube_name else [],
        )

        # 答案里用中文名而不是 first_pass_rate 这种字段名
        titles: dict[str, str] = {}
        units: dict[str, str] = {}
        for c in catalog_by_cube.values():
            cube_title = c.get("title") or ""
            for m in (c.get("measures") or []):
                titles.setdefault(m["name"], _short_title(m.get("title"), cube_title))
                u = (m.get("meta") or {}).get("unit")
                if u:
                    units.setdefault(m["name"], str(u))
            for d in (c.get("dimensions") or []):
                titles.setdefault(d["name"], _short_title(d.get("title"), cube_title))

        return {
            "ok": True,
            "route": "cube",
            "governed": True,
            "source": "Cube（受治理口径）",
            "note": "结果来自已定义的指标口径，不同人问同一个问题会得到同一个数。",
            "decision": reason,
            "query": query,
            # 平台对模型给的查询做过的确定性修正（补时间范围、枚举值对齐/摘除）。
            # 必须回显，否则用户不知道为什么结果和原话不完全一致。
            "notes": norm_notes,
            "rowCount": len(rows),
            "data": rows,
            "answer": (
                f"⚠ {caveat_warn}\n" + _render_cube_answer(query, rows, titles, units)
                if caveat_warn else _render_cube_answer(query, rows, titles, units)
            ),
            "guardrails": guardrails,
        }

    # 4) 临时分析路径
    #    语义层已经定性"不做"的指标，**不管引擎在不在都先拒**。
    #    原来只在引擎不可用时才检查，结果在引擎可用的环境（比如 Linux 部署）里，
    #    "班组人均产能"会被送进引擎，它真去生成 SQL 并给一个数 ——
    #    而那个数没有人员数据支撑，是编的。拒答优先于"能算"。
    refusal = _refusal_for(db, question, [])
    if refusal:
        return {
            "ok": False,
            "route": "cube",
            "governed": True,
            "source": "语义层（该指标明确不支持）",
            "reason": "metric_not_supported",
            "message": refusal.get("remedy") or refusal.get("description") or refusal.get("name"),
            "guardrails": [refusal],
            "blocked": True,
            "bypassable": False,
        }
    return _answer_adhoc(db, question, reason, target_db, force)


def _guardrails(
    db: Session, question: str, targets: list[tuple[str, str]],
) -> list[dict[str, Any]]:
    """取与当前问题相关的语义约束。失败不影响回答（护栏缺失不该让问数挂掉）。"""
    try:
        from app.services.semantics_service import relevant_constraints

        return relevant_constraints(db, question, targets=targets)
    except Exception as e:  # noqa: BLE001
        logger.warning("语义约束匹配失败: %s", e)
        return []


def _check_cube_guardrails(
    db: Session, query: dict[str, Any], cube_name: str,
):
    """执行前检查 Cube 查询是否违反硬约束。检查本身出错不阻断（返回空结果）。"""
    try:
        from app.services.guardrail_engine import check_cube_query

        return check_cube_query(db, query, cube_name)
    except Exception as e:  # noqa: BLE001
        logger.warning("护栏检查失败: %s", e)

        class _Empty:
            verdicts: list = []

            @property
            def blocking(self) -> list:
                return []

        return _Empty()


def _blocked_response(
    question: str,
    route: str,
    query: dict[str, Any] | None,
    reason: str,
    verdict: Any,
) -> dict[str, Any]:
    """违反硬约束时的返回：不给错误数字，只给原因和修正方式。

    这是有意的取舍：宁可回答"这个问题我不能直接算"，
    也不返回一个看起来正常但实际膨胀了几十倍的数字。
    """
    first = verdict.blocking[0]
    return {
        "ok": False,
        "route": route,
        "governed": route == "cube",
        "source": "语义层护栏",
        "reason": "guardrail_blocked",
        "message": f"已拦截：{first.name}",
        "decision": reason,
        "query": query,
        "guardrails": [v.to_dict() for v in verdict.verdicts],
        "blocked": True,
        "bypassable": True,
        "hint": (
            "该查询违反了一条已知约束，直接执行会得到错误数字。"
            "请按提示修正口径后重问；确实要查看原始结果可加 force=true。"
        ),
    }


# ── 寒暄 / 非查询输入 ─────────────────────────────────────────
# 为什么需要这一层：prompt 里"选 cube 必须至少给一个指标"会把「你好」
# 逼成一个业务问题 —— 实测它挑了 finance_summary.total_assets，
# 回了"资产总额 = 957.39"。这比不回答更糟：用户会以为系统坏了。
# 寒暄是确定性输入，关键词判掉，不用花一次模型调用。
_CHITCHAT_EXACT = {
    "你好", "您好", "嗨", "哈喽", "hi", "hello", "hey",
    "在吗", "在么", "有人吗", "在不在",
    "谢谢", "多谢", "感谢", "thanks", "thx", "3q",
    "好的", "好", "收到", "明白", "了解", "ok", "okay", "嗯", "哦", "行",
    "你是谁", "你能做什么", "能做什么", "你会什么", "怎么用", "怎么使用",
    "如何使用", "使用说明", "帮助", "help", "测试", "test",
}
_CHITCHAT_PREFIX = ("你好", "您好", "谢谢", "在吗", "hello", "hi")

_CHAT_REPLY = (
    "你好，我是深向的智能问数。直接问指标就行，比如：\n"
    "· 今天总装车间做了多少台\n"
    "· 本月下线合格率多少\n"
    "· 工位节拍达成率多少\n"
    "· 本月设备停机多少分钟\n"
    "（查不了的数我会说清原因，不会编一个数）"
)


def _is_chitchat(question: str) -> bool:
    """判断这条输入是不是寒暄/非数据需求。

    只用关键词 + 长度，不走模型：寒暄是确定性输入，没必要花一次调用，
    也避免模型把"你好"又映射成某个指标。
    """
    import re

    q = re.sub(r"[\s，。、！？~～…\-—_*#@!?,.]+", "", (question or "").lower())
    if not q:
        return True
    if q in _CHITCHAT_EXACT:
        return True
    # "你好啊""谢谢啦"这类加语气词的，长度放一点余量但不放宽太多
    for p in _CHITCHAT_PREFIX:
        if q.startswith(p) and len(q) <= len(p) + 3:
            return True
    return False


def _refusal_for(
    db: Session, question: str, targets: list[tuple[str, str]],
) -> dict[str, Any] | None:
    """在语义层里找"明确不做"的约束（名字里带「不做：」的那一类）。

    为什么要在跑查询之前拦：
        这类指标要么没有数据源（无员工/考勤），要么口径不成立（计划只覆盖 13.5%）。
        放它去跑查询，用户只会看到底层报错——"Can't find join path"、
        "连不上 127.0.0.1:3001"，既看不懂，也不知道为什么不能问。
        语义层已经写好了原因，直接端出去比什么都强。

    为什么要传 targets：拒答是按关键词匹配的，"工位"这种词 WMS 和 MOM 都有。
        不带 cube 目标的话，问 MOM 的「工位节拍达成率」会被 WMS 的
        「不支持产线/工位维度」拦下来。带上目标，跨 cube 的拒答就被过滤掉了。

    targets 为空（路由到临时分析）时：只认**具体**的关键词（≥3 字），
        因为这时候没有域信息兜底，"工位""产线"这种两字词很容易误伤；
        而"人均产能""设备开机率"这种具体词误伤概率低。
        另外这种调用只在临时分析引擎不可用时发生 —— 反正答不了，
        给一条业务解释比甩"连不上引擎"有用。
    """
    try:
        from app.services.semantics_service import relevant_constraints

        hits = relevant_constraints(db, question, targets=targets, limit=5)
    except Exception as e:  # noqa: BLE001 - 语义层挂了不该挡住问数
        logger.warning("拒答约束匹配失败: %s", e)
        return None
    for h in hits:
        if "不做：" not in str(h.get("name") or ""):
            continue
        if h.get("matchedBy") != "keyword":
            continue
        if not targets:
            kws = [str(k) for k in (h.get("matchedKeywords") or [])]
            if not any(len(k) >= 3 for k in kws):
                continue
        return h
    return None


_RANGE_CN = {
    "today": "今天", "yesterday": "昨天", "this week": "本周", "last week": "上周",
    "this month": "本月", "last month": "上月", "this year": "今年", "last year": "去年",
    "last 7 days": "近7天", "last 30 days": "近30天", "last 3 months": "近3个月",
    "last 6 months": "近半年", "this quarter": "本季度",
}


def _human_range(value: Any) -> str:
    """把 dateRange 渲染成人话，别把 ['today'] 这种 Python repr 甩给用户。"""
    if isinstance(value, list):
        items = [str(v) for v in value]
        if len(items) == 1:
            return _RANGE_CN.get(items[0], items[0])
        if len(items) >= 2:
            if items[0] == items[1]:          # ["today","today"] 只说一次
                return _RANGE_CN.get(items[0], items[0])
            return f"{items[0]} ~ {items[1]}"
        return ""
    text = str(value)
    return _RANGE_CN.get(text, text)


def _normalize_date_range(value: Any) -> Any:
    """把模型给的 dateRange 规整成 Cube 能正确理解的形式。

    实测模型会输出两种畸形：
      · ``["today"]``        —— Cube 当 [起, 止] 区间解析，只有一个元素 → 0 行
      · ``["today","today"]`` —— 两个元素但完全相同，Cube 认为区间非法 → 0 行
    界面上分别表现为「在 ['today'] 范围内没有查到数据」和「today ~ today」。
    """
    if isinstance(value, list):
        items = [str(x).strip() for x in value if str(x).strip()]
        if not items:
            return None
        if len(items) == 1:
            return items[0]
        if items[0] == items[1]:
            return items[0]          # ["today","today"] → "today"
        return items[:2]             # 真的是区间，保留
    text = str(value).strip()
    return text or None


def _retry_without_invented_range(
    question: str, query: dict[str, Any],
    user_token: str | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    """结果为空、且问题本身没提时间时，退回"最近一天"再查一次。

    场景：用户问「公司还有多少钱」，模型自作主张加了 dateRange=today。
    资金余额是 T+1 的日快照，今天必然没数据 → 空结果。
    对这类"快照型"指标，正确的答案是"最近一天的值"，而不是"没有数据"。

    只在这种情况兜底（问题没提时间 + 有相对时间窗 + 首次为空），
    用户明确说了"今天/昨天"时不兜底 —— 那时空就是空，要如实告诉他。
    """
    if _infer_date_range(question):
        return [], None
    time_dims = query.get("timeDimensions") or []
    if not time_dims or not isinstance(time_dims[0], dict):
        return [], None
    time_member = time_dims[0].get("dimension")
    if not time_member:
        return [], None

    retry: dict[str, Any] = {k: v for k, v in query.items() if k != "timeDimensions"}
    retry["order"] = {str(time_member): "desc"}
    retry["limit"] = 1
    try:
        data = query_client(user_token).load(retry).get("data") or []
    except CubeError:
        return [], None
    if not data:
        return [], None

    # 把真正执行的查询替换成 retry 版本，前端"可审计"里看到的就是实际跑的那条
    query.clear()
    query.update(retry)
    return data, (
        "问题没有指定时间，而该指标当日没有数据（T+1 更新），"
        "已改为返回最近一天的值"
    )


_YEAR_RE = re.compile(r"(20\d{2})\s*年")


def _future_year_in(question: str) -> int | None:
    """问句里明确提到一个未来的年份时返回它。

    为什么必须拦：模型对"2027年产量"不会自己补时间窗，Cube 就把
    全量历史加总返回（实测 117,185 台），看起来像 2027 年的数。
    """
    m = _YEAR_RE.search(question or "")
    if not m:
        return None
    year = int(m.group(1))
    return year if year > datetime.date.today().year else None


def _describe_scope(query: dict[str, Any]) -> str:
    """把查询里"按什么范围查的"说成人话，用于空结果和上下文说明。"""
    bits: list[str] = []
    for f in (query.get("filters") or []):
        if not isinstance(f, dict):
            continue
        member = str(f.get("member") or "").split(".", 1)[-1]
        values = f.get("values") or []
        if member and values:
            bits.append(f"{member}={('/'.join(str(v) for v in values))}")
    for t in (query.get("timeDimensions") or []):
        if isinstance(t, dict) and t.get("dateRange"):
            bits.append(_human_range(t["dateRange"]))
    return "，".join(bits)


def _render_value(value: Any, unit: str | None = None) -> str:
    """指标值的展示形式。

    三个坑都实测踩过：
      1. Cube 的数值是**字符串**返回的（"44.87917146144994"），不是 float。
         只判断 isinstance(float) 的话，这串 15 位小数会原样端给用户。
      2. None 意味着"这个范围内一条记录都没有"，甩一个 None 出去像是系统坏了。
      3. PRD R004 的精度要求：百分比 2 位、数量（台/台次/次/分钟/件）1 位。
         测试用例也按这个判（期望"112.0 台""5.0 台次"），所以数量值不能省掉小数位。
    """
    if value is None:
        return "无数据"

    num: float | None
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip())
        except (TypeError, ValueError):
            return value
    else:
        return str(value)

    if num != num or num in (float("inf"), float("-inf")):  # NaN / inf
        return str(value)

    # R004：百分比 2 位小数；数量值 1 位小数
    if (unit or "").strip() == "%":
        two = f"{num:,.2f}"
        # 99.999% 按 2 位小数会显示成 100.00%，质量指标上这个四舍五入等于
        # 说"一件不良都没有"，属于实质性失真 —— 只在数值并非整整 100 时多留两位。
        if two.rstrip("0").rstrip(".") in ("100", "0") and abs(num) not in (100.0, 0.0):
            return f"{num:,.4f}"
        return two
    if unit:
        return f"{num:,.1f}"
    # 没有单位信息时退化：整数按整数显示，小数保留 2 位
    if abs(num - round(num)) < 1e-9:
        return f"{int(round(num)):,}"
    return f"{num:,.2f}"


# ── 问句里提到、但库里没有对应维度/指标的情况 ─────────────────
# 为什么必须有：实测「总装车间A班今日产量」返回的是全车间 69 台，
# 界面上看不出任何异常 —— 问的人以为拿到了 A 班数。**静默错误比报错危险得多。**
# 这里把"问题要的维度/指标没被兑现"显式说出来，宁可啰嗦也不能让人误读。
_DIMENSION_CAVEATS: list[tuple[str, str, str]] = [
    # (正则, 缺什么, 给用户的话)
    (r"[A-D]班|班组",
     "班组",
     "库里没有班组维度：wip_prod_order 没有班组字段，base_teams 只有 1 行（底盘1班组）。"
     "结果未按班组过滤，是车间整体数。"),
    (r"\d+号工位",
     "工位",
     "工位维度只有工位节拍（mom_takt）支持；产量类指标没有工位字段，结果未按工位过滤。"),
    (r"国内车|出口车",
     "国内/出口车型",
     "库里没有「国内车/出口车」这个分类字段（wip_prod_order 只有整车物料编码）。"
     "结果未按车型过滤，是全量数。"),
    # 工序完成数已建成指标（mom_process，按 process_name 拆分），
    # 但"内饰工序"这种说法对不到真实工序名 —— 这一层由枚举值对齐负责提示，
    # 不需要再在这里挂"指标不存在"的说明。
    # 下线检测台数/下线合格率已建成指标（mom_offline_inspection，
    # 只取 inspect_type=600040009 总结果型）。
]


def _dimension_caveats(question: str, query: dict[str, Any]) -> tuple[list[str], str | None]:
    """找出问句里要了、但这次查询没兑现的维度/指标。

    返回 (给绿色提示块的明细, 给答案行首的一句警告)。
    """
    import re

    q = question or ""
    notes: list[str] = []
    warns: list[str] = []
    dims = " ".join(str(d) for d in (query.get("dimensions") or []))
    for pattern, what, message in _DIMENSION_CAVEATS:
        if not re.search(pattern, q):
            continue
        # 查询里真的兑现了这个维度就不提示
        if what == "工位" and "workstation" in dims:
            continue
        if what in dims:
            continue
        notes.append(message)
        warns.append(f"未按「{what}」过滤")
    warn = "；".join(dict.fromkeys(warns)) + "，下面是未过滤的结果" if warns else None
    return notes, warn


def _today_suffix(query: dict[str, Any]) -> str:
    """查询范围覆盖"今天/本周/本月"时，补一句"截至几点"。

    为什么必须有：日产量这种指标在一天之内是持续变化的。
    只写"69 台"，读者会当成全天数；写上"截至 12:20"，
    才知道这是滚动值、下午还会涨。实测 12:20 是 69，昨天全天 131。
    """
    rng = ""
    for t in (query.get("timeDimensions") or []):
        if isinstance(t, dict) and t.get("dateRange"):
            rng = str(t["dateRange"])
            break
    if rng not in ("today", "this week", "this month", "this year", "this quarter"):
        return ""
    import datetime

    return f"（截至 {datetime.datetime.now():%H:%M}）"


def _render_cube_answer(
    query: dict[str, Any], rows: list[dict[str, Any]],
    titles: dict[str, str] | None = None,
    units: dict[str, str] | None = None,
) -> str:
    """把 Cube 返回的行拼成一句话。

    只讲指标值，维度（期间、省份等）作为上下文单独提一句——
    否则答案里会混进 `month = 2026-07-01T00:00:00.000` 这种噪声。

    titles: 成员全名 → 中文短名（"mom_quality.first_pass_rate" → "一次合格率（整车）"）。
        不给就退回字段名的最后一段，至少不会更难读。
    """
    titles = titles or {}
    units = units or {}
    scope = _describe_scope(query)

    def label(member: str) -> str:
        return titles.get(member) or member.split(".")[-1]

    def with_unit(member: str, text: str) -> str:
        """补单位：65.76 和 65.76% 是两件事。单位来自 YAML 的 meta.unit。"""
        u = (units.get(member) or "").strip()
        if not u or text in ("无数据",):
            return _render_value(text) if text == "无数据" else text
        # %、‰ 这类贴紧数字，其余（台/台次/次/分钟/件）留一个空格
        return f"{text}{u}" if u in ("%", "‰") else f"{text} {u}"

    measures = [m for m in (query.get("measures") or []) if isinstance(m, str)]
    dims = [d for d in (query.get("dimensions") or []) if isinstance(d, str)]

    # 空结果的三种马甲：没有行 / 一行但值是 null / 多行全 null
    empty = (not rows) or (
        len(measures) == 1 and all(r.get(measures[0]) is None for r in rows)
    )
    if empty:
        unit = ((units.get(measures[0]) if measures else "") or "").strip()
        rng = "，".join(
            _human_range(t.get("dateRange"))
            for t in (query.get("timeDimensions") or [])
            if isinstance(t, dict) and t.get("dateRange")
        )
        where = f"{rng}" if rng else ""
        # 按维度分组时，只要这些维度本身就是过滤条件（比如按车间分组但只查两个
        # 车间），空结果就等于合计为 0，不是"查不到"。
        filter_members = {
            f.get("member") for f in (query.get("filters") or []) if isinstance(f, dict)
        }
        dims_are_filtered = all(d in filter_members for d in dims)

        # 计数类（台/件/次/台次）：没有记录就是 0。验收标准 TC-006/TC-021
        # 要求"返回 0 并标注无数据"；实测周日 8 条产量用例全被答成"查不到"。
        if unit and unit not in ("%", "‰") and len(measures) == 1 and dims_are_filtered:
            return f"{where}没有记录，{label(measures[0])} = 0.0 {unit}。"
        # 比率类（%）：分母为 0 算不出来 —— 报 0 是假数，也不能只说"没查到"
        if unit in ("%", "‰") and len(measures) == 1:
            return f"{where}没有数据，{label(measures[0])}无法计算（分母为 0）。"
        if scope:
            return f"在「{scope}」范围内没有查到数据。"
        return "没有查到数据。"

    if len(rows) == 1:
        row = rows[0]
        parts = [
            f"{label(m)} = {with_unit(m, _render_value(row.get(m), units.get(m)))}"
            for m in measures if m in row
        ]
        text = "；".join(parts) if parts else "（没有指标值）"
        if dims:
            ctx = "，".join(f"{label(d)}={row.get(d)}" for d in dims if d in row)
            if ctx:
                text += f"（{ctx}）"
        return text + _today_suffix(query)

    shown = "、".join(label(m) for m in measures) or "指标"
    tail = f"，范围：{scope}" if scope else ""
    return f"共 {len(rows)} 行，包含 {shown}（明细见下方表格{tail}）。"


def _answer_adhoc(
    db: Session, question: str, reason: str, target_db: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """走临时分析引擎。不可用时如实报告，不伪造答案。"""
    health = adhoc_client.health()
    if not health.get("ok"):
        return {
            "ok": False,
            "route": "ad_hoc",
            "governed": False,
            "source": "Auto-Ontology（临时分析）",
            "reason": "engine_unavailable",
            # 给业务看的话：不能把 http://auto-ontology:3001 这种内网地址甩给用户
            "message": (
                "这个问题不在已定义的指标口径范围内，需要「临时分析」能力"
                "（现场生成 SQL）才能回答，该能力当前未启用。"
                "可以换成已支持的指标问法，例如「总装车间本月产量」「本月下线合格率」。"
            ),
            "detail": health.get("message") or "",
            "decision": reason,
            "hint": (
                "临时分析引擎需要：① Auto-Ontology 服务在运行；"
                "② 配置 chat 模型与**embedding 模型**（DeepSeek 不提供 embeddings 接口）。"
                "受治理的问题可以走指标层。"
            ),
        }

    try:
        result = adhoc_client.ask(question, target_db=target_db)
    except AdHocUnavailable as e:
        return {
            "ok": False,
            "route": "ad_hoc",
            "governed": False,
            "source": "Auto-Ontology（临时分析）",
            "reason": e.reason,
            "message": e.message,
            "decision": reason,
            # 具体到"该怎么办"：补丁没打 / 容器没起 / target_db 没注册，
            # 三种失败的处置完全不同，只说"失败"没法排查。
            "hint": e.hint or (
                "临时分析引擎需要：① Auto-Ontology 服务在运行；"
                "② 配置 chat 模型与 embedding 模型；③ 指定已注册的 target_db。"
            ),
        }

    # 临时分析没有受治理口径，护栏更重要——它算的是裸 SQL。
    # 注意：SQL 是引擎生成的，只能在生成后复核；拦不住"生成"这一步，
    # 但可以拦住"把错误数字当成答案交出去"。
    sql = result.get("sql") or ""
    verdicts = _check_sql_guardrails(db, sql) if sql else None
    if verdicts is not None and verdicts.blocking and not force:
        blocked = _blocked_response(question, "ad_hoc", None, reason, verdicts)
        blocked["sql"] = sql
        blocked["note"] = (
            "临时分析引擎生成了这条 SQL，但它违反已知约束，"
            "结果会算错，因此不展示数字。"
        )
        return blocked

    guardrails = _guardrails(db, question, [])

    return {
        "ok": True,
        "route": "ad_hoc",
        "governed": False,
        "source": "Auto-Ontology（临时分析）",
        "note": "⚠️ 此结果由临时分析引擎生成，不属于任何已治理口径，仅供参考。",
        "decision": reason,
        "sql": sql,
        "answer": result.get("answer") or "（引擎未返回文字结论）",
        "rows": result.get("rows"),
        "stepCount": len(result.get("steps") or []),
        "guardrails": guardrails,
        "guardrailVerdicts": (
            [v.to_dict() for v in verdicts.verdicts] if verdicts is not None else []
        ),
    }


def _check_sql_guardrails(db: Session, sql: str):
    """检查临时分析生成的 SQL。检查本身出错不阻断。"""
    try:
        from app.services.guardrail_engine import check_sql

        return check_sql(db, sql)
    except Exception as e:  # noqa: BLE001
        logger.warning("SQL 护栏检查失败: %s", e)
        return None
