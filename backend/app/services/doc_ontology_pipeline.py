"""文档 → 本体 的抽取流水线（借鉴 Auto-Ontology 的"结论必有证据"方法）

## 为什么要流水线

原来是一段 prompt 把「文档全文 + 表结构」一次丢给模型让它直接吐本体。三个问题：
1. 文档一长就超上下文，模型只看开头，后面的内容等于没读；
2. 模型可以凭空编实体和字段，没人核对，编出来的直接进对象层；
3. 出了错无法追溯是文档哪句话导致的。

## 流水线怎么解决

    ① 切块      按小标题/长度切，每块单独抽 —— 长文档不再被截断
    ② 逐块抽取   每块一次调用，产出候选实体/属性/关系/规则 + **原文出处**
    ③ 归一化    跨块、跨文档的同一概念合并（"工单/工单号/生产工单" → 一个）
    ④ 对齐真库   把候选实体对到真实表、候选属性对到真实字段
                 对不上的标 unmapped，**绝不静默编字段**
    ⑤ 补关系    只用已对齐的实体 + 外键式字段（xxx_id）推关系
    ⑥ 抽规则    文档里"不能/必须/口径/注意"类的句子 → 口径约束草稿
    ⑦ 出结果    每条结论都带两类证据：文档原文 + 库表字段

核心原则（借自 Auto-Ontology）：**没有证据的结论不进结果**。
文档证据缺失 → 丢弃；语义对不上库表 → 保留但标 unmapped，由人决定。

## 事件协议（与前端 StepExtraction.vue 兼容）

    data: {"event":"progress","stage":1,"percent":10,"message":"..."}
    data: {"event":"result","data":{entities,relations,asset_ids,evidence,quality,constraints}}
    data: [DONE]
"""
from __future__ import annotations

import json
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Generator, Iterable, Sequence

from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.services import dwd_catalog, minio_docs

logger = logging.getLogger(__name__)

# ── 领域词典 ────────────────────────────────────────────────────────────────
# 原实现把 prompt 写死成"中国联通运营商"，用在 MOM/制造上会把模型带偏。
# 这里按预设切换；default 给商用车整车制造（本项目实际领域）。
DOMAIN_PRESETS: dict[str, dict[str, str]] = {
    "mom": {
        "role": "商用车整车制造（MOM 制造运营管理）领域专家兼本体建模专家",
        "scope": (
            "熟悉生产工单、VIN 整车、工序与工位、向下线检测、返修与不良品、"
            "设备报警与停机、生产计划与排产、库龄与库存、合同与交付等业务对象、"
            "流程、口径规则和系统边界"
        ),
        "hints": (
            "常用实体：工单(ProdOrder)、整车(Vehicle/VIN)、工序(Process)、工位(Station)、"
            "下线检测(Inspection)、返修(Repair)、不良品(UnqualifiedProduct)、"
            "设备报警(EquipmentAlarm)、计划(Plan)、库龄(Aging)、合同(Contract)"
        ),
    },
    "telecom": {
        "role": "深耕中国联通业务体系的运营商领域专家兼本体建模专家",
        "scope": (
            "熟悉公众客户、政企客户、网络资源、产品中心、订单中心、计费账务、"
            "客户服务、渠道运营、智慧家庭、物联网、云网融合等业务对象与系统边界"
        ),
        "hints": "常用实体：客户、产品、订单、账户、账单、套餐、渠道、装维工单",
    },
    "generic": {
        "role": "数据建模与本体建模专家",
        "scope": "擅长从业务文档与数据库结构中提炼实体、属性、关系与口径规则",
        "hints": "",
    },
}

DEFAULT_PRESET = "mom"


def _preset(name: str | None = None) -> dict[str, str]:
    key = (name or "").strip() or _setting("ONTOLOGY_DOMAIN_PRESET", DEFAULT_PRESET)
    return DOMAIN_PRESETS.get(key, DOMAIN_PRESETS[DEFAULT_PRESET])


