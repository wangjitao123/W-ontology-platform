"""业务约束的增删改 + 检测器注册表 + 试跑校验。

## 为什么不能给个自由 JSON 框

约束的执行部分（检测器）是 **Python 函数**，参数形状固定。让用户在界面上手写
`detector_json` 等于让人猜函数签名，改错一个 key 就静默失效——规则看着配了，
实际永远不触发。这比没配更危险。

所以做的是 **"选检测器类型 → 按它自己的参数表单填"**：

    GET /semantics/detectors   返回每种检测器的参数说明（标签/类型/是否必填/默认值）
    前端据此渲染表单，不让人碰 JSON

这是"约束语言"的第一步：**参数声明式，检查逻辑仍是代码**。
新增一类检查还是要写 Python——但至少现有 6 类的参数可以自助配。

## 试跑是这层的核心价值

配完规则，最该问的是：**"我填的这条规则，到底拦不拦得住我想拦的那种查询？"**

`validate()` 支持传一个示例（SQL 或 cube 查询），用真实检测器跑一遍，回答：

    · 你的参数合法吗（必填项有没有、类型对不对）
    · 遇到这个示例会触发吗（不触发就警告——参数大概填错了）

## 为什么约束要能"不拦只提示"

`severity` + `enforce` 两个字段分开是有意的：

    severity=block  + enforce=true    → 违反时拒绝返回数字
    severity=block  + enforce=false   → 违反时只提示（先观察一段时间再打开拦截）
    severity=warn                     → 永远只提示

新写的规则建议先 enforce=false 跑一阵，确认不误拦再打开。
"""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.semantic import SemanticConstraint, SemanticEvidence
from app.utils.identifiers import gen_uuid

logger = logging.getLogger(__name__)

SEVERITIES = ("block", "warn", "info")
CONSTRAINT_TYPES = ("grain", "aggregation", "scope", "identity", "unit", "quality")
TARGET_KINDS = ("entity", "attribute", "relation", "metric", "cube")


class ConstraintError(Exception):
    def __init__(self, message: str, *, detail: str | None = None, status: int = 400) -> None:
        self.message = message
        self.detail = detail
        self.status = status
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False, "message": self.message}
        if self.detail:
            out["detail"] = self.detail
        return out


def _p(key: str, label: str, kind: str = "string", *, required: bool = False,
       default: Any = None, help: str = "", examples: list[str] | None = None) -> dict:
    return {
        "key": key,
        "label": label,
        "type": kind,          # string / string_list / bool
        "required": required,
        "default": default,
        "help": help,
        "examples": examples or [],
    }


# ── 检测器注册表 ──────────────────────────────────────────
# key 必须和 guardrail_engine._DETECTORS 里的键一一对应（有测试守着）。

DETECTOR_SPECS: dict[str, dict[str, Any]] = {
    "snapshot_aggregate_without_date": {
        "label": "快照表跨日聚合",
        "hint": "对按日期存快照的表做 SUM/AVG，却没限定日期 → 结果被重复累加",
        "appliesTo": ["sql", "cube"],
        "params": [
            _p("tables", "物理表名", "string_list", required=True,
               help="如 dwd_sap_inv_wms_aging_detail_1da（不带库名前缀也可以）",
               examples=["dwd_sap_inv_wms_aging_detail_1da"]),
            _p("cubes", "Cube 名", "string_list",
               help="要拦哪些 cube 的查询。留空表示只拦直接查源表的 SQL"),
            _p("date_column", "日期列", "string", default="record_date",
               help="源表里表示快照日的列，如 record_date / data_date"),
        ],
    },
    "identity_by_name": {
        "label": "用名称当身份",
        "hint": "COUNT(DISTINCT 名称列) 会把重名的不同实体算成一个",
        "appliesTo": ["sql"],
        "params": [
            _p("name_columns", "名称列", "string_list", required=True,
               help="如 material_name、customer_name（用编码列才是对的）",
               examples=["material_name"]),
        ],
    },
    "required_scope_filter": {
        "label": "缺必须的口径过滤",
        "hint": "查某张表却不带业务范围条件（如已删除、签约状态）→ 口径不对",
        "appliesTo": ["sql", "cube"],
        "params": [
            _p("tables", "物理表名", "string_list", required=True),
            _p("cubes", "Cube 名", "string_list"),
            _p("required_sql", "SQL 里必须出现的条件片段", "string_list",
               help="如 contract_deleted = 0；出现任意一个就算满足"),
            _p("required_filters", "Cube 里必须带的过滤成员", "string_list",
               help="如 contract_vehicle.sign_state"),
            _p("scope_builtin", "口径已内置在模型里", "bool", default=False,
               help="勾上表示该范围条件已经写进 cube SQL 里，不再拦截"),
        ],
    },
    "forbidden_drilldown": {
        "label": "聚合级指标被下钻",
        "hint": "对已聚合的 cube 按明细维度下钻 → 维度组合不存在，结果为空或错",
        "appliesTo": ["cube"],
        "params": [
            _p("cubes", "Cube 名", "string_list", required=True),
            _p("forbidden_members", "禁止使用的维度", "string_list", required=True,
               help="如 finance_summary.customer_name（聚合级没有这个明细）"),
        ],
    },
    "cross_namespace_join": {
        "label": "跨命名空间 JOIN",
        "hint": "把编码空间不相交的两张表按同一列 JOIN → 结果全空或错配",
        "appliesTo": ["sql"],
        "params": [
            _p("tables", "涉及的表（两张都要列）", "string_list", required=True),
            _p("column", "JOIN 用的列", "string", required=True,
               help="如 contract_code"),
        ],
    },
    "stock_measure_summed": {
        "label": "存量指标跨期求和",
        "hint": "期初/余额这类存量字段跨期 SUM → 多个期的存量被叠加",
        "appliesTo": ["sql", "cube"],
        "params": [
            _p("cubes", "Cube 名", "string_list"),
            _p("measures", "存量指标名", "string_list", required=True,
               help="如 opening_inventory、return_qty",
               examples=["opening_inventory"]),
            _p("required_member", "必须限定的成员", "string", required=True,
               help="如 production_month（限定到单个期才允许求和）"),
        ],
    },
}


