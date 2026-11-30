"""文档 → 本体 流水线的确定性部分测试。

只测不依赖 LLM 和行为可判定的阶段；LLM 调用用 stub 注入。
"""
from __future__ import annotations

import copy
import json

import pytest

from app.services import doc_ontology_pipeline as pipe
from app.services.doc_ontology_pipeline import (
    CandidateEntity,
    Chunk,
    align_entities,
    build_chunks,
    build_constraint_drafts,
    infer_fk_relations,
    merge_candidates,
    normalize_key,
    parse_json_object,
    resolve_relations,
    run_pipeline,
    split_document,
)


# ── ① 切块 ──────────────────────────────────────────────────────────────────
def test_split_document_by_headings():
    text = "# 一、总则\n这是总则内容。\n## 1.1 产量\n产量定义。\n## 1.2 质量\n质量定义。"
    chunks = split_document("doc.md", text)
    assert len(chunks) >= 3
    assert all(isinstance(c, Chunk) for c in chunks)
    assert chunks[0].doc == "doc.md"
    assert chunks[0].index == 1
    joined = "".join(c.text for c in chunks)
    assert "产量定义" in joined and "质量定义" in joined


def test_split_document_hard_splits_long_section_with_overlap():
    body = "甲" * 3000
    chunks = split_document("big.md", body, max_chars=1000, overlap=100)
    assert len(chunks) >= 3
    assert all(len(c.text) <= 1000 for c in chunks)
    # 相邻块应有重叠（后一块开头出现在前一块结尾里）
    assert chunks[0].text[-100:] in chunks[1].text or chunks[1].text[:100] in chunks[0].text


def test_split_document_empty():
    assert split_document("empty.md", "   \n ") == []


def test_build_chunks_respects_limit_and_prefers_keywords():
    docs = {f"d{i}.md": f"# 标题{i}\n" + ("无关内容" * 300) for i in range(10)}
    docs["d3.md"] += "\n# 重要\n工序完成数 与 返修台次 口径" * 40
    chunks = build_chunks(docs, max_chunks=5, keywords=["工序", "返修"])
    assert len(chunks) == 5
    assert any("工序完成数" in c.text for c in chunks)


# ── ② JSON 解析 ─────────────────────────────────────────────────────────────
def test_parse_json_object_handles_think_and_fences():
    raw = '<think>内部推理{不算}</think>\n```json\n{"a": {"b": 1}, "c": "含}字符"}\n```'
    got = parse_json_object(raw)
    assert got == {"a": {"b": 1}, "c": "含}字符"}


def test_parse_json_object_returns_none_for_garbage():
    assert parse_json_object("完全没有 JSON") is None
    assert parse_json_object("") is None


# ── ③ 归一化 ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "names,expected",
    [
        (("生产工单", "生产工单表"), "生产工单"),
        (("Prod_Order", "prod order"), "prodorder"),
        (("工单记录",), "工单"),
    ],
)
def test_normalize_key(names, expected):
    assert normalize_key(*names) == expected


def test_merge_candidates_merges_same_entity_across_chunks():
    c1 = Chunk(doc="a.md", index=1, text="…")
    c2 = Chunk(doc="b.md", index=2, text="…")
    data1 = {"entities": [{
        "name": "ProdOrder", "displayName": "生产工单", "aliases": ["工单"],
        "description": "生产任务单",
        "attributes": [{"name": "order_id", "displayName": "工单号"}],
        "quote": "工单号唯一标识一张生产工单",
    }], "relations": [], "rules": []}
    data2 = {"entities": [{
        "name": "ProdOrder", "displayName": "生产工单", "aliases": ["生产订单"],
        "description": "",
        "attributes": [{"name": "order_id", "displayName": "工单编号"},
                       {"name": "qty", "displayName": "数量"}],
        "quote": "每张生产工单记录计划数量",
    }], "relations": [], "rules": []}

    entities, relations, rules = merge_candidates([(c1, data1), (c2, data2)])

    assert len(entities) == 1
    ent = entities[0]
    assert ent.display_name == "生产工单"
    assert "生产订单" in ent.aliases and "工单" in ent.aliases
    assert len(ent.attributes) == 2          # order_id 合并，qty 新增
    assert len(ent.evidence) == 2            # 两段出处都留
    assert relations == [] and rules == []


def test_merge_candidates_requires_quote_for_relations_and_rules():
    chunk = Chunk(doc="a.md", index=1, text="…")
    data = {
        "entities": [],
        "relations": [{"from": "A", "to": "B", "label": "属于"},
                      {"from": "A", "to": "C", "label": "包含", "quote": "A 包含 C"}],
        "rules": [{"statement": "不能直接相加"},
                  {"statement": "跨天不能求和", "quote": "跨天求和会膨胀", "kind": "constraint"}],
    }
    _, relations, rules = merge_candidates([(chunk, data)])
    assert len(relations) == 2               # 关系允许无 quote，由后续对齐决定去留
    assert len(rules) == 1                   # 规则必须有 quote
    assert rules[0]["quote"] == "跨天求和会膨胀"