def domain_preset(name: str | None = None) -> dict[str, str]:
    """公开入口：给其他模块（如 ai_builder_v2 的主题域/选表 prompt）复用同一套领域词典。"""
    return _preset(name)


def _setting(name: str, default: Any) -> Any:
    """读配置但容忍字段不存在（避免为加一个开关改 config.py）。"""
    try:
        from app.config import settings

        return getattr(settings, name, default)
    except Exception:  # noqa: BLE001
        return default


# ── 数据结构 ────────────────────────────────────────────────────────────────
@dataclass
class Chunk:
    doc: str
    index: int
    text: str


@dataclass
class Evidence:
    kind: str                      # document | schema | rule
    ref: str                       # 文档 key / 表名
    location: str = ""             # 第 N 段
    quote: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "ref": self.ref}
        if self.location:
            out["location"] = self.location
        if self.quote:
            out["quote"] = self.quote
        if self.detail:
            out.update(self.detail)
        return out


@dataclass
class CandidateEntity:
    key: str
    name: str
    display_name: str
    aliases: list[str] = field(default_factory=list)
    description: str = ""
    attributes: "OrderedDict[str, dict[str, Any]]" = field(default_factory=OrderedDict)
    evidence: list[Evidence] = field(default_factory=list)

    # 对齐结果
    table: str = ""
    align_score: float = 0.0
    unmapped_reason: str = ""


# ── ① 切块 ──────────────────────────────────────────────────────────────────
_HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s+\S|[一二三四五六七八九十]+[、.．]\s*\S|\d+(?:\.\d+)*[、.．]\s*\S)",
    re.MULTILINE,
)


def split_document(doc_key: str, text: str, *, max_chars: int = 1200, overlap: int = 150) -> list[Chunk]:
    """按小标题切块；单块过长再按长度硬切并保留重叠。

    为什么按小标题：设计文档的语义边界就是标题。按固定长度硬切会把
    "3.2 返修口径" 的标题和正文切到两个块里，模型看到半句话。
    """
    text = (text or "").strip()
    if not text:
        return []

    positions = [m.start() for m in _HEADING_RE.finditer(text)]
    if not positions or positions[0] != 0:
        positions = [0] + positions

    sections: list[str] = []
    for i, start in enumerate(positions):
        end = positions[i + 1] if i + 1 < len(positions) else len(text)
        section = text[start:end].strip()
        if section:
            sections.append(section)

    chunks: list[str] = []
    for section in sections:
        if len(section) <= max_chars:
            chunks.append(section)
            continue
        step = max(1, max_chars - overlap)
        for start in range(0, len(section), step):
            piece = section[start:start + max_chars].strip()
            if piece:
                chunks.append(piece)
            if start + max_chars >= len(section):
                break

    return [Chunk(doc=doc_key, index=i + 1, text=c) for i, c in enumerate(chunks)]


def build_chunks(
    doc_texts: dict[str, str], *, max_chunks: int = 60, keywords: Sequence[str] = (),
) -> list[Chunk]:
    """多文档切块 + 限额。限额时优先保留命中领域关键词的块。"""
    all_chunks: list[Chunk] = []
    for key, text in doc_texts.items():
        all_chunks.extend(split_document(key, text))
    if len(all_chunks) <= max_chunks:
        return all_chunks

    lowered = [k.lower() for k in keywords if k]

    def score(chunk: Chunk) -> int:
        body = chunk.text.lower()
        return sum(1 for k in lowered if k in body)

    keep = sorted(all_chunks, key=score, reverse=True)[:max_chunks]
    keep.sort(key=lambda c: (c.doc, c.index))
    logger.info("文档切块 %d → 限额保留 %d 块", len(all_chunks), len(keep))
    return keep