def list_detectors() -> dict[str, Any]:
    from app.services.guardrail_engine import _DETECTORS

    missing = set(_DETECTORS) - set(DETECTOR_SPECS)
    extra = set(DETECTOR_SPECS) - set(_DETECTORS)
    if missing or extra:
        # 注册表和实现不一致时不能假装没事：前端会渲染出跑不了的检测器
        logger.error("检测器注册表与实现不一致 missing=%s extra=%s", missing, extra)

    return {
        "detectors": [
            {"type": t, **spec} for t, spec in DETECTOR_SPECS.items()
        ],
        "severities": [
            {"value": "block", "label": "拦截", "hint": "违反时拒绝返回数字（需配合 enforce）"},
            {"value": "warn", "label": "提示", "hint": "违反时只给提示"},
            {"value": "info", "label": "背景", "hint": "只做说明"},
        ],
        "constraintTypes": list(CONSTRAINT_TYPES),
        "targetKinds": list(TARGET_KINDS),
        "consistent": not missing and not extra,
        "missingImplementations": sorted(missing),
    }


# ── 参数校验 ──────────────────────────────────────────────

def _normalize_detector(detector: Any) -> dict[str, Any]:
    if not isinstance(detector, dict):
        raise ConstraintError("缺少检测器配置 detector")
    dtype = str(detector.get("type") or "").strip()
    if not dtype:
        raise ConstraintError("检测器缺少 type")
    spec = DETECTOR_SPECS.get(dtype)
    if spec is None:
        raise ConstraintError(
            f"不认识的检测器类型 {dtype}",
            detail="可选：" + "、".join(DETECTOR_SPECS),
        )

    out: dict[str, Any] = {"type": dtype}
    problems: list[str] = []
    for p in spec["params"]:
        key, kind = p["key"], p["type"]
        raw = detector.get(key, p["default"])
        if kind == "string_list":
            if isinstance(raw, str):
                raw = [x.strip() for x in re.split(r"[,\n]", raw) if x.strip()]
            elif raw is None:
                raw = []
            else:
                raw = [str(x).strip() for x in raw if str(x).strip()]
            if p["required"] and not raw:
                problems.append(f"{p['label']}（{key}）不能为空")
            if raw:
                out[key] = raw
        elif kind == "bool":
            out[key] = bool(raw)
        else:
            val = ("" if raw is None else str(raw)).strip()
            if p["required"] and not val:
                problems.append(f"{p['label']}（{key}）不能为空")
            if val:
                out[key] = val
    if problems:
        raise ConstraintError("检测器参数不完整", detail="；".join(problems))
    return out


