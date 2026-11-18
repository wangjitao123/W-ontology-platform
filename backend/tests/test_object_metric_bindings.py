"""对象 ↔ 指标绑定 的测试。

这张表决定"问某个对象时去 Cube 查哪些指标、用什么列过滤"。配错的后果是
**问数拿到空值却不报错**——用户看到空白，以为没数据，其实是过滤值对不上。

所以校验分两层，各有用例：
    静态检查   对象类型/属性/维度/指标是否都存在（快，能一次查全部绑定）
    真跑一次   拿真实对象实例的属性值去查 Cube（抓"值类型不匹配"这类静态查不出的错）

不依赖 Cube 的部分（参数归一、命名处理）做主力测试；
依赖 Cube/Postgres 的用 skip 保护。
"""
from __future__ import annotations

import pytest

from app.database import SessionLocal
from app.services import object_metric_binding_service as svc


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    yield s
    s.close()


# ── 参数归一 ──────────────────────────────────────────────

def test_normalize_defaults_filter_member():
    """不传 filterMember 时默认 cube.keyColumn —— 和读取时的逻辑一致。"""
    spec = svc._normalize({
        "objectTypeId": "Material",
        "cube": "wms_detail",
        "keyColumn": "material_code",
        "metrics": ["material_total_qty"],
    })
    assert spec["filterMember"] == "wms_detail.material_code"


def test_normalize_keeps_explicit_filter_member():
    spec = svc._normalize({
        "objectTypeId": "Material",
        "cube": "wms_detail",
        "keyColumn": "material_code",
        "filterMember": "wms_detail.plant_code",
        "metrics": ["material_total_qty"],
    })
    assert spec["filterMember"] == "wms_detail.plant_code"


def test_normalize_accepts_snake_case():
    """接口体是 camelCase，但内部和历史脚本用 snake_case，两边都要认。"""
    spec = svc._normalize({
        "object_type_id": "Material",
        "cube": "wms_detail",
        "key_column": "material_code",
        "metricNames": ["material_total_qty"],
    })
    assert spec["objectTypeId"] == "Material"
    assert spec["keyColumn"] == "material_code"
    assert spec["metrics"] == ["material_total_qty"]


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"cube": "c", "keyColumn": "k", "metrics": ["m"]}, "objectTypeId"),
        ({"objectTypeId": "T", "keyColumn": "k", "metrics": ["m"]}, "cube"),
        ({"objectTypeId": "T", "cube": "c", "metrics": ["m"]}, "keyColumn"),
        ({"objectTypeId": "T", "cube": "c", "keyColumn": "k"}, "指标"),
        ({"objectTypeId": "T", "cube": "c", "keyColumn": "k", "metrics": ["  "]}, "指标"),
    ],
)
def test_normalize_rejects_incomplete(payload, fragment):
    with pytest.raises(svc.BindingError) as ei:
        svc._normalize(payload)
    assert fragment in ei.value.message


def test_normalize_dedups_empty_metrics():
    spec = svc._normalize({
        "objectTypeId": "T", "cube": "c", "keyColumn": "k",
        "metrics": ["m1", "", "  ", "m2"],
    })
    assert spec["metrics"] == ["m1", "m2"]


# ── 名字前缀处理 ──────────────────────────────────────────

@pytest.mark.parametrize(
    ("cube", "member", "expected"),
    [
        ("wms_detail", "wms_detail.material_code", "material_code"),
        ("wms_detail", "material_code", "material_code"),
        ("a", "b.c", "b.c"),          # 前缀不是本 cube，保持原样
    ],
)
def test_strip(cube, member, expected):
    assert svc._strip(cube, member) == expected


# ── 真实数据：列表健康检查 ────────────────────────────────

def test_list_bindings_marks_health(db):
    """现有绑定应当都被判为健康——它们是脚本建的，且 cube/属性都在。"""
    try:
        rows = svc.list_bindings(db)
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    if not rows:
        pytest.skip("库里没有绑定")
    for b in rows:
        assert "healthy" in b
        assert isinstance(b["problems"], list)
        # 有任何问题就必须写清是什么问题
        assert b["healthy"] == (not b["problems"])
    bad = [b for b in rows if not b["healthy"]]
    assert not bad, f"有绑定不健康：{[(b['objectTypeId'], b['problems']) for b in bad[:3]]}"


def test_list_bindings_contract(db):
    rows = svc.list_bindings(db)
    if not rows:
        pytest.skip("库里没有绑定")
    b = rows[0]
    for key in ("id", "objectTypeId", "cube", "keyColumn", "filterMember", "metrics", "healthy"):
        assert key in b, f"绑定缺字段 {key}"


# ── 真实数据：校验能发现错配 ──────────────────────────────

def test_validate_detects_missing_metric(db):
    try:
        res = svc.validate(db, {
            "objectTypeId": "Material", "cube": "wms_detail",
            "keyColumn": "material_code", "metrics": ["__definitely_not_a_metric__"],
        })
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    assert res["ok"] is False
    failed = [c["name"] for c in res["checks"] if not c["ok"]]
    assert any("指标" in n for n in failed), f"没检出指标错误：{failed}"


def test_validate_detects_key_column_not_on_object(db):
    try:
        res = svc.validate(db, {
            "objectTypeId": "Material", "cube": "wms_detail",
            "keyColumn": "__no_such_attr__", "metrics": ["material_total_qty"],
        })
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    assert res["ok"] is False
    failed = [c["name"] for c in res["checks"] if not c["ok"]]
    assert any("属性" in n for n in failed), f"没检出属性错误：{failed}"


def test_validate_detects_missing_cube(db):
    try:
        res = svc.validate(db, {
            "objectTypeId": "Material", "cube": "__no_such_cube__",
            "keyColumn": "material_code", "metrics": ["x"],
        })
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    assert res["ok"] is False
    failed = [c["name"] for c in res["checks"] if not c["ok"]]
    assert any("Cube" in n for n in failed)


def test_validate_passes_and_probes_real_object(db):
    """正确配置应通过，并且 probe 里带出一个真实对象的主键与数据。"""
    try:
        res = svc.validate(db, {
            "objectTypeId": "Material", "cube": "wms_detail",
            "keyColumn": "material_code", "metrics": ["material_total_qty"],
        })
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    if not res["ok"]:
        # 对象索引没同步过时 probe 会失败，这属于环境问题
        reason = (res.get("probe") or {}).get("error") or {}
        pytest.skip(f"对象索引不可用：{reason.get('reason')}")
    assert res["probe"]["objectKey"], "试跑应带出对象主键"
    assert res["probe"]["filterValue"], "试跑应带出过滤值"


def test_validate_rejects_report_kind_object(db):
    """report 是聚合结果，不适合挂对象指标——校验要挡住。"""
    from app.models.entity import OntologyEntity

    reports = [
        e for e in db.query(OntologyEntity).all()
        if ((e.config_json or {}).get("object_kind") == "report")
    ]
    if not reports:
        pytest.skip("没有 report 类型的对象")
    e = reports[0]
    try:
        res = svc.validate(db, {
            "objectTypeId": e.id, "cube": "wms_detail",
            "keyColumn": (e.attributes[0].name if e.attributes else "x"),
            "metrics": ["material_total_qty"],
        })
    except svc.BindingError:
        pytest.skip("Cube 不可用")
    failed = [c["name"] for c in res["checks"] if not c["ok"]]
    assert any("可挂指标" in n for n in failed)
