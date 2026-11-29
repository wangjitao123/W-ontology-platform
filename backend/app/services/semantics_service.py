"""语义层服务：约束查询 + 按问题匹配相关约束。

## 为什么要"按问题匹配"

约束写在库里不等于有用。真正的价值在于：用户问"库龄超过 180 天的库存有多少"时，
系统主动告诉他「这条口径有坑：库龄表只有单一快照日，跨天直接 SUM 会重复计算」。

匹配依据两条：
    1. `trigger_keywords` 命中问题文本（用户口语 → 约束）
    2. `target_id` 命中本次查询涉及的对象类型 / cube（结构定位）

两者是 OR 关系：命中关键词但没定位到对象，仍然提示（宁可多提示）；
定位到对象但没命中关键词，也提示（因为问题一定涉及那个对象的口径）。

## 严重级别

    block —— 违反会得出错误数字，回答时必须显式提示
    warn  —— 容易错，提示但不阻断
    info  —— 背景说明

当前**只做提示，不做硬拦截**：要硬拦截需要能解析查询结构判断是否违反，
那是另一个量级的工作（需要在 cube 查询生成后做 AST 级校验）。
所以这里的诚实定位是"护栏提示"，不是"自动纠错"。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models.semantic import SemanticConstraint, SemanticEvidence

logger = logging.getLogger(__name__)

_SEVERITY_RANK = {"block": 0, "warn": 1, "info": 2}


def list_constraints(
    db: Session,
    *,
    target_kind: str | None = None,
    target_id: str | None = None,
    severity: str | None = None,
    include_inactive: bool = False,
) -> list[dict[str, Any]]:
    q = db.query(SemanticConstraint)
    if not include_inactive:
        q = q.filter(SemanticConstraint.status == "active")
    if target_kind:
        q = q.filter(SemanticConstraint.target_kind == target_kind)
    if target_id:
        q = q.filter(SemanticConstraint.target_id == target_id)
    if severity:
        q = q.filter(SemanticConstraint.severity == severity)

    rows = q.all()
    rows.sort(key=lambda c: (_SEVERITY_RANK.get(c.severity, 9), c.priority or 100))
    # 约束总量很小（个位数到几十条），带上证据一起返回，前端一次就能展开看依据
    return [_constraint_dict(db, c, with_evidence=True) for c in rows]


def _constraint_dict(
    db: Session, c: SemanticConstraint, *, with_evidence: bool = True,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": c.id,
        "name": c.name,
        "targetKind": c.target_kind,
        "targetId": c.target_id,
        "constraintType": c.constraint_type,
        "severity": c.severity,
        "description": c.description,
        "remedy": c.remedy,
        "triggerKeywords": c.trigger_keywords or [],
        "scope": c.scope,
        "autoSurface": bool(c.auto_surface),
        # 自动检测：有 detector 说明这条约束能在执行前检查；
        # enforce=True 且 severity=block 时，违反会被真正拦截（不只是提示）。
        "detector": (c.detector_json or {}).get("type"),
        "enforce": bool(c.enforce),
    }
    if with_evidence:
        ids = c.evidence_ids or []
        if ids:
            evs = (
                db.query(SemanticEvidence)
                .filter(SemanticEvidence.id.in_(ids))
                .all()
            )
            by_id = {e.id: e for e in evs}
            out["evidence"] = [
                {
                    "id": eid,
                    "title": by_id[eid].title,
                    "source": by_id[eid].source,
                    "query": by_id[eid].query,
                    "result": by_id[eid].result,
                    "validationMethod": by_id[eid].validation_method,
                }
                for eid in ids
                if eid in by_id
            ]
    return out


def list_evidence(db: Session, *, source: str | None = None) -> list[dict[str, Any]]:
    q = db.query(SemanticEvidence)
    if source:
        q = q.filter(SemanticEvidence.source == source)
    return [
        {
            "id": e.id,
            "title": e.title,
            "source": e.source,
            "query": e.query,
            "result": e.result,
            "validationMethod": e.validation_method,
            "observedAt": e.observed_at.isoformat() if e.observed_at else None,
        }
        for e in q.all()
    ]


def overview(db: Session) -> dict[str, Any]:
    """语义层总览：给前端一屏看清"我们有多少治理内容"。"""
    # 只统计 active：删除是软删（历史记录要留证据），
    # 但总览的数字必须跟着"现有几条生效的约束"走，否则删了也不会减。
    constraints = (
        db.query(SemanticConstraint)
        .filter(SemanticConstraint.status == "active")
        .all()
    )
    by_sev: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for c in constraints:
        by_sev[c.severity] = by_sev.get(c.severity, 0) + 1
        by_type[c.constraint_type] = by_type.get(c.constraint_type, 0) + 1

    from app.models.entity import EntityAttribute, OntologyEntity
    from app.models.relation import EntityRelation

    entities = db.query(OntologyEntity).all()
    attrs = db.query(EntityAttribute).all()
    rels = db.query(EntityRelation).all()

    return {
        "constraints": {
            "total": len(constraints),
            "bySeverity": by_sev,
            "byType": by_type,
        },
        "evidence": {"total": db.query(SemanticEvidence).count()},
        "terms": {
            "entities": len(entities),
            "withAliases": sum(1 for e in entities if e.aliases),
            "attributes": len(attrs),
            "withGrain": sum(1 for a in attrs if a.grain),
            "withAggregation": sum(1 for a in attrs if a.aggregation_semantics),
            "withSourceField": sum(1 for a in attrs if a.source_field),
        },
        "relations": {
            "total": len(rels),
            "bySemanticType": _count_by(rels, "semantic_type"),
        },
    }


def _count_by(rows, field: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        v = getattr(r, field, None) or "unknown"
        out[v] = out.get(v, 0) + 1
    return out


def relevant_constraints(
    db: Session,
    question: str,
    *,
    targets: list[tuple[str, str]] | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """找出与这个问题相关的约束。

    `targets` 是本次查询涉及的结构位置，如 [("cube", "finance_summary"),
    ("entity", "ContractVehicle")]。命中关键词或命中 target 都算相关。
    """
    q = (question or "").lower()
    target_set = {(k, i) for k, i in (targets or [])}

    hits: list[tuple[tuple[int, int], dict[str, Any]]] = []
    for c in db.query(SemanticConstraint).filter(
        SemanticConstraint.status == "active",
        SemanticConstraint.auto_surface.is_(True),
    ).all():
        matched = [
            k for k in (c.trigger_keywords or [])
            if str(k).strip() and str(k).lower() in q
        ]
        target_hit = (c.target_kind, c.target_id) in target_set

        # 挂在"别的 cube"上的约束，对这次查询不可能生效（check_cube_query 只用
        # 被查询的那个 cube 跑检测器），直接排除。
        # 踩过：问 WMS「库存值多少钱」，命中数最多的是库龄/期初那几条 block 级约束
        # —— 因为它们的关键词里也有"库存"，但它们挂在 aging_summary 上，与本次无关。
        cube_targets = {i for k, i in target_set if k == "cube"}
        if (cube_targets and c.target_kind == "cube"
                and c.target_id and c.target_id not in cube_targets):
            continue

        if not matched and not target_hit:
            continue
        # 排序：(1) 是否命中本次查询的 cube → (2) 严重级别 → (3) 关键词命中数。
        #
        # 为什么"目标命中"要排第一：挂在别的 cube 上的约束，对这次查询**永远不会触发**
        # （check_cube_query 只拿被查询的那个 cube 跑检测器）。所以哪怕它是 block 级、
        # 哪怕关键词也命中了（"库存"这个词库龄和 WMS 的约束都有），它也只是噪音。
        # 实测踩过：问 WMS「库存值多少钱」，前三全是库龄快照那几条 block，拒答被挤没了。
        #
        # 没有 targets 的场景（临时分析生成的裸 SQL）target_hit 恒为 False，
        # 退化成按严重级别 + 命中数排，和原来一致。
        rank = (
            # (1) 关键词真的命中最优先。"仅因挂在同一个 cube 上"才带出来的约束，
            #     在有人真问到某个词时不该抢占位置。
            0 if matched else 1,
            # (2) priority 的方向要反过来用：
            #     关键词命中时 → 数字小的优先（拒答设成 10，排最前，因为它意味着"没数"）；
            #     仅 target 命中时 → 数字大的优先（背景说明设成 20，比拒答的 10 更该出现）。
            #     不这么分会出现：问「今天入库了几单」，第一条提示是"不支持库存金额"，
            #     而真正有用的"这批数据是 30 分钟微批"被挤掉。
            int(c.priority if c.priority is not None else 100) if matched
            else -int(c.priority if c.priority is not None else 100),
            # (3) 严重级别
            _SEVERITY_RANK.get(c.severity, 9),
            # (4) 关键词具体程度：命中词总长度越长越具体
            -sum(len(str(k)) for k in matched),
            -len(matched),
        )
        hits.append((rank, {
            "id": c.id,
            "name": c.name,
            "severity": c.severity,
            "constraintType": c.constraint_type,
            "targetKind": c.target_kind,
            "targetId": c.target_id,
            "description": c.description,
            "remedy": c.remedy,
            "matchedKeywords": matched,
            "matchedBy": "target" if target_hit and not matched else "keyword",
        }))

    hits.sort(key=lambda x: x[0])
    result = [h for _, h in hits]

    # 有关键词命中的约束时，丢掉"仅因挂在同一个 cube 上"才带出来的那些。
    #
    # 为什么：问「今天入库了几单」时，WMS 的 13 条拒答因为都挂在 wms_* 上，
    # 会被 target_hit 全部带出来，用户看到一堆"不支持金额/呆滞/VIN"。
    # 只有用户真的问到那个词（金额、呆滞…）时，拒答才该出现。
    #
    # 反过来，一个问题谁都没命中（比如正常问法），就把同 cube 的约束作为
    # 背景信息带出来 —— 这时它们至少能提醒"这批数据是 30 分钟微批、不是实时"。
    if any(h["matchedBy"] == "keyword" for h in result):
        result = [h for h in result if h["matchedBy"] == "keyword"]
    else:
        # 谁都没命中时，同 cube 的约束最多带 2 条。
        # 否则 MOM 那边挂在一个 cube 上的口径约束有七八条，
        # 一个正常问法会被塞满提示，反而看不见最要紧的那条。
        result = result[:2]

    return result[:limit]
