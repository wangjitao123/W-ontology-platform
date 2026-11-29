"""约束的增删改 + 检测器注册表 + 试跑 的测试。

## 这一层最怕什么

"规则看着配了，实际永远不触发"。原因是检测器是 Python 函数、参数形状固定，
一旦界面上让人手写 JSON，改错一个 key 就静默失效——**比没配更危险**，
因为人会以为自己有保护。

所以这里钉三件事：
    1. 注册表和实现必须一一对应（否则前端渲染出跑不了的检测器）
    2. 参数校验要拦住缺必填/写错类型
    3. **通过接口创建的约束，必须真的被护栏引擎执行**（最后一条用例）

第 3 条是整层的价值所在。前两条只是保证"能配上"。
"""
from __future__ import annotations

import pytest

from app.database import SessionLocal
from app.services import constraint_service as svc


@pytest.fixture(scope="module")
def db():
    s = SessionLocal()
    yield s
    s.close()


# ── 注册表一致性 ──────────────────────────────────────────

def test_registry_matches_detector_implementations():
    """DETECTOR_SPECS 的 key 必须和 guardrail_engine._DETECTORS 完全一致。

    不一致的后果：前端列出一种检测器，用户配完保存，护栏引擎却找不到实现，
    规则永久静默失效。
    """
    from app.services.guardrail_engine import _DETECTORS

    assert set(svc.DETECTOR_SPECS) == set(_DETECTORS), (
        f"仅注册表有：{set(svc.DETECTOR_SPECS) - set(_DETECTORS)}；"
        f"仅实现有：{set(_DETECTORS) - set(svc.DETECTOR_SPECS)}"
    )


def test_list_detectors_reports_consistency():
    out = svc.list_detectors()
    assert out["consistent"] is True
    assert out["missingImplementations"] == []
    assert len(out["detectors"]) == 6
    for d in out["detectors"]:
        assert d["type"] and d["label"] and d["hint"]
        assert d["params"], f"{d['type']} 没有参数说明，前端没法渲染表单"


def test_every_detector_has_at_least_one_required_param():
    """每种检测器至少要有一个必填参数，否则配出来等于空规则。"""
    for dtype, spec in svc.DETECTOR_SPECS.items():
        assert any(p["required"] for p in spec["params"]), f"{dtype} 没有必填参数"


def test_param_kinds_are_supported():
    """前端只实现了 string / string_list / bool 三种控件。"""
    allowed = {"string", "string_list", "bool"}
    for dtype, spec in svc.DETECTOR_SPECS.items():
        for p in spec["params"]:
            assert p["type"] in allowed, f"{dtype}.{p['key']} 用了前端不支持的控件 {p['type']}"


# ── 参数归一 ──────────────────────────────────────────────

def test_normalize_parses_comma_separated_lists():
    """前端多值输入可能是逗号分隔的字符串，也要能收。"""
    d = svc._normalize_detector({
        "type": "snapshot_aggregate_without_date",
        "tables": "a, b\nc",
        "date_column": "stat_date",
    })
    assert d["tables"] == ["a", "b", "c"]
    assert d["date_column"] == "stat_date"


def test_normalize_rejects_unknown_detector():
    with pytest.raises(svc.ConstraintError) as ei:
        svc._normalize_detector({"type": "__nope__"})
    assert "不认识的检测器" in ei.value.message


def test_normalize_rejects_missing_required_param():
    with pytest.raises(svc.ConstraintError) as ei:
        svc._normalize_detector({"type": "snapshot_aggregate_without_date"})
    assert "tables" in (ei.value.detail or "")


def test_normalize_applies_defaults():
    d = svc._normalize_detector({
        "type": "snapshot_aggregate_without_date", "tables": ["t1"],
    })
    assert d["date_column"] == "record_date"


def test_normalize_keeps_bool_params():
    d = svc._normalize_detector({
        "type": "required_scope_filter", "tables": ["t"], "scope_builtin": True,
    })
    assert d["scope_builtin"] is True


# ── 约束归一 ──────────────────────────────────────────────

def test_normalize_constraint_drops_enforce_when_not_block():
    """severity 不是 block 时 enforce 没有意义，应被自动关掉。"""
    spec = svc._normalize_constraint({
        "name": "x", "severity": "warn", "enforce": True,
    })
    assert spec["enforce"] is False


def test_normalize_constraint_keeps_enforce_for_block():
    spec = svc._normalize_constraint({
        "name": "x", "severity": "block", "enforce": True,
    })
    assert spec["enforce"] is True


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"severity": "block"}, "name"),
        ({"name": "x", "severity": "fatal"}, "severity"),
        ({"name": "x", "constraintType": "nope"}, "constraintType"),
        ({"name": "x", "targetKind": "nope"}, "targetKind"),
    ],
)
def test_normalize_constraint_rejects_bad_fields(payload, fragment):
    with pytest.raises(svc.ConstraintError) as ei:
        svc._normalize_constraint(payload)
    assert fragment in (ei.value.message + (ei.value.detail or ""))


def test_normalize_constraint_without_detector_is_allowed():
    """说明性约束（没有检测器）是合法的，只是不会被自动检查。"""
    spec = svc._normalize_constraint({"name": "只是说明", "severity": "info"})
    assert spec["detector"] is None


# ── 试跑 ──────────────────────────────────────────────────

def _snapshot_payload(sql: str) -> dict:
    return {
        "name": "试跑用",
        "severity": "block",
        "enforce": True,
        "detector": {
            "type": "snapshot_aggregate_without_date",
            "tables": ["dwd_sap_inv_wms_aging_detail_1da"],
            "date_column": "record_date",
        },
        "test": {"sql": sql},
    }


