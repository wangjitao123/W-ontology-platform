"""指标层 API —— 把 Cube 的指标能力暴露给元枢前端/Agent。

分工：
    元枢 管"对象是谁、和谁有关系、能对它做什么"
    Cube 管"指标口径、维度、聚合、预聚合"

这里只做**转发与目录**，不重新定义任何口径 —— 口径的单一真相始终在 Cube 的
模型 YAML 里。元枢若也定义一份，两边必然漂移。

目录接口带 60 秒缓存：/meta 有 300KB+，不该每次点击都拉一遍。
"""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.database import get_db
from app.services.metrics_cube import CubeClient, CubeError

router = APIRouter(prefix="/metrics", tags=["metrics"])

_CATALOG_TTL_SECONDS = 60.0
_catalog_cache: tuple[float, list[dict[str, Any]]] | None = None


class MetricQueryRequest(BaseModel):
    # Cube 原生 query：{"measures": [...], "dimensions": [...], "filters": [...],
    #                   "timeDimensions": [...], "limit": n}
    query: dict[str, Any] = Field(default_factory=dict)


def _wrap(exc: CubeError) -> HTTPException:
    """把 Cube 错误转成结构化 HTTP 错误，保留原因码供前端区分。"""
    status = {
        "not_configured": 503,
        "unreachable": 503,
        "unauthorized": 502,
        "server_error": 502,
        "bad_response": 502,
        "query_failed": 502,
        "query_timeout": 504,
    }.get(exc.reason, 502)
    return HTTPException(status, {"reason": exc.reason, "message": exc.message})


def _catalog() -> list[dict[str, Any]]:
    global _catalog_cache
    now = time.monotonic()
    if _catalog_cache is not None and now - _catalog_cache[0] < _CATALOG_TTL_SECONDS:
        return _catalog_cache[1]
    cubes = CubeClient().list_cubes()
    _catalog_cache = (now, cubes)
    return cubes


@router.get("/health")
def metrics_health() -> dict[str, Any]:
    """探测 Cube 是否可达、模型是否编译通过。"""
    try:
        cubes = CubeClient().list_cubes()
    except CubeError as e:
        return {"ok": False, "reason": e.reason, "message": e.message}
    return {
        "ok": True,
        "cubeCount": len(cubes),
        "measureCount": sum(len(c["measures"]) for c in cubes),
        "dimensionCount": sum(len(c["dimensions"]) for c in cubes),
    }


@router.get("/catalog")
def metrics_catalog() -> dict[str, Any]:
    """全部 cube 及其指标/维度（不含自动生成的数据集视图）。"""
    try:
        cubes = _catalog()
    except CubeError as e:
        raise _wrap(e) from None
    return {
        "cubeCount": len(cubes),
        "measureCount": sum(len(c["measures"]) for c in cubes),
        "dimensionCount": sum(len(c["dimensions"]) for c in cubes),
        "cubes": cubes,
    }


@router.get("/catalog/{cube_name}")
def metrics_cube_detail(cube_name: str) -> dict[str, Any]:
    """单个 cube 的指标与维度。"""
    try:
        cubes = _catalog()
    except CubeError as e:
        raise _wrap(e) from None
    for c in cubes:
        if c["name"] == cube_name:
            return c
    raise HTTPException(404, f"cube 不存在: {cube_name}")


@router.post("/query")
def metrics_query(body: MetricQueryRequest) -> dict[str, Any]:
    """转发一次 Cube 查询。

    body.query 用 Cube 原生语法，例如：
        {"measures": ["finance_summary.total_assets"],
         "dimensions": ["finance_summary.month"],
         "limit": 12}

    数据源不可达时会返回 502 + reason=query_failed，并带上 Cube 原始错误，
    不会返回空结果假装成功。
    """
    if not body.query.get("measures"):
        raise HTTPException(400, {"reason": "missing_measures", "message": "query.measures 不能为空"})
    try:
        result = CubeClient().load(body.query)
    except CubeError as e:
        raise _wrap(e) from None
    return {
        "data": result.get("data") or [],
        "annotation": result.get("annotation") or {},
        "rowCount": len(result.get("data") or []),
    }