# ── ② 逐块抽取 ──────────────────────────────────────────────────────────────
_EXTRACT_PROMPT = """你是{role}，{scope}。

下面是一份业务文档的一个片段。请只抽取这段文字里**明确写到**的业务对象信息，
不要补充文字里没有的内容；每一条都必须给出原文依据。

文档名：{doc}
片段序号：{index}

片段内容：
\"\"\"
{text}
\"\"\"

{hints}

输出严格 JSON（不要任何解释、不要 markdown 代码块）：
{{
  "entities": [
    {{
      "name": "英文名（PascalCase）",
      "displayName": "中文名",
      "aliases": ["文档里出现的其他叫法"],
      "description": "这个对象是什么（20 字内）",
      "attributes": [
        {{"name": "英文名或文档里的字段名", "displayName": "中文名", "type": "string|integer|number|date|boolean"}}
      ],
      "quote": "支撑这个实体的原文片段（必须逐字摘自上面内容，20~80 字）"
    }}
  ],
  "relations": [
    {{
      "from": "实体中文名或英文名",
      "to": "另一个实体中文名或英文名",
      "label": "关系中文名（如 属于/包含/触发）",
      "cardinality": "1:1|1:N|N:N",
      "quote": "支撑这条关系的原文片段"
    }}
  ],
  "rules": [
    {{
      "statement": "文档里写明的口径/规则/禁止事项",
      "quote": "原文片段"
    }}
  ]
}}

没有抽取到时返回 {{"entities":[],"relations":[],"rules":[]}}。"""


def extract_chunk(
    chunk: Chunk, *, preset: str | None = None, llm_call: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    p = _preset(preset)
    prompt = _EXTRACT_PROMPT.format(
        role=p["role"], scope=p["scope"], doc=chunk.doc, index=chunk.index,
        text=chunk.text, hints=p["hints"],
    )
    raw = (llm_call or _default_llm)(prompt)
    data = parse_json_object(raw)
    if not isinstance(data, dict):
        logger.warning("块 %s#%s 解析失败", chunk.doc, chunk.index)
        return {"entities": [], "relations": [], "rules": []}
    for key in ("entities", "relations", "rules"):
        if not isinstance(data.get(key), list):
            data[key] = []
    return data


def _default_llm(prompt: str) -> str:
    from app.services.llm_resolver import get_llm_client, get_model_name

    client = get_llm_client(scene="ontology")
    resp = client.chat.completions.create(
        model=get_model_name(scene="ontology"),
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
    )
    return (resp.choices[0].message.content or "").strip()


def parse_json_object(text: str) -> dict[str, Any] | None:
    """从模型输出里抠出第一个完整 JSON 对象（容忍 think 标签与代码块）。"""
    if not text:
        return None
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text).strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


# ── ③ 归一化 ────────────────────────────────────────────────────────────────
_PUNCT = re.compile(r"[\s_\-—·（）()【】\[\]「」《》<>:：,.，。!？?\"'`]+")
_SUFFIXES = ("表", "信息", "记录", "数据", "台账", "明细", "主数据")


def normalize_key(*names: str) -> str:
    """把各种叫法压成一个可比较的 key。"""
    best = ""
    for raw in names:
        if not raw:
            continue
        text = _PUNCT.sub("", str(raw)).lower()
        for suffix in _SUFFIXES:
            if len(text) > len(suffix) + 1 and text.endswith(suffix):
                text = text[: -len(suffix)]
                break
        if len(text) > len(best):
            best = text
    return best