def test_validate_fires_on_matching_sql(db):
    res = svc.validate(db, _snapshot_payload(
        "SELECT SUM(wms_total_value) FROM dwd_sap_inv_wms_aging_detail_1da"
    ))
    assert res["ok"] is True
    assert res["firing"]["violated"] is True
    assert res["firing"]["confidence"] == "high"


def test_validate_warns_when_sample_does_not_fire(db):
    """示例没触发 → 必须报 ok=False，否则用户会误以为规则生效了。"""
    res = svc.validate(db, _snapshot_payload(
        "SELECT SUM(wms_total_value) FROM dwd_sap_inv_wms_aging_detail_1da "
        "WHERE record_date = (SELECT MAX(record_date) FROM dwd_sap_inv_wms_aging_detail_1da)"
    ))
    assert res["ok"] is False
    assert res["firing"]["violated"] is False
    failed = [c for c in res["checks"] if not c["ok"]]
    assert any(c["name"] == "试跑" for c in failed)


def test_validate_warns_enforce_off_for_block(db):
    p = _snapshot_payload("SELECT SUM(x) FROM t")
    p["enforce"] = False
    res = svc.validate(db, p)
    assert any("不会拦截" in w for w in res["warnings"])


def test_validate_warns_when_no_detector(db):
    res = svc.validate(db, {"name": "只说明", "severity": "info"})
    assert res["ok"] is True
    assert any("不会被自动执行" in w for w in res["warnings"])


def test_empty_test_dict_means_no_sample(db):
    """`test={}` 等价于"没提供示例"，不算错误。

    前端点"校验"但没填示例时就是这个形状，不该报错——只是没有试跑而已。
    """
    p = _snapshot_payload("SELECT 1")
    p["test"] = {}
    res = svc.validate(db, p)
    assert res["ok"] is True
    assert res["firing"] is None


def test_validate_rejects_sample_without_content(db):
    """提供了 test 但 sql/cubeQuery 都是空 —— 这是真的填错了，必须报错。"""
    p = _snapshot_payload("SELECT 1")
    p["test"] = {"sql": "   ", "cubeName": ""}
    res = svc.validate(db, p)
    assert res["ok"] is False
    failed = [c for c in res["checks"] if not c["ok"]]
    assert any(c["name"] == "试跑" for c in failed)


# ── 端到端：建完真的会拦 ──────────────────────────────────

def test_created_constraint_is_enforced(db):
    """最重要的一条：通过服务创建的约束，护栏引擎必须立刻执行。

    不是"存进去了"，而是"真的拦得住"。用一张没有被任何现有约束覆盖的表，
    避免测试靠已有约束蒙混过关。
    """
    from app.services.guardrail_engine import check_sql

    payload = {
        "name": "测试：交付表跨天快照",
        "severity": "block",
        "enforce": True,
        "constraintType": "grain",
        "targetKind": "cube",
        "detector": {
            "type": "snapshot_aggregate_without_date",
            "tables": ["dwd_crm_delivery_vehicle_di"],
            "date_column": "sign_date",
        },
    }

    # 前置：这张表本来没被拦（确认基线干净）
    before = check_sql(db, "SELECT SUM(1) FROM dwd_crm_delivery_vehicle_di")
    assert not any(
        v.detector == "snapshot_aggregate_without_date"
        and "dwd_crm_delivery_vehicle_di" in (v.reason or "")
        for v in before.verdicts
    ), "基线不干净：这张表已经被别的约束拦了，测试选错了表"

    created = svc.create(db, payload)
    cid = created["id"]
    try:
        after = check_sql(db, "SELECT SUM(1) FROM dwd_crm_delivery_vehicle_di")
        hits = [
            v for v in after.verdicts
            if v.constraint_id == cid and v.violated
        ]
        assert hits, f"新建的约束没有被执行，verdicts={[v.constraint_id for v in after.verdicts]}"
        assert hits[0].enforced is True
        assert hits[0].confidence == "high"
        assert after.blocking, "应当产生拦截"

        # 加了日期限定就不该再触发
        ok = check_sql(
            db,
            "SELECT SUM(1) FROM dwd_crm_delivery_vehicle_di "
            "WHERE sign_date = (SELECT MAX(sign_date) FROM dwd_crm_delivery_vehicle_di)",
        )
        assert not [v for v in ok.verdicts if v.constraint_id == cid]
    finally:
        svc.remove(db, cid)
        row = db.get(__import__("app.models.semantic", fromlist=["SemanticConstraint"]).SemanticConstraint, cid)
        if row is not None:
            db.delete(row)
            db.commit()


def test_set_enforce_rejects_non_block(db):
    payload = {
        "name": "测试：warn 级不能开拦截",
        "severity": "warn",
        "detector": {"type": "identity_by_name", "name_columns": ["x_name"]},
    }
    created = svc.create(db, payload)
    try:
        with pytest.raises(svc.ConstraintError) as ei:
            svc.set_enforce(db, created["id"], True)
        assert "block" in ei.value.message
    finally:
        svc.remove(db, created["id"])
        from app.models.semantic import SemanticConstraint
        row = db.get(SemanticConstraint, created["id"])
        if row is not None:
            db.delete(row)
            db.commit()


def test_set_enforce_rejects_without_detector(db):
    created = svc.create(db, {"name": "测试：无检测器", "severity": "block"})
    try:
        with pytest.raises(svc.ConstraintError) as ei:
            svc.set_enforce(db, created["id"], True)
        assert "检测器" in ei.value.message
    finally:
        svc.remove(db, created["id"])
        from app.models.semantic import SemanticConstraint
        row = db.get(SemanticConstraint, created["id"])
        if row is not None:
            db.delete(row)
            db.commit()
