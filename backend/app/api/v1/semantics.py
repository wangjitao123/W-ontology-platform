"""语义层 API —— 约束 / 证据 / 总览。

这三个接口存在的意义：让"我们凭什么认为这个口径是对的"变得可查、可复核。

    GET /semantics/overview      语义层有多少内容（约束数、别名覆盖率、粒度覆盖率）
    GET /semantics/constraints   全部约束（可按 target / severity 过滤）
    GET /semantics/evidence      全部证据（含实际执行的查询和结果）

约束和证据是**只读**的：它们由 seed 脚本维护（见 scripts/seed_semantic_layer.py），
不通过 API 写。这样避免"运行时随手改约束"导致语义漂移——
和指标口径一样，语义变更应该走代码评审。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import semantics_service

router = APIRouter(prefix="/semantics", tags=["semantics"])


@router.get("/overview")
def semantics_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
    """语义层总览：约束、证据、术语（别名/粒度）覆盖率。"""
    return semantics_service.overview(db)


@router.get("/constraints")
def list_constraints(
    target_kind: str | None = Query(None, description="entity / attribute / relation / metric / cube"),
    target_id: str | None = Query(None),
    severity: str | None = Query(None, description="block / warn / info"),
    include_inactive: bool = Query(False),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """业务约束列表，按严重级别 + 优先级排序。"""
    return semantics_service.list_constraints(
        db,
        target_kind=target_kind,
        target_id=target_id,
        severity=severity,
        include_inactive=include_inactive,
    )


@router.get("/evidence")
def list_evidence(
    source: str | None = Query(None, description="doris_query / cube / execution_log / data_profile"),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """证据列表：每条语义结论背后的实际查询和结果。"""
    return semantics_service.list_evidence(db, source=source)


# ─── 约束的增删改（原来只有只读）────────────────────────────────────
# 检测器是 Python 函数，参数形状固定。所以不让人手写 detector_json，
# 而是先取注册表（每种检测器的参数说明），前端按它渲染表单。


class ConstraintRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    severity: str = Field(default="warn", description="block / warn / info")
    constraintType: str = Field(default="quality")
    targetKind: str = Field(default="cube")
    targetId: str | None = None
    description: str = ""
    remedy: str = ""
    triggerKeywords: list[str] | str | None = None
    scope: str = "query"
    priority: int = 100
    autoSurface: bool = True
    status: str = "active"
    enforce: bool = False
    # 检测器：{"type": "...", ...该类型的参数}
    detector: dict[str, Any] | None = None
    evidenceIds: list[str] | None = None
    # 可选：顺手创建一条证据
    evidence: dict[str, Any] | None = None
    # 可选：试跑示例（validate 用）
    test: dict[str, Any] | None = None


@router.get("/detectors")
def list_detectors() -> dict[str, Any]:
    """可用的检测器类型 + 每种类型的参数说明。

    前端据 `params` 动态渲染表单：string_list 渲染成多值输入，
    bool 渲染成开关，required 决定是否必填。
    """
    from app.services import constraint_service

    return constraint_service.list_detectors()


@router.post("/constraints/validate")
def validate_constraint(req: ConstraintRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """校验约束配置；带 `test` 时会用真实检测器试跑一次。

    试跑回答的是最要紧的那个问题：「我填的规则到底拦不拦得住这种查询」。
    示例没触发时会返回 ok=false 并提示"参数可能填错了"。
    """
    from app.services import constraint_service

    try:
        return constraint_service.validate(db, req.model_dump())
    except constraint_service.ConstraintError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/constraints")
def create_constraint(req: ConstraintRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """新建约束。"""
    from app.services import constraint_service

    try:
        return constraint_service.create(db, req.model_dump())
    except constraint_service.ConstraintError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.put("/constraints/{constraint_id}")
def update_constraint(
    constraint_id: str, req: ConstraintRequest, db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services import constraint_service

    try:
        return constraint_service.update(db, constraint_id, req.model_dump())
    except constraint_service.ConstraintError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.delete("/constraints/{constraint_id}")
def delete_constraint(constraint_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """软删除约束（历史记录里引用过这个 id）。"""
    from app.services import constraint_service

    try:
        return constraint_service.remove(db, constraint_id)
    except constraint_service.ConstraintError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/constraints/{constraint_id}/enforce")
def set_constraint_enforce(
    constraint_id: str,
    enforce: bool = Query(..., description="true=开启拦截，false=只提示"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """单独开/关拦截。

    新写的规则建议先 enforce=false 跑一阵，确认不误拦再打开——误拦比漏拦
    更让人失去信任（之前踩过：COUNT(DISTINCT 编码) 被当成"用名称当身份"拦了）。
    """
    from app.services import constraint_service

    try:
        return constraint_service.set_enforce(db, constraint_id, enforce)
    except constraint_service.ConstraintError as e:
        raise HTTPException(e.status, e.to_dict()) from None
