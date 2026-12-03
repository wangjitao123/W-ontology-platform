"""本体自动发现 API：扫表结构 → 推候选 → 采纳进草稿版本。

## 和现有 AI 建模功能的区别

`/ai-builder/extract-ontology` 是**对话式 LLM 建模**：先问业务场景、再问材料，
prompt 里写死了联通领域。它不看数仓里实际有什么表。

这里反过来：**先看数据，再谈本体**。纯元数据推导，不调 LLM，
每一条候选都能说清"根据哪几张表的哪些列推出来的"。

## 采纳不直接写库

采纳 = 生成一份草稿版本，走 ③ 的 diff / 影响面 / 审批 / 回滚。
直接往 `ontology_entities` 插行的话，上面这些保障全都没有。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.discovery import service

router = APIRouter(prefix="/discovery", tags=["discovery"])


class AdoptRequest(BaseModel):
    # 候选 id，形如 ent::material / snap::dwh_ads::xxx / rel::material::plant
    proposal_ids: list[str] = Field(..., min_length=1)
    version_name: str | None = None
    include_snapshots: bool = True


@router.get("/scan")
def scan_tables(
    include_snapshots: bool = Query(True),
    refresh: bool = Query(False, description="忽略缓存重新扫描"),
    connection_id: str | None = Query(None, description="数据源连接 id；不传扫默认 doris-dwh"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """扫描指定连接的表结构并推导对象类型候选。

    不传 connection_id 时扫 doris-dwh（三层：dwd/dws/ads，历史行为）；
    传了则按该连接的 database 当唯一 schema——MOM MySQL 走这里。

    返回三组候选（entities / snapshots / relations），每条带 `reason` 和
    `confidence`，前端按置信度分组展示。

    缓存 2 分钟（按连接分桶）：元数据查询约 1-2 秒，采纳时要按 id 回查。
    """
    try:
        return service.get_proposals(
            db, include_snapshots=include_snapshots, force=refresh,
            connection_id=connection_id,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None


@router.post("/adopt")
def adopt_proposals(req: AdoptRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """把选中的候选写成一份草稿版本。

    返回新版本的 id；之后用 `/ontology-publish/versions/{id}/diff`
    看差异，审批通过才真正创建对象类型。
    """
    try:
        result = service.adopt(
            db,
            req.proposal_ids,
            version_name=req.version_name,
            include_snapshots=req.include_snapshots,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message") or "采纳失败")
    return result


class EntityFromTablesRequest(BaseModel):
    """从手选的表组合成实体（ktx 式：实体由人定义，不猜）。"""

    connection_id: str | None = None
    name: str = Field(..., min_length=1, max_length=80, description="实体英文名，如 ProdOrder")
    name_cn: str = Field("", max_length=80, description="中文名，如 生产工单")
    tables: list[str] = Field(..., min_length=1, description="组成该实体的表名列表")
    key_column: str = Field("", max_length=80, description="主键列（可选，用于对象索引）")
    version_name: str | None = None


@router.get("/tables")
def list_tables(
    connection_id: str | None = Query(None, description="数据源连接 id；不传扫默认 doris-dwh"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """表清单（供人工勾选组合成实体）。

    只返回表名/列数/主键，不返回完整列（314 表 × 23 列会很大）；
    建实体时后端会按表名重新取列。
    """
    from app.services.discovery.profiler import scan

    try:
        tables = scan(db, connection_id=connection_id)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
    return {
        "total": len(tables),
        "tables": [
            {
                "name": t.name,
                "schema": t.schema,
                "columnCount": len(t.columns),
                "primaryKey": [c.name for c in t.columns if c.role == "key"][:3],
            }
            for t in tables
        ],
    }


@router.post("/entity-from-tables")
def entity_from_tables(
    req: EntityFromTablesRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """从手选的表创建实体 → 草稿版本。

    这是「学 ktx」的路径：系统只把表结构摊开，实体（选哪些表、叫什么、主键是谁）
    由人定义，不自动推断。
    """
    try:
        return service.create_entity_from_tables(
            db,
            connection_id=req.connection_id,
            name=req.name,
            name_cn=req.name_cn,
            table_names=req.tables,
            key_column=req.key_column,
            version_name=req.version_name,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from None