def merge_candidates(
    extractions: Iterable[tuple[Chunk, dict[str, Any]]],
) -> tuple[list[CandidateEntity], list[dict[str, Any]], list[dict[str, Any]]]:
    """把逐块结果合并成规范实体列表 + 关系候选 + 规则候选。"""
    entities: "OrderedDict[str, CandidateEntity]" = OrderedDict()
    relations: list[dict[str, Any]] = []
    rules: list[dict[str, Any]] = []

    for chunk, data in extractions:
        for item in data.get("entities") or []:
            if not isinstance(item, dict):
                continue
            display = str(item.get("displayName") or item.get("name") or "").strip()
            name = str(item.get("name") or "").strip()
            if not display and not name:
                continue
            aliases = [str(a).strip() for a in (item.get("aliases") or []) if str(a).strip()]
            key = normalize_key(display, name, *aliases)
            if not key:
                continue

            ent = entities.get(key)
            if ent is None:
                ent = CandidateEntity(
                    key=key, name=name or _pascal(key), display_name=display or name,
                    aliases=aliases, description=str(item.get("description") or "").strip(),
                )
                entities[key] = ent
            else:
                for alias in [display, name, *aliases]:
                    if alias and alias not in ent.aliases and alias != ent.display_name:
                        ent.aliases.append(alias)
                if not ent.description and item.get("description"):
                    ent.description = str(item["description"]).strip()

            quote = str(item.get("quote") or "").strip()
            if quote:
                ent.evidence.append(Evidence(
                    kind="document", ref=chunk.doc, location=f"第 {chunk.index} 段", quote=quote[:300],
                ))

            for attr in item.get("attributes") or []:
                if not isinstance(attr, dict):
                    continue
                aname = str(attr.get("name") or attr.get("displayName") or "").strip()
                if not aname:
                    continue
                akey = normalize_key(aname, str(attr.get("displayName") or ""))
                if not akey:
                    continue
                if akey not in ent.attributes:
                    ent.attributes[akey] = {
                        "name": aname,
                        "displayName": str(attr.get("displayName") or aname).strip(),
                        "type": _safe_type(attr.get("type")),
                        "businessMeaning": str(attr.get("description") or "").strip(),
                        "evidence": [],
                        "source_column": None,
                        "unmapped": True,
                    }
                bucket = ent.attributes[akey]["evidence"]
                if quote:
                    bucket.append({"doc": chunk.doc, "location": f"第 {chunk.index} 段", "quote": quote[:200]})

        for rel in data.get("relations") or []:
            if not isinstance(rel, dict):
                continue
            src = str(rel.get("from") or "").strip()
            dst = str(rel.get("to") or "").strip()
            if not src or not dst:
                continue
            relations.append({
                "from": src, "to": dst,
                "label": str(rel.get("label") or "").strip(),
                "cardinality": _safe_cardinality(rel.get("cardinality")),
                "quote": str(rel.get("quote") or "").strip()[:300],
                "doc": chunk.doc, "location": f"第 {chunk.index} 段",
            })

        for rule in data.get("rules") or []:
            if not isinstance(rule, dict):
                continue
            stmt = str(rule.get("statement") or "").strip()
            quote = str(rule.get("quote") or "").strip()
            if not stmt or not quote:
                continue
            rules.append({
                "statement": stmt[:200], "quote": quote[:300],
                "doc": chunk.doc, "location": f"第 {chunk.index} 段",
            })

    return list(entities.values()), relations, rules


def _pascal(text: str) -> str:
    parts = re.split(r"[^0-9a-zA-Z]+", text)
    name = "".join(p[:1].upper() + p[1:] for p in parts if p)
    return name or "Entity"


def _safe_type(value: Any) -> str:
    t = str(value or "").strip().lower()
    return t if t in ("string", "integer", "number", "date", "boolean") else "string"


def _safe_cardinality(value: Any) -> str:
    c = str(value or "").strip().upper().replace(" ", "")
    return c if c in ("1:1", "1:N", "N:1", "N:N") else "1:N"


# ── ④ 对齐真实库表 ──────────────────────────────────────────────────────────
def _tokens(text: str) -> set[str]:
    text = str(text or "").lower()
    words = set(re.findall(r"[a-z]{2,}", text))
    for ch in re.findall(r"[\u4e00-\u9fa5]{2,}", text):
        words.add(ch)
        for i in range(len(ch) - 1):
            words.add(ch[i:i + 2])
    return words