@router.get("/object-bindings")
def object_metric_bindings(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """哪些对象类型配了指标绑定。

    前端用它做两件事：给对象类型列表打标（有/无指标），
    以及默认选中"确实有指标"的那个类型，避免一进来就是空的。
    """
    from app.models.entity import OntologyEntity
    from app.models.object_metric_binding import ObjectMetricBinding

    rows = (
        db.query(ObjectMetricBinding)
        .filter(ObjectMetricBinding.status == "active")
        .all()
    )
    out: list[dict[str, Any]] = []
    for b in rows:
        entity = db.get(OntologyEntity, b.object_type_id)
        kind = ((entity.config_json or {}) if entity else {}).get("object_kind") or "entity"
        out.append({
            "objectTypeId": b.object_type_id,
            "objectTypeDisplay": entity.name_cn if entity else b.object_type_id,
            # 指标绑定只该挂在 entity/snapshot 上。report 是聚合结果，
            # "这个对象的指标"对它没有意义，所以显式给前端一个开关。
            "objectKind": kind,
            "bindingsAllowed": kind in ("entity", "snapshot"),
            "label": b.label,
            "cube": b.cube_name,
            "keyColumn": b.key_column,
            "filterMember": b.resolved_filter_member(),
            "metrics": b.metric_names or [],
        })
    return out


@router.post("/object-filters/sync")
def sync_object_filters(
    dry_run: bool = True,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """把 Cube 模型里的 WHERE 同步到对象类型的 ``filter_expr``。

    为什么需要：cube 的 SQL 带过滤（如 ``WHERE sign_state = 4``），对象集合也必须
    收窄到同一口径，否则"对象存在但指标查出 0"。手写一次会漂，所以做成可重复执行。

    默认 ``dry_run=true``，只报告会改什么。确认后传 ``dry_run=false`` 落库。
    标了 ``filter_expr_manual`` 的对象不会被覆盖。
    """
    from pathlib import Path as _Path

    from app.config import settings as _settings
    from app.services.cube_filter_sync import sync as _sync

    model_dir = _Path(_settings.CUBE_MODEL_DIR or "")
    if not model_dir.is_dir():
        raise HTTPException(
            400,
            {
                "reason": "model_dir_missing",
                "message": f"Cube 模型目录不存在: {model_dir}",
            },
        )
    report = _sync(db, model_dir, dry_run=dry_run)
    return report.to_dict()


@router.get("/refresh")
def metrics_refresh() -> dict[str, Any]:
    """清空目录缓存（Cube 模型更新后调用）。"""
    global _catalog_cache
    _catalog_cache = None
    return {"ok": True}


# ─── 指标定义（在平台上新建指标）────────────────────────────────────
# 口径的唯一真相始终在 Cube 的 YAML 里。这里只是把"写 YAML"这件事做成接口：
# 校验 → 写文件 → 等 Cube 热重载 → 真跑一条查询 → 失败自动回滚。

class MetricDefinitionRequest(BaseModel):
    cube: str = Field(..., description="cube 名，小写字母开头")
    measure: str = Field(..., description="指标名，小写字母开头")
    title: str | None = None
    type: str = Field(default="sum", description="sum/count/avg/min/max/number/...")
    sql: str = Field(..., description="度量表达式，例如 total_stock_value 或 SUM(...)/COUNT(*)")
    description: str | None = None
    meta: dict[str, Any] | None = None
    # 仅"新建 cube"时需要
    cubeSql: str | None = Field(default=None, description="新 cube 的源表 SELECT")
    cubeTitle: str | None = None
    dimensions: list[dict[str, Any]] | None = None


@router.get("/definitions")
def list_metric_definitions(db: Session = Depends(get_db)) -> dict[str, Any]:
    """列出所有 cube 与指标，标注来源文件、是否生成产物、是否平台创建。

    用途：知道"哪些能安全改"。生成产物（build_cube_model.py 的产出）
    重新生成会覆盖平台写入的内容，接口会返回 generated=true 提示。
    """
    from app.services import metric_definition_service as svc

    try:
        return svc.list_definitions(db)
    except svc.MetricDefinitionError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/definitions/validate")
def validate_metric_definition(req: MetricDefinitionRequest) -> dict[str, Any]:
    """校验指标定义：写临时文件 → 等 Cube 编译 → 真跑一条查询 → 无论成败都还原。

    为什么必须真跑查询：Cube 编译阶段**不校验列名**。写一个引用不存在列的
    cube，/meta 照样返回它，只有 /load 才报 Unknown column。
    """
    from app.services import metric_definition_service as svc

    try:
        return svc.validate(req.model_dump())
    except svc.MetricDefinitionError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/definitions")
def create_metric_definition(
    req: MetricDefinitionRequest,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    """保存指标定义（新建 cube 或往现有 cube 追加 measure）。"""
    from app.services import metric_definition_service as svc

    try:
        return svc.save(db, req.model_dump(), created_by=getattr(user, "id", None))
    except svc.MetricDefinitionError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.delete("/definitions/{cube}/{measure}")
def delete_metric_definition(
    cube: str,
    measure: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """删除**平台创建**的指标。人手写的指标不允许从这里删。"""
    from app.services import metric_definition_service as svc

    try:
        return svc.delete(db, cube, measure)
    except svc.MetricDefinitionError as e:
        raise HTTPException(e.status, e.to_dict()) from None


# ─── 对象 ↔ 指标绑定（管理）────────────────────────────────────────
# 这张表决定"问某个对象时该查哪些指标、用什么列过滤"。
# 没有绑定，问数就只剩临时分析（无统一口径），所以必须能在平台上配。

class ObjectMetricBindingRequest(BaseModel):
    objectTypeId: str = Field(..., description="对象类型 id，如 ContractVehicle")
    cube: str = Field(..., description="Cube 的 cube 名")
    keyColumn: str = Field(..., description="用对象上的哪个属性值去过滤，如 contract_code")
    metrics: list[str] = Field(..., min_length=1, description="cube 的度量名（裸名，不带前缀）")
    label: str | None = None
    description: str | None = None
    filterMember: str | None = Field(
        default=None,
        description="cube 的过滤维度，默认 cube.keyColumn",
    )
    extraFilters: list[dict[str, Any]] | None = None


@router.get("/object-bindings/manage")
def manage_object_bindings(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """列出全部绑定 + 健康标记（静态检查，不跑 Cube 查询）。

    和 `/object-bindings` 的区别：那个是给"对象详情页"用的聚合视图，
    这个是给管理页用的完整记录（带 id、健康状态、问题清单）。
    """
    from app.services import object_metric_binding_service as svc

    try:
        return svc.list_bindings(db)
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/object-bindings/validate")
def validate_object_binding(
    req: ObjectMetricBindingRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """校验绑定：静态检查四项 + 拿真实对象实例真跑一次查询。

    静态检查查不出"值类型不匹配"（例如用字符串属性过滤时间维度），
    所以必须真跑。见 object_metric_binding_service 的模块注释。
    """
    from app.services import object_metric_binding_service as svc

    try:
        return svc.validate(db, req.model_dump())
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/object-bindings")
def create_object_binding(
    req: ObjectMetricBindingRequest,
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    """创建绑定。"""
    from app.services import object_metric_binding_service as svc

    try:
        return svc.create(db, req.model_dump())
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.put("/object-bindings/{binding_id}")
def update_object_binding(
    binding_id: str,
    req: ObjectMetricBindingRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services import object_metric_binding_service as svc

    try:
        return svc.update(db, binding_id, req.model_dump())
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.delete("/object-bindings/{binding_id}")
def delete_object_binding(
    binding_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services import object_metric_binding_service as svc

    try:
        return svc.remove(db, binding_id)
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None


@router.post("/object-bindings/{binding_id}/probe")
def probe_object_binding(
    binding_id: str,
    object_key: str | None = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """按已有绑定试跑一次；不传 object_key 就自动挑一个真实实例。"""
    from app.services import object_metric_binding_service as svc

    try:
        return svc.probe_existing(db, binding_id, object_key)
    except svc.BindingError as e:
        raise HTTPException(e.status, e.to_dict()) from None