# ── ④ 对齐 ──────────────────────────────────────────────────────────────────
TABLES = {
    "dwd_prod_order": {
        "desc": "生产工单",
        "fields": [
            {"field_name": "order_id", "field_type": "bigint", "field_desc": "工单号"},
            {"field_name": "qty", "field_type": "decimal", "field_desc": "计划数量"},
        ],
    },
    "dwd_vehicle": {
        "desc": "整车",
        "fields": [{"field_name": "vin", "field_type": "varchar", "field_desc": "车架号"}],
    },
}


def _entity(name, display, attrs=(), aliases=()):
    ent = CandidateEntity(key=normalize_key(display), name=name, display_name=display,
                          aliases=list(aliases))
    for attr_name, attr_display in attrs:
        ent.attributes[normalize_key(attr_name)] = {
            "name": attr_name, "displayName": attr_display, "type": "string",
            "businessMeaning": "", "evidence": [], "source_column": None, "unmapped": True,
        }
    return ent


def test_align_entities_binds_table_and_columns():
    ent = _entity("ProdOrder", "生产工单", [("order_id", "工单号"), ("qty", "计划数量")])
    align_entities([ent], TABLES)

    assert ent.table == "dwd_prod_order"
    assert ent.align_score > 0
    assert ent.attributes[normalize_key("order_id")]["source_column"] == "order_id"
    assert ent.attributes[normalize_key("qty")]["source_column"] == "qty"
    assert all(not a["unmapped"] for a in ent.attributes.values())
    # 对齐证据里应记录表名与命中列
    schema_ev = [e for e in ent.evidence if e.kind == "schema"]
    assert schema_ev and schema_ev[0].ref == "dwd_prod_order"


def test_align_entities_marks_unmapped_instead_of_fabricating():
    ent = _entity("WeatherForecast", "天气预测", [("temperature", "温度")])
    align_entities([ent], TABLES)

    assert ent.table == ""
    assert ent.unmapped_reason
    assert ent.attributes[normalize_key("temperature")]["unmapped"] is True
    assert ent.attributes[normalize_key("temperature")]["source_column"] is None


def test_align_entities_does_not_bind_two_entities_to_same_table():
    a = _entity("ProdOrder", "生产工单", [("order_id", "工单号")])
    b = _entity("ProdOrderBak", "生产工单备份", [("order_id", "工单号")])
    align_entities([a, b], TABLES)
    assert len({e.table for e in (a, b) if e.table}) <= 1


# ── ⑤ 关系 ──────────────────────────────────────────────────────────────────
def test_resolve_relations_drops_unmapped_endpoints():
    order = _entity("ProdOrder", "生产工单", [("order_id", "工单号")])
    vehicle = _entity("Vehicle", "整车", [("vin", "车架号")])
    ghost = _entity("Ghost", "幽灵实体")
    align_entities([order, vehicle, ghost], TABLES)

    rels = resolve_relations([
        {"from": "生产工单", "to": "整车", "label": "产出", "cardinality": "N:1", "quote": "工单产出整车"},
        {"from": "生产工单", "to": "幽灵实体", "label": "关联"},
    ], [order, vehicle, ghost])

    assert len(rels) == 1
    assert rels[0]["source"] == "ProdOrder" and rels[0]["target"] == "Vehicle"
    assert rels[0]["cardinality"] == "N:1"
    assert rels[0]["evidence"][0]["quote"] == "工单产出整车"


def test_infer_fk_relations_from_id_columns():
    order = _entity("ProdOrder", "生产工单", [("vehicle_id", "整车ID")])
    vehicle = _entity("Vehicle", "整车", [("vin", "车架号")])
    tables = copy.deepcopy(TABLES)
    tables["dwd_prod_order"]["fields"].append(
        {"field_name": "vehicle_id", "field_type": "bigint", "field_desc": "整车ID"})
    align_entities([order, vehicle], tables)

    rels = infer_fk_relations([order, vehicle])
    assert len(rels) == 1
    assert rels[0]["source"] == "ProdOrder" and rels[0]["target"] == "Vehicle"
    assert rels[0]["cardinality"] == "N:1"
    assert rels[0]["evidence"][0]["kind"] == "schema"