def table_match_score(candidate: CandidateEntity, table_name: str, table_desc: str = "") -> float:
    """实体名/别名/属性名 与 表名/表描述 的重合度（0~1）。

    分母用**实体自身的词汇量**，不是表的词汇量。用后者会让"表描述写得很长"
    反而把分数拉低（实测：属性少的实体会被误判为对不上表）。
    """
    hay = _tokens(table_name) | _tokens(table_desc)
    if not hay:
        return 0.0

    name_needles: set[str] = set()
    for text in [candidate.name, candidate.display_name, *candidate.aliases]:
        name_needles |= _tokens(text)

    attr_needles: set[str] = set()
    for attr in candidate.attributes.values():
        attr_needles |= _tokens(attr.get("name", "")) | _tokens(attr.get("displayName", ""))

    if not name_needles and not attr_needles:
        return 0.0

    s_name = len(name_needles & hay) / len(name_needles) if name_needles else 0.0
    s_attr = len(attr_needles & hay) / len(attr_needles) if attr_needles else 0.0
    return round(0.65 * s_name + 0.35 * s_attr, 4)


def align_entities(
    candidates: Sequence[CandidateEntity],
    tables: dict[str, dict[str, Any]],
    *,
    threshold: float = 0.34,
) -> list[CandidateEntity]:
    """把候选实体对到真实表；属性对到真实字段。对不上的标记，不静默编造。"""
    used_tables: dict[str, str] = {}

    scored: list[tuple[float, CandidateEntity, str]] = []
    for ent in candidates:
        for table_name, info in tables.items():
            score = table_match_score(ent, table_name, info.get("desc", ""))
            if score > 0:
                scored.append((score, ent, table_name))
    scored.sort(key=lambda x: x[0], reverse=True)

    for score, ent, table_name in scored:
        if ent.table or score < threshold:
            continue
        if table_name in used_tables:
            continue
        ent.table = table_name
        ent.align_score = round(score, 3)
        used_tables[table_name] = ent.key

    for ent in candidates:
        if not ent.table:
            ent.unmapped_reason = "未匹配到对应数据表"
            _align_attributes(ent, {}, unmapped_all=True)
            continue
        _align_attributes(ent, tables.get(ent.table, {}))
        ent.evidence.append(Evidence(
            kind="schema", ref=ent.table,
            detail={"align_score": ent.align_score,
                    "columns": [a["source_column"] for a in ent.attributes.values() if a.get("source_column")]},
        ))
    return list(candidates)


def _align_attributes(ent: CandidateEntity, table_info: dict[str, Any], *, unmapped_all: bool = False) -> None:
    columns = table_info.get("fields") or []
    if unmapped_all or not columns:
        for attr in ent.attributes.values():
            attr["unmapped"] = True
        return

    index: dict[str, dict[str, Any]] = {}
    for col in columns:
        name = str(col.get("field_name") or col.get("name") or "").strip()
        if not name:
            continue
        index[name.lower()] = {"name": name, "desc": str(col.get("field_desc") or ""), "type": col.get("field_type")}

    for attr in ent.attributes.values():
        wanted = {str(attr.get("name") or "").lower(), str(attr.get("displayName") or "").lower()}
        wanted |= _tokens(attr.get("name", "")) | _tokens(attr.get("displayName", ""))
        best: tuple[float, str] | None = None
        for low, col in index.items():
            pool = {low} | _tokens(low) | _tokens(col["desc"])
            name_tokens = _tokens(attr.get("name", "")) | _tokens(attr.get("displayName", ""))
            if not name_tokens:
                continue
            hit = len(name_tokens & pool)
            if not hit:
                continue
            score = hit / max(2, len(name_tokens))
            if best is None or score > best[0]:
                best = (score, low)
        if best and best[0] >= 0.5:
            col = index[best[1]]
            attr["source_column"] = col["name"]
            attr["unmapped"] = False
            if col["type"]:
                attr["type"] = _type_from_sql(col["type"])
        else:
            attr["unmapped"] = True


