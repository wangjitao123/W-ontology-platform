"""wiki 口径知识库 API —— MCP（MOM/WMS 问数）和前端消费。

只读接口（MCP 和页面都用）：
    GET /api/v1/wiki/search?q=...&limit=5   检索（返回摘要 + 分数）
    GET /api/v1/wiki/read?key=...           读全文
    GET /api/v1/wiki/by_metric?metric=P03   按指标取口径（MCP 自动挂载用）
    GET /api/v1/wiki/list                   列出全部

写接口（页面管理用，需登录）：
    POST   /api/v1/wiki/write               新建/更新
    DELETE /api/v1/wiki/{key}               删除
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.deps import require_user
from app.services import wiki_service

router = APIRouter(prefix="/wiki", tags=["wiki"])


class WikiWriteRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=200, description="文件名（不含 .md）")
    summary: str = Field(..., min_length=1, max_length=500, description="一句话摘要（必填）")
    title: str = Field(default="", max_length=200)
    content: str = Field(default="", max_length=20000, description="正文（markdown）")
    tags: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list, description="适用指标编号，如 P03")
    sl_refs: list[str] = Field(default_factory=list, description="对应 cube 名，如 mom_plan")
    severity: str = Field(default="info", pattern="^(block|warn|info)$")
    usage_mode: str = Field(default="always", pattern="^(always|auto|never)$")
    source: str = Field(default="", max_length=500)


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
    """列出全部口径条目（摘要 + 正文）。"""
    items = wiki_service.list_pages()
    return {"total": len(items), "items": items}


@router.post("/write")
def wiki_write(body: WikiWriteRequest, _user: Any = Depends(require_user)) -> dict[str, Any]:
    """新建或更新一条口径（按 key 定位文件）。"""
    try:
        page = wiki_service.write_page(
            body.key,
            {
                "title": body.title or body.key,
                "summary": body.summary,
                "tags": body.tags,
                "metrics": body.metrics,
                "sl_refs": body.sl_refs,
                "severity": body.severity,
                "usage_mode": body.usage_mode,
                "source": body.source,
            },
            body.content,
        )
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "page": page}


@router.delete("/{key}")
def wiki_delete(key: str, _user: Any = Depends(require_user)) -> dict[str, Any]:
    """删除一条口径。"""
    if not wiki_service.delete_page(key):
        raise HTTPException(status_code=404, detail=f"未找到口径条目 {key!r}")
    return {"ok": True, "key": key}