# ── ⑥ 约束草稿 ──────────────────────────────────────────────────────────────
def test_build_constraint_drafts_requires_quote_and_dedupes():
    rules = [
        {"statement": "跨天不能直接求和", "quote": "跨天求和会膨胀 89 倍", "doc": "a.md", "location": "第 1 段"},
        {"statement": "跨天不能直接求和", "quote": "重复", "doc": "a.md", "location": "第 2 段"},
        {"statement": "没有原文依据的规则", "quote": ""},
    ]
    drafts = build_constraint_drafts(rules)
    assert len(drafts) == 1
    assert drafts[0]["severity"] == "warn"
    assert "跨天求和会膨胀" in drafts[0]["description"]
    assert drafts[0]["evidence"][0]["kind"] == "document"


# ── ⑦ 端到端（stub LLM）─────────────────────────────────────────────────────
def _parse_sse(lines):
    events = []
    for line in lines:
        if not line.startswith("data: "):
            continue
        payload = line[6:].strip()
        if payload == "[DONE]":
            events.append({"event": "done"})
            continue
        events.append(json.loads(payload))
    return events


def test_run_pipeline_end_to_end(monkeypatch):
    monkeypatch.setattr(
        pipe.dwd_catalog, "get_table_schema",
        lambda tn, db=None: TABLES.get(tn, {}).get("fields", []),
    )
    monkeypatch.setattr(pipe.dwd_catalog, "list_tables", lambda db=None: [
        {"table_name": "dwd_prod_order", "table_desc": "生产工单"},
        {"table_name": "dwd_vehicle", "table_desc": "整车"},
    ], raising=False)

    doc = """# 1 生产工单
生产工单是生产任务的最小单元，字段 order_id 唯一标识。
# 2 整车
整车通过车架号 vin 标识，一张工单产出一台整车。
# 3 口径
跨天不能直接对库存快照求和，会膨胀。
"""
    calls = []

    def fake_llm(prompt: str) -> str:
        calls.append(prompt)
        if "生产工单是生产任务" in prompt:
            return json.dumps({
                "entities": [{
                    "name": "ProdOrder", "displayName": "生产工单", "aliases": ["工单"],
                    "description": "生产任务单",
                    "attributes": [{"name": "order_id", "displayName": "工单号", "type": "integer"}],
                    "quote": "生产工单是生产任务的最小单元",
                }],
                "relations": [], "rules": [],
            }, ensure_ascii=False)
        if "车架号 vin" in prompt:
            return json.dumps({
                "entities": [{
                    "name": "Vehicle", "displayName": "整车",
                    "attributes": [{"name": "vin", "displayName": "车架号"}],
                    "quote": "整车通过车架号 vin 标识",
                }],
                "relations": [{"from": "生产工单", "to": "整车", "label": "产出",
                               "cardinality": "1:1", "quote": "一张工单产出一台整车"}],
                "rules": [],
            }, ensure_ascii=False)
        return json.dumps({
            "entities": [], "relations": [],
            "rules": [{"statement": "跨天不能直接对库存快照求和",
                       "quote": "跨天不能直接对库存快照求和，会膨胀"}],
        }, ensure_ascii=False)

    events = _parse_sse(list(run_pipeline(
        table_names=["dwd_prod_order", "dwd_vehicle"],
        document_keys=["spec.md"],
        business_desc="整车生产工单与整车",
        db=None,
        llm_call=fake_llm,
        document_texts={"spec.md": doc},
    )))

    # 事件完整性
    progress = [e for e in events if e.get("event") == "progress"]
    result = [e for e in events if e.get("event") == "result"]
    assert progress and result and events[-1]["event"] == "done"
    assert [p["stage"] for p in progress] == sorted(p["stage"] for p in progress)

    data = result[0]["data"]
    assert {e["displayName"] for e in data["entities"]} == {"生产工单", "整车"}
    assert all(not e["unmapped"] for e in data["entities"])
    assert data["quality"]["entitiesMapped"] == 2
    assert data["quality"]["chunks"] == 3
    assert len(data["constraints"]) == 1
    # 关系：一条来自文档 + 可能一条来自外键推断，至少文档那条要在
    labels = [r["displayName"] for r in data["relations"]]
    assert any("生产工单" in lab and "整车" in lab for lab in labels)
    # 每条实体都带文档证据
    assert all(e["evidence"] for e in data["entities"])
    assert calls, "应至少调用一次 LLM"


def test_run_pipeline_handles_empty_documents(monkeypatch):
    monkeypatch.setattr(pipe.dwd_catalog, "get_table_schema", lambda tn, db=None: [])
    events = _parse_sse(list(run_pipeline(
        table_names=[], document_keys=["empty.md"], business_desc="",
        db=None, llm_call=lambda p: "{}", document_texts={"empty.md": "   "},
    )))
    result = [e for e in events if e.get("event") == "result"][0]["data"]
    assert result["entities"] == []
    assert result["quality"]["chunks"] == 0
    assert "empty.md" in result["quality"]["empty_docs"]
    assert events[-1]["event"] == "done"