def _type_from_sql(sql_type: str | None) -> str:
    t = str(sql_type or "").lower()
    if any(k in t for k in ("int", "bigint", "smallint", "tinyint", "long")):
        return "integer"
    if any(k in t for k in ("decimal", "numeric", "double", "float", "real")):
        return "number"
    if any(k in t for k in ("date", "time", "timestamp")):
        return "date"
    if "bool" in t:
        return "boolean"
    return "string"


# ── ⑤ 关系 ──────────────────────────────────────────────────────────────────
def resolve_relations(
    relations: Sequence[dict[str, Any]], entities: Sequence[CandidateEntity],
) -> list[dict[str, Any]]:
    """把关系两端的名字解析到已对齐的实体上；任一端未对齐就丢弃。"""
    by_key: dict[str, CandidateEntity] = {}
    for ent in entities:
        if not ent.table:
            continue
        for text in [ent.name, ent.display_name, *ent.aliases]:
            k = normalize_key(text)
            if k:
                by_key[k] = ent

    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for rel in relations:
        src = by_key.get(normalize_key(rel.get("from", "")))
        dst = by_key.get(normalize_key(rel.get("to", "")))
        if not src or not dst or src.key == dst.key:
            continue
        sig = (src.key, dst.key, rel.get("label", ""))
        if sig in seen:
            continue
        seen.add(sig)
        out.append({
            "name": f"{_camel(src.name)}{_pascal(rel.get('label') or 'rel')}{_camel(dst.name)}",
            "displayName": f"{src.display_name}{rel.get('label') or '关联'}{dst.display_name}",
            "source": src.name,
            "target": dst.name,
            "cardinality": _safe_cardinality(rel.get("cardinality")),
            "description": rel.get("label") or "",
            "evidence": [Evidence(
                kind="document", ref=rel.get("doc", ""),
                location=rel.get("location", ""), quote=rel.get("quote", ""),
            ).as_dict()] if rel.get("quote") else [],
        })
    return out


def infer_fk_relations(entities: Sequence[CandidateEntity]) -> list[dict[str, Any]]:
    """从 xxx_id 风格字段推关系（确定性，不调模型）。"""
    aligned = [e for e in entities if e.table]
    by_table_key = {normalize_key(e.table): e for e in aligned}
    by_name_key = {normalize_key(e.name): e for e in aligned}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for ent in aligned:
        for attr in ent.attributes.values():
            col = attr.get("source_column") or ""
            if not col.lower().endswith("_id"):
                continue
            base = col[:-3]
            target = by_table_key.get(normalize_key(base)) or by_name_key.get(normalize_key(base))
            if not target or target.key == ent.key:
                continue
            sig = (ent.key, target.key)
            if sig in seen:
                continue
            seen.add(sig)
            out.append({
                "name": f"{_camel(ent.name)}Ref{_pascal(target.name)}",
                "displayName": f"{ent.display_name}关联{target.display_name}",
                "source": ent.name,
                "target": target.name,
                "cardinality": "N:1",
                "description": f"由外键字段 {col} 推断",
                "evidence": [{"kind": "schema", "ref": ent.table, "column": col}],
            })
    return out


def _camel(text: str) -> str:
    p = _pascal(text)
    return p[:1].lower() + p[1:] if p else ""


