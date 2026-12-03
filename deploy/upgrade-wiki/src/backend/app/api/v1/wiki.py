"""wiki 口径知识库 API —— MCP（MOM/WMS 问数）和前端消费。

设计对齐 ktx 的 wiki 工具：
    GET /api/v1/wiki/search?q=...&limit=5   检索（返回摘要 + 分数）
    GET /api/v1/wiki/read?key=...           读全文
    GET /api/v1/wiki/by_metric?metric=P03   按指标取口径（MCP 自动挂载用）
    GET /api/v1/wiki/list                   列出全部
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.services import wiki_service

router = APIRouter(prefix="/wiki", tags=["wiki"])


@router.get("/search")
def wiki_search(
    q: str = Query(..., min_length=1, max_length=200, description="自然语言检索词"),
    limit: int = Query(5, ge=1, le=50),
) -> dict[str, Any]:
    """检索口径条目，返回摘要列表（不含正文）。"""
    results = wiki_service.search(q, limit=limit)
    return {"query": q, "total": len(results), "results": results}


@router.get("/read")
def wiki_read(key: str = Query(..., min_length=1, max_length=200)) -> dict[str, Any]:
    """按 key（文件名或 frontmatter id）读完整条目。"""
    page = wiki_service.read(key)
    if page is None:
        return {"found": False, "key": key}
    return {"found": True, **page}


@router.get("/by_metric")
def wiki_by_metric(
    metric: str = Query(..., min_length=1, description="指标编号，如 P03；多个用逗号"),
    usage_mode: str | None = Query(None, description="只取某个 usage_mode（always/auto/never）"),
) -> dict[str, Any]:
    """按指标编号取适用口径。MCP 用它做自动挂载。"""
    metric_ids = [m.strip().upper() for m in metric.split(",") if m.strip()]
    items = wiki_service.by_metrics(metric_ids, usage_mode=usage_mode)
    return {"metrics": metric_ids, "total": len(items), "items": items}


@router.get("/list")
def wiki_list() -> dict[str, Any]:
    """列出全部口径条目（摘要）。"""
    items = wiki_service.list_pages()
    return {"total": len(items), "items": items}