def _normalize_constraint(payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ConstraintError("缺少约束名称 name")

    severity = str(payload.get("severity") or "warn").strip()
    if severity not in SEVERITIES:
        raise ConstraintError(f"severity 只能是 {SEVERITIES}")

    ctype = str(payload.get("constraintType") or payload.get("constraint_type") or "quality").strip()
    if ctype not in CONSTRAINT_TYPES:
        raise ConstraintError(f"constraintType 只能是 {CONSTRAINT_TYPES}")

    target_kind = str(payload.get("targetKind") or payload.get("target_kind") or "cube").strip()
    if target_kind not in TARGET_KINDS:
        raise ConstraintError(f"targetKind 只能是 {TARGET_KINDS}")

    detector = payload.get("detector")
    normalized_detector = _normalize_detector(detector) if detector else None

    keywords = payload.get("triggerKeywords") or payload.get("trigger_keywords") or []
    if isinstance(keywords, str):
        keywords = [x.strip() for x in re.split(r"[,\n]", keywords) if x.strip()]

    enforce = bool(payload.get("enforce"))
    if enforce and severity != "block":
        # enforce 只对 block 有意义；warn/info 勾了也不会拦，早点纠正比事后困惑好
        enforce = False

    return {
        "id": str(payload.get("id") or "").strip() or None,
        "name": name,
        "severity": severity,
        "constraintType": ctype,
        "targetKind": target_kind,
        "targetId": str(payload.get("targetId") or payload.get("target_id") or "").strip() or None,
        "description": str(payload.get("description") or "").strip(),
        "remedy": str(payload.get("remedy") or "").strip(),
        "triggerKeywords": [str(k) for k in keywords],
        "scope": str(payload.get("scope") or "query").strip(),
        "priority": int(payload.get("priority") or 100),
        "autoSurface": bool(payload.get("autoSurface", True)),
        "status": str(payload.get("status") or "active").strip(),
        "detector": normalized_detector,
        "enforce": enforce,
        "evidenceIds": payload.get("evidenceIds") or payload.get("evidence_ids") or [],
        # 可选：顺手创建一条证据
        "evidence": payload.get("evidence") or None,
    }


# ── 试跑 ──────────────────────────────────────────────────

def _fire(db: Session, detector: dict[str, Any], test: dict[str, Any]) -> dict[str, Any]:
    """用真实检测器跑一遍示例，回答"这条规则拦不拦得住"。"""
    from app.services.guardrail_engine import (
        _detect_cross_namespace_join,
        _detect_forbidden_drilldown,
        _detect_identity_by_name,
        _detect_required_scope_filter,
        _detect_snapshot_aggregate_without_date,
        _detect_stock_measure_summed,
    )

    impl = {
        "snapshot_aggregate_without_date": _detect_snapshot_aggregate_without_date,
        "identity_by_name": _detect_identity_by_name,
        "required_scope_filter": _detect_required_scope_filter,
        "forbidden_drilldown": _detect_forbidden_drilldown,
        "cross_namespace_join": _detect_cross_namespace_join,
        "stock_measure_summed": _detect_stock_measure_summed,
    }.get(detector["type"])
    if impl is None:
        raise ConstraintError(f"检测器 {detector['type']} 没有实现")

    sql = (test.get("sql") or "").strip() or None
    cube_query = test.get("cubeQuery") or None
    cube_name = (test.get("cubeName") or "").strip()
    if not sql and not cube_query:
        raise ConstraintError("试跑需要提供 sql 或 cubeQuery 之一")

    violated, reason, remedy, confidence = impl(
        detector, sql=sql, cube_query=cube_query, cube_name=cube_name,
    )
    return {
        "violated": bool(violated),
        "confidence": confidence,
        "reason": reason,
        "remedy": remedy,
        "input": {"sql": sql, "cubeName": cube_name, "cubeQuery": cube_query},
    }


def validate(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    """校验一条约束配置（可选带示例试跑）。不落库。"""
    spec = _normalize_constraint(payload)
    result: dict[str, Any] = {
        "ok": True,
        "spec": spec,
        "checks": [],
        "firing": None,
        "warnings": [],
    }

    # 1) 基本字段
    result["checks"].append({
        "name": "名称与分级",
        "ok": True,
        "detail": f"{spec['name']} / {spec['severity']}"
                  + ("（会拦截）" if spec["enforce"] else "（只提示）"),
    })

    # 2) 检测器
    if spec["detector"] is None:
        result["checks"].append({
            "name": "检测器", "ok": True,
            "detail": "没有配置检测器 —— 这条约束只会作为提示展示，不会自动检查",
        })
        result["warnings"].append(
            "没有检测器的约束不会被自动执行。如果这是有意的（纯说明性约束）可忽略。"
        )
    else:
        keys = [k for k in spec["detector"] if k != "type"]
        result["checks"].append({
            "name": "检测器参数",
            "ok": True,
            "detail": f"{DETECTOR_SPECS[spec['detector']['type']]['label']}：{', '.join(keys)}",
        })

    # 3) enforce 与 severity 的关系
    if spec["severity"] != "block" and payload.get("enforce"):
        result["warnings"].append(
            f"severity={spec['severity']} 时 enforce 不生效（只有 block 才会拦截），已自动忽略。"
        )
    if spec["severity"] == "block" and spec["detector"] and not spec["enforce"]:
        result["warnings"].append(
            "这条规则不会拦截，只提示。确认不误拦之后再打开 enforce。"
        )

    # 4) 试跑
    test = payload.get("test")
    if test and spec["detector"]:
        try:
            firing = _fire(db, spec["detector"], test)
            result["firing"] = firing
            result["checks"].append({
                "name": "试跑",
                "ok": firing["violated"],
                "detail": (
                    firing["reason"] if firing["violated"]
                    else "示例查询**没有**触发这条规则 —— 参数可能填得不对，换个更贴近的示例试试"
                ),
            })
            if not firing["violated"]:
                result["ok"] = False
        except ConstraintError as e:
            result["checks"].append({"name": "试跑", "ok": False, "detail": e.message})
            result["ok"] = False
    elif test and not spec["detector"]:
        result["warnings"].append("没有检测器，无法试跑")

    return result


# ── 增删改 ────────────────────────────────────────────────

def create(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    spec = _normalize_constraint(payload)

    cid = spec["id"] or f"sem_c_{gen_uuid()[:8]}"
    if db.get(SemanticConstraint, cid) is not None:
        raise ConstraintError(f"约束 {cid} 已存在，请用更新接口")

    evidence_ids = list(spec["evidenceIds"] or [])
    ev = spec.get("evidence")
    if ev and (ev.get("title") or ev.get("query")):
        ev_id = f"ev_{gen_uuid()[:8]}"
        db.add(SemanticEvidence(
            id=ev_id,
            title=str(ev.get("title") or spec["name"]),
            source=str(ev.get("source") or "manual"),
            query=str(ev.get("query") or ""),
            result=str(ev.get("result") or ""),
            validation_method=str(ev.get("validationMethod") or "manual"),
        ))
        evidence_ids.append(ev_id)

    row = SemanticConstraint(
        id=cid,
        name=spec["name"],
        target_kind=spec["targetKind"],
        target_id=spec["targetId"] or "",
        constraint_type=spec["constraintType"],
        severity=spec["severity"],
        description=spec["description"],
        remedy=spec["remedy"],
        trigger_keywords=spec["triggerKeywords"],
        evidence_ids=evidence_ids,
        scope=spec["scope"],
        status=spec["status"],
        priority=spec["priority"],
        auto_surface=spec["autoSurface"],
        detector_json=spec["detector"],
        enforce=spec["enforce"],
    )
    db.add(row)
    db.commit()
    return {"ok": True, "id": cid, "evidenceIds": evidence_ids, "message": "约束已创建"}


def update(db: Session, constraint_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    row = db.get(SemanticConstraint, constraint_id)
    if row is None:
        raise ConstraintError("约束不存在", status=404)
    spec = _normalize_constraint({**payload, "id": constraint_id})

    row.name = spec["name"]
    row.target_kind = spec["targetKind"]
    row.target_id = spec["targetId"] or ""
    row.constraint_type = spec["constraintType"]
    row.severity = spec["severity"]
    row.description = spec["description"]
    row.remedy = spec["remedy"]
    row.trigger_keywords = spec["triggerKeywords"]
    row.scope = spec["scope"]
    row.status = spec["status"]
    row.priority = spec["priority"]
    row.auto_surface = spec["autoSurface"]
    row.detector_json = spec["detector"]
    row.enforce = spec["enforce"]
    if spec["evidenceIds"]:
        row.evidence_ids = spec["evidenceIds"]
    db.commit()
    return {"ok": True, "id": constraint_id, "message": "约束已更新"}


def remove(db: Session, constraint_id: str) -> dict[str, Any]:
    row = db.get(SemanticConstraint, constraint_id)
    if row is None:
        raise ConstraintError("约束不存在", status=404)
    # 软删：历史问题里引用过这个约束 id，硬删会让记录失去依据
    row.status = "deleted"
    row.auto_surface = False
    row.enforce = False
    db.commit()
    return {"ok": True, "id": constraint_id, "message": "约束已删除（软删除）"}


def set_enforce(db: Session, constraint_id: str, enforce: bool) -> dict[str, Any]:
    """单独开/关拦截。新规则通常先 enforce=false 观察一段。"""
    row = db.get(SemanticConstraint, constraint_id)
    if row is None:
        raise ConstraintError("约束不存在", status=404)
    if enforce and row.severity != "block":
        raise ConstraintError(
            f"只有 severity=block 的约束才能开启拦截（当前 {row.severity}）",
            detail="先把严重级别改成 block，再开拦截",
        )
    if enforce and not row.detector_json:
        raise ConstraintError(
            "这条约束没有检测器，开启拦截也没有东西可检查",
            detail="请先配置检测器类型与参数",
        )
    row.enforce = enforce
    db.commit()
    return {"ok": True, "id": constraint_id, "enforce": enforce}