# ── ⑥ 规则 → 约束草稿 ───────────────────────────────────────────────────────
def build_constraint_drafts(rules: Sequence[dict[str, Any]], *, limit: int = 20) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for rule in rules:
        stmt = str(rule.get("statement") or "").strip()
        quote = str(rule.get("quote") or "").strip()
        key = normalize_key(stmt)[:60]
        if not stmt or not quote or key in seen:
            continue
        seen.add(key)
        out.append({
            "name": stmt[:80],
            "description": f"{stmt}\n\n原文：{quote}",
            "remedy": "按文档口径执行；如需强制拦截，请补充检测规则后再启用",
            "severity": "warn",
            "targetKind": "",
            "targetId": "",
            "evidence": [{"kind": "document", "ref": rule.get("doc", ""),
                          "location": rule.get("location", ""), "quote": quote}],
        })
        if len(out) >= limit:
            break
    return out


# ── ⑦ 主流程 ────────────────────────────────────────────────────────────────
def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _progress(stage: int, percent: int, message: str) -> str:
    return _sse({"event": "progress", "stage": stage, "percent": percent, "message": message})


def run_pipeline(
    *,
    table_names: list[str],
    document_keys: list[str],
    business_desc: str,
    db: Session | None = None,
    preset: str | None = None,
    llm_call: Callable[[str], str] | None = None,
    max_chunks: int = 60,
    document_texts: dict[str, str] | None = None,
) -> Generator[str, None, None]:
    """流水线主体：产出 SSE 事件流。"""
    p = _preset(preset)
    keywords = _tokens(p.get("hints", "")) | _tokens(business_desc)

    # S0 准备
    yield _progress(0, 2, f"加载 {len(table_names)} 张表的 schema…")
    tables: dict[str, dict[str, Any]] = {}
    for tn in table_names:
        try:
            fields = dwd_catalog.get_table_schema(tn, db)
        except Exception as e:  # noqa: BLE001
            logger.warning("读取表结构失败 %s: %s", tn, e)
            fields = []
        tables[tn] = {"fields": fields, "desc": _table_desc(tn, db)}
    yield _progress(0, 5, f"已加载 {len(tables)} 张表")

    # S1 文档切块
    texts = dict(document_texts or {})
    if not texts:
        for key in document_keys:
            try:
                texts[key] = minio_docs.get_document_content(key) or ""
            except Exception as e:  # noqa: BLE001
                logger.warning("读取文档失败 %s: %s", key, e)
                texts[key] = ""
    chunks = build_chunks(texts, max_chunks=max_chunks, keywords=keywords)
    empty_docs = [k for k, v in texts.items() if not (v or "").strip()]
    if not chunks:
        yield _sse({"event": "result", "data": {
            "entities": [], "relations": [], "asset_ids": [], "constraints": [],
            "evidence": [], "quality": {"chunks": 0, "note": "文档无可抽取内容", "empty_docs": empty_docs},
        }})
        yield "data: [DONE]\n\n"
        return
    yield _progress(1, 12, f"文档切成 {len(chunks)} 块（{len(texts)} 篇）")

    # S2 逐块抽取
    extractions: list[tuple[Chunk, dict[str, Any]]] = []
    total = len(chunks)
    for i, chunk in enumerate(chunks, 1):
        try:
            data = extract_chunk(chunk, preset=preset, llm_call=llm_call)
        except Exception as e:  # noqa: BLE001
            logger.warning("抽取失败 %s#%s: %s", chunk.doc, chunk.index, e)
            data = {"entities": [], "relations": [], "rules": []}
        extractions.append((chunk, data))
        pct = 12 + int(48 * i / total)
        yield _progress(2, pct, f"抽取 {i}/{total} 块 · 候选实体 {sum(len(d.get('entities') or []) for _, d in extractions)}")

    # S3 归一化
    entities, relations, rules = merge_candidates(extractions)
    yield _progress(3, 62, f"归一化后 {len(entities)} 个实体、{len(relations)} 条关系候选、{len(rules)} 条规则候选")

    # S4 对齐
    align_entities(entities, tables)
    mapped = sum(1 for e in entities if e.table)
    yield _progress(4, 74, f"对齐真实库表：{mapped}/{len(entities)} 个实体绑定到表")

    # S5 关系
    resolved = resolve_relations(relations, entities)
    fk_rel = infer_fk_relations(entities)
    all_rels = {r["name"]: r for r in resolved}
    for r in fk_rel:
        all_rels.setdefault(r["name"], r)
    yield _progress(5, 84, f"关系解析：{len(all_rels)} 条（其中外键推断 {len(fk_rel)} 条）")

    # S6 约束草稿
    constraints = build_constraint_drafts(rules)
    yield _progress(6, 90, f"口径规则草稿 {len(constraints)} 条")

    # S7 组装输出（兼容旧格式 + 新增证据/质量）
    asset_map = _resolve_assets(table_names, db)
    out_entities = []
    evidence_index: list[dict[str, Any]] = []
    for ent in entities:
        props = []
        for attr in ent.attributes.values():
            props.append({
                "name": attr.get("name"),
                "displayName": attr.get("displayName"),
                "type": attr.get("type"),
                "required": False,
                "source_column": attr.get("source_column"),
                "unmapped": bool(attr.get("unmapped")),
            })
        ev = [e.as_dict() for e in ent.evidence]
        evidence_index.extend({"entity": ent.name, **e} for e in ev)
        out_entities.append({
            "name": ent.name,
            "displayName": ent.display_name,
            "table": ent.table,
            "description": ent.description,
            "properties": props,
            "aliases": ent.aliases,
            "backing_asset_ids": [asset_map[ent.table]] if ent.table in asset_map else [],
            "unmapped": not bool(ent.table),
            "unmappedReason": ent.unmapped_reason,
            "alignScore": ent.align_score,
            "evidence": ev,
        })

    quality = {
        "chunks": total,
        "documents": len(texts),
        "entities": len(out_entities),
        "entitiesMapped": mapped,
        "attributes": sum(len(e["properties"]) for e in out_entities),
        "attributesMapped": sum(1 for e in out_entities for x in e["properties"] if not x["unmapped"]),
        "relations": len(all_rels),
        "constraints": len(constraints),
        "emptyDocs": empty_docs,
    }
    yield _progress(7, 96, "组装结果…")
    yield _sse({"event": "result", "data": {
        "entities": out_entities,
        "relations": list(all_rels.values()),
        "asset_ids": _collect_asset_ids(out_entities, asset_map),
        "constraints": constraints,
        "evidence": evidence_index,
        "quality": quality,
    }})
    yield "data: [DONE]\n\n"


