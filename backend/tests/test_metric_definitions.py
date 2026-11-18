"""指标定义（在平台上新建指标）的测试。

## 用不依赖 Cube 的纯逻辑做主力

写文件 + 等 Cube 编译 + probe 查询这条链路依赖外部服务，放进单测会又慢又脆。
所以这里主要测**最容易出错、且完全本地可验**的部分：

    · 生成的 YAML 合不合法（能不能被 yaml.safe_load 解析）
    · 往现有文件里插 measure 时，注释和顺序有没有被毁
    · 插入后原有指标有没有丢
    · "生成产物"和"平台自有文件"有没有判对

真实的"写完 Cube 能不能查"由 scripts 里的端到端脚本覆盖。

## 为什么注释保留是硬要求

现有 6 个 cube YAML 里有大量 PRD 口径标注、以及本轮的日期过滤注释
（`口径修正 2026-11-08 ... WHERE record_date = (SELECT MAX(...))`）。
如果用 yaml.safe_load + yaml.dump 做往返，这些注释会**全部丢失**，
而它们承载的是"为什么这么算"的理由。所以改动必须是文本插入。
"""
from __future__ import annotations

import yaml
import pytest

from app.services import metric_definition_service as svc


def payload(**kw):
    base = {
        "cube": "demo_cube",
        "measure": "demo_total",
        "title": "示例合计",
        "type": "sum",
        "sql": "amount",
        "description": "示例",
    }
    base.update(kw)
    return base


# ── 参数校验 ──────────────────────────────────────────────

def test_rejects_bad_cube_name():
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._validate_payload(payload(cube="Demo-Cube"))
    assert "cube 名称" in ei.value.message


def test_rejects_bad_measure_name():
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._validate_payload(payload(measure="1bad"))
    assert "measure 名称" in ei.value.message


def test_rejects_unknown_type():
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._validate_payload(payload(type="median"))
    assert "不支持的度量类型" in ei.value.message


def test_rejects_empty_sql():
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._validate_payload(payload(sql="  "))
    assert "度量表达式" in ei.value.message


def test_accepts_valid_payload():
    spec = svc._validate_payload(payload())
    assert spec["cube"] == "demo_cube"
    assert spec["type"] == "sum"


# ── 生成新 cube 文件 ──────────────────────────────────────

def test_new_cube_file_is_valid_yaml():
    p = payload()
    spec = svc._validate_payload(p)
    text = svc._new_cube_file(spec, {
        **p,
        "cubeSql": "SELECT a, b FROM t",
        "cubeTitle": "示例 cube",
        "dimensions": [
            {"name": "a", "title": "甲", "sql": "a", "type": "string"},
        ],
    }).replace("__MEASURES__", "\n".join(svc._measure_block(spec)))

    doc = yaml.safe_load(text)
    assert [c["name"] for c in doc["cubes"]] == ["demo_cube"]
    cube = doc["cubes"][0]
    assert cube["sql"] == "SELECT a, b FROM t"
    assert [d["name"] for d in cube["dimensions"]] == ["a"]
    assert [m["name"] for m in cube["measures"]] == ["demo_total"]


def test_new_cube_requires_source_sql():
    p = payload()
    spec = svc._validate_payload(p)
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._new_cube_file(spec, p)          # 没给 cubeSql
    assert "cubeSql" in ei.value.message


def test_new_cube_file_carries_platform_marker():
    """平台自有文件必须带标记，否则会被当成生成产物。"""
    p = payload()
    spec = svc._validate_payload(p)
    text = svc._new_cube_file(spec, {**p, "cubeSql": "SELECT 1"})
    assert svc.PLATFORM_MARKER in text
    assert svc._is_generated(text) is False


# ── 判"生成产物" ──────────────────────────────────────────

GENERATED_HEADER = """# 本文件由 build_cube_model.py 从 x_semantic.yaml 自动生成
# 不要手改 —— 改 x_semantic.yaml 然后重跑生成脚本

cubes:
- name: c1
"""


def test_detects_generated_file():
    assert svc._is_generated(GENERATED_HEADER) is True


def test_platform_file_not_treated_as_generated():
    """平台文件的注释里也会出现 build_cube_model.py，不能被误判。

    踩过：`# 该 cube 由元枢平台创建，不参与 build_cube_model.py 的生成`
    含关键字，旧实现直接返回 True，导致新建的 cube 被标成"生成产物"。
    """
    text = svc.PLATFORM_MARKER + "\n\ncubes:\n- name: p1\n"
    assert svc._is_generated(text) is False