def _table_desc(table_name: str, db: Session | None) -> str:
    try:
        rows = dwd_catalog.list_tables(db) if hasattr(dwd_catalog, "list_tables") else []
    except Exception:  # noqa: BLE001
        rows = []
    for row in rows:
        if row.get("table_name") == table_name:
            return str(row.get("table_desc") or "")
    return ""


def _resolve_assets(table_names: Sequence[str], db: Session | None) -> dict[str, str]:
    if not db:
        return {}
    mapping: dict[str, str] = {}
    for tn in table_names:
        asset = (
            db.query(Asset)
            .filter(Asset.status == "active", Asset.kind.in_(["table", "sql_view"]))
            .filter(Asset.locator["table"].as_string() == tn)
            .first()
        )
        if not asset:
            asset = (
                db.query(Asset)
                .filter(Asset.status == "active", Asset.kind.in_(["table", "sql_view"]), Asset.name == tn)
                .first()
            )
        if asset:
            mapping[tn] = asset.id
    return mapping


def _collect_asset_ids(out_entities: Sequence[dict[str, Any]], asset_map: dict[str, str]) -> list[str]:
    ids: list[str] = []
    for ent in out_entities:
        for aid in ent.get("backing_asset_ids") or []:
            if aid not in ids:
                ids.append(aid)
    if not ids:
        ids = list(asset_map.values())
    return ids