# ── 插入到现有 cube（文本操作，重点）──────────────────────

EXISTING = """# 本文件由 build_cube_model.py 从 x_semantic.yaml 自动生成
# 不要手改

cubes:
- name: c1
  title: 一号
  # 口径修正 2026-11-08：只取最新快照日
  sql: SELECT * FROM t WHERE record_date = (SELECT MAX(record_date) FROM t)
  dimensions:
  - name: record_date
    title: 快照日
    sql: record_date
    type: time
  # 下面这些指标是 PRD 里定义的
  measures:
  - name: m1
    title: 指标一
    sql: a
    type: sum
    description: 原有指标
  - name: m2
    title: 指标二
    sql: b
    type: sum

- name: c2
  title: 二号
  sql: SELECT * FROM t2
  measures:
  - name: other
    title: 别人的指标
    sql: x
    type: sum
"""


def test_insert_measure_keeps_comments_and_order():
    spec = svc._validate_payload(payload(cube="c1", measure="m3", sql="c"))
    text = svc._insert_measure_into_cube_text(EXISTING, "c1", spec)

    # 注释一条都不能丢
    assert "口径修正 2026-11-08" in text
    assert "下面这些指标是 PRD 里定义的" in text
    assert "WHERE record_date = (SELECT MAX(record_date) FROM t)" in text

    doc = yaml.safe_load(text)
    c1 = next(c for c in doc["cubes"] if c["name"] == "c1")
    names = [m["name"] for m in c1["measures"]]
    assert names == ["m1", "m2", "m3"], f"顺序被破坏: {names}"


def test_insert_does_not_touch_other_cubes():
    spec = svc._validate_payload(payload(cube="c1", measure="m3", sql="c"))
    text = svc._insert_measure_into_cube_text(EXISTING, "c1", spec)
    doc = yaml.safe_load(text)
    c2 = next(c for c in doc["cubes"] if c["name"] == "c2")
    assert [m["name"] for m in c2["measures"]] == ["other"]


def test_insert_into_cube_without_measures_block():
    text = """cubes:
- name: c9
  sql: SELECT 1
  dimensions: []
"""
    spec = svc._validate_payload(payload(cube="c9", measure="newm", sql="x"))
    out = svc._insert_measure_into_cube_text(text, "c9", spec)
    doc = yaml.safe_load(out)
    assert [m["name"] for m in doc["cubes"][0]["measures"]] == ["newm"]


def test_insert_unknown_cube_raises():
    spec = svc._validate_payload(payload(cube="nope", measure="m", sql="x"))
    with pytest.raises(svc.MetricDefinitionError):
        svc._insert_measure_into_cube_text(EXISTING, "nope", spec)


# ── 插入后自检 ────────────────────────────────────────────

def test_verify_catches_lost_measure():
    """如果插入把原有指标弄丢，自检必须抛错（这样才会回滚）。"""
    spec = svc._validate_payload(payload(cube="c1", measure="m3", sql="c"))
    text = svc._insert_measure_into_cube_text(EXISTING, "c1", spec)
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._verify_text(text, "c1", "m3", {"m1", "m2", "ghost"})
    assert "丢失" in ei.value.message


def test_verify_catches_broken_yaml():
    with pytest.raises(svc.MetricDefinitionError) as ei:
        svc._verify_text("cubes:\n- name: [unclosed", "c1", "m1", set())
    assert "无法解析" in ei.value.message


def test_verify_ok():
    spec = svc._validate_payload(payload(cube="c1", measure="m3", sql="c"))
    text = svc._insert_measure_into_cube_text(EXISTING, "c1", spec)
    svc._verify_text(text, "c1", "m3", {"m1", "m2"})   # 不抛即通过


# ── 真实模型目录 ──────────────────────────────────────────

def test_list_definitions_reads_real_models():
    """读真实模型目录：至少能列出 cube，且都带文件名与生成物标记。"""
    try:
        out = svc.list_definitions()
    except svc.MetricDefinitionError:
        pytest.skip("Cube 模型目录不可用")
    assert out["cubeCount"] > 0
    for c in out["cubes"]:
        assert c["fileName"].endswith(".yml")
        assert isinstance(c["generated"], bool)
        assert c["measureCount"] == len(c["measures"])
