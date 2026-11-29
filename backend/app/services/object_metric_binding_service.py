"""对象 ↔ 指标绑定：让"这个对象的指标"能在平台上配置。

## 这件事为什么关键

`object_metric_bindings` 这张表决定了一件事：**问某个对象时，该去 Cube 查哪些指标、
用什么列过滤**。没有绑定，问数就只能走临时分析（现场生成 SQL），
没有统一口径——两个人问"这个客户的签约额"会得到两个数。

原来这张表**只能靠脚本写**（`scripts/seed_cube_objects.py`），界面上没有任何入口。

## 绑定到底是怎么工作的（校验必须照着这个来）

`object_sets.object_metrics()` 的逻辑：

    props = ObjectIndexService.get_props(对象类型, 对象主键)   ← 取对象实例的属性
    value = props[key_column]                                  ← 用哪个属性当过滤值
    查 Cube: { measures: metric_names,
               filters: [{ member: resolved_filter_member, operator: equals, values: [value] }] }

所以校验必须确认四件事，缺一件绑定就是废的：

    1. object_type_id  是个真实的对象类型
    2. key_column      是**该对象类型的属性**（否则 props 里取不到值，永远报 missing_key）
    3. filter_member   是 **该 cube 的维度**（否则 Cube 报 member 不存在）
    4. metric_names    都是 **该 cube 的度量**（裸名，不带 cube 前缀）

前三条能静态查出来；第四条也能。但**光静态查不够**——值类型不匹配
（比如用字符串属性去过滤时间维度）只有真查一次才暴露。

所以 `validate()` 会挑一个**真实对象实例**，用它真实的属性值跑一次查询。
这也是这个模块唯一能证明"绑定配对了"的方式。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.orm import Session

from app.models.entity import OntologyEntity
from app.models.object_metric_binding import ObjectMetricBinding

logger = logging.getLogger(__name__)


class BindingError(Exception):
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


# ── Cube 元数据 ───────────────────────────────────────────

def _cube_index() -> dict[str, dict[str, set[str]]]:
    """{cube: {dimensions: {...}, measures: {...}}}，名字都去掉 cube 前缀。

    Cube 的 /meta 返回的 member 名是**带前缀**的（`contract_vehicle.province`），
    而绑定里存的是裸名，这里统一成裸名比较，避免两处都写 strip 逻辑。
    """
    from app.services.metrics_cube import CubeClient, CubeError

    try:
        cubes = CubeClient().list_cubes()
    except CubeError as e:
        raise BindingError(
            "指标服务不可用，无法校验绑定",
            detail=f"{e.reason}: {e.message}",
            status=503,
        ) from None

    out: dict[str, dict[str, set[str]]] = {}
    for c in cubes:
        name = c.get("name") or ""
        if not name:
            continue
        dims = set()
        for d in c.get("dimensions") or []:
            dn = str(d.get("name") or "")
            dims.add(dn.split(".", 1)[-1] if dn.startswith(f"{name}.") else dn)
        meas = set()
        for m in c.get("measures") or []:
            mn = str(m.get("name") or "")
            meas.add(mn.split(".", 1)[-1] if mn.startswith(f"{name}.") else mn)
        out[name] = {"dimensions": dims, "measures": meas}
    return out


def _strip(cube: str, member: str) -> str:
    prefix = f"{cube}."
    return member[len(prefix):] if member.startswith(prefix) else member


# ── 列表 ──────────────────────────────────────────────────

def list_bindings(db: Session) -> list[dict[str, Any]]:
    """列出全部绑定，附带"这个绑定现在还成立吗"的健康标记。

    健康检查用静态规则（不跑查询），所以列表页可以一次查完所有绑定。
    """
    cubes = None
    cube_error = None
    try:
        cubes = _cube_index()
    except BindingError as e:
        cube_error = e.message

    out: list[dict[str, Any]] = []
    for b in (
        db.query(ObjectMetricBinding)
        .filter(ObjectMetricBinding.status == "active")
        .order_by(ObjectMetricBinding.object_type_id, ObjectMetricBinding.cube_name)
        .all()
    ):
        entity = db.get(OntologyEntity, b.object_type_id)
        attrs = {a.name for a in entity.attributes} if entity else set()
        member = b.resolved_filter_member()
        problems: list[str] = []

        if entity is None:
            problems.append(f"对象类型 {b.object_type_id} 不存在")
        elif b.key_column not in attrs:
            problems.append(f"对象类型上没有属性 {b.key_column}")

        if cubes is not None:
            info = cubes.get(b.cube_name)
            if info is None:
                problems.append(f"Cube 里没有 {b.cube_name}")
            else:
                if _strip(b.cube_name, member) not in info["dimensions"]:
                    problems.append(f"{b.cube_name} 没有维度 {_strip(b.cube_name, member)}")
                for m in b.metric_names or []:
                    if m not in info["measures"]:
                        problems.append(f"{b.cube_name} 没有指标 {m}")

        out.append({
            "id": b.id,
            "objectTypeId": b.object_type_id,
            "objectTypeDisplay": (entity.name_cn or entity.name) if entity else b.object_type_id,
            "objectKind": ((entity.config_json or {}) if entity else {}).get("object_kind") or "entity",
            "label": b.label,
            "cube": b.cube_name,
            "keyColumn": b.key_column,
            "filterMember": member,
            "metrics": b.metric_names or [],
            "extraFilters": b.extra_filters or [],
            "description": b.description or "",
            "healthy": not problems,
            "problems": problems,
        })

    return out


# ── 校验 ──────────────────────────────────────────────────

def _normalize(payload: dict[str, Any]) -> dict[str, Any]:
    object_type_id = str(payload.get("objectTypeId") or payload.get("object_type_id") or "").strip()
    cube = str(payload.get("cube") or "").strip()
    key_column = str(payload.get("keyColumn") or payload.get("key_column") or "").strip()
    metrics = payload.get("metrics") or payload.get("metricNames") or []
    metrics = [str(m).strip() for m in metrics if str(m).strip()]

    if not object_type_id:
        raise BindingError("缺少 objectTypeId")
    if not cube:
        raise BindingError("缺少 cube")
    if not key_column:
        raise BindingError("缺少 keyColumn（用对象上的哪个属性去过滤）")
    if not metrics:
        raise BindingError("至少要选一个指标")

    filter_member = payload.get("filterMember") or payload.get("filter_member")
    filter_member = str(filter_member).strip() if filter_member else f"{cube}.{key_column}"

    return {
        "objectTypeId": object_type_id,
        "cube": cube,
        "keyColumn": key_column,
        "filterMember": filter_member,
        "metrics": metrics,
        "label": str(payload.get("label") or "").strip(),
        "description": str(payload.get("description") or "").strip() or None,
        "extraFilters": payload.get("extraFilters") or [],
    }


def _static_checks(db: Session, spec: dict[str, Any], cubes: dict[str, dict[str, set[str]]]) -> list[dict]:
    checks: list[dict] = []

    entity = db.get(OntologyEntity, spec["objectTypeId"])
    attr_names = {a.name for a in entity.attributes} if entity else set()
    checks.append({
        "name": "对象类型存在",
        "ok": entity is not None,
        "detail": spec["objectTypeId"] if entity is None else f"{entity.name_cn or entity.name}",
    })

    if entity is not None:
        kind = (entity.config_json or {}).get("object_kind") or "entity"
        checks.append({
            "name": "对象类型可挂指标",
            "ok": kind in ("entity", "snapshot"),
            "detail": (
                f"object_kind={kind}"
                + ("（report 是聚合结果，不适合挂对象指标）" if kind not in ("entity", "snapshot") else "")
            ),
        })
        checks.append({
            "name": f"对象有属性 {spec['keyColumn']}",
            "ok": spec["keyColumn"] in attr_names,
            "detail": (
                f"该类型共 {len(attr_names)} 个属性"
                if spec["keyColumn"] not in attr_names
                else "用作过滤值"
            ),
        })

    info = cubes.get(spec["cube"])
    checks.append({
        "name": f"Cube {spec['cube']} 存在",
        "ok": info is not None,
        "detail": f"Cube 里共 {len(cubes)} 个 cube" if info is None else "",
    })

    if info is not None:
        member = _strip(spec["cube"], spec["filterMember"])
        checks.append({
            "name": f"过滤维度 {member} 存在",
            "ok": member in info["dimensions"],
            "detail": (
                "候选维度：" + ", ".join(sorted(info["dimensions"])[:6])
                if member not in info["dimensions"]
                else ""
            ),
        })
        missing = [m for m in spec["metrics"] if m not in info["measures"]]
        checks.append({
            "name": "指标都存在",
            "ok": not missing,
            "detail": (
                "不存在的指标：" + ", ".join(missing[:5])
                if missing
                else f"共 {len(spec['metrics'])} 个"
            ),
        })

    return checks


def _probe(db: Session, spec: dict[str, Any]) -> dict[str, Any]:
    """拿一个真实对象实例，用它的真实属性值跑一次查询。

    静态检查查不出"值类型不匹配"（比如拿字符串属性过滤时间维度）。
    只有真查一次才知道这个绑定配对了没有。
    """
    from app.services.data_plane.object_index_service import ObjectIndexService
    from app.services.metrics_cube import CubeClient, CubeError

    result: dict[str, Any] = {
        "ok": False,
        "objectKey": None,
        "filterValue": None,
        "data": [],
        "error": None,
    }

    svc = ObjectIndexService(db)
    page = svc.query(spec["objectTypeId"], page=1, page_size=5, include_props=True)
    items = page.get("items") or []
    if not items:
        result["error"] = {
            "reason": "no_instance",
            "message": f"{spec['objectTypeId']} 还没有对象实例，无法试跑。先同步对象索引。",
        }
        return result

    value = None
    chosen = None
    for it in items:
        props = it.get("properties") or {}
        v = props.get(spec["keyColumn"])
        if v not in (None, ""):
            value, chosen = v, it
            break
    if chosen is None:
        result["objectKey"] = items[0].get("objectKey")
        result["error"] = {
            "reason": "missing_key",
            "message": f"抽样 {len(items)} 个实例都没有 {spec['keyColumn']} 属性值",
        }
        return result

    result["objectKey"] = chosen.get("objectKey")
    result["filterValue"] = str(value)

    query = {
        "measures": [f"{spec['cube']}.{m}" for m in spec["metrics"]],
        "filters": [
            {
                "member": spec["filterMember"],
                "operator": "equals",
                "values": [str(value)],
            },
            *(spec["extraFilters"] or []),
        ],
        "limit": 5,
    }
    try:
        resp = CubeClient().load(query)
        result["ok"] = True
        result["data"] = resp.get("data") or []
        if not result["data"]:
            result["error"] = {
                "reason": "empty",
                "message": "查询成功但返回 0 行（可能是这个对象当期没有数据，或过滤值对不上）",
            }
    except CubeError as e:
        result["error"] = {"reason": e.reason, "message": e.message}
    return result


def validate(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    spec = _normalize(payload)
    cubes = _cube_index()
    checks = _static_checks(db, spec, cubes)
    static_ok = all(c["ok"] for c in checks)

    probe = None
    if static_ok:
        probe = _probe(db, spec)

    errors = [c for c in checks if not c["ok"]]
    ok = static_ok and bool(probe and probe["ok"])
    return {
        "ok": ok,
        "spec": spec,
        "checks": checks,
        "probe": probe,
        "message": (
            "校验通过" if ok
            else ("静态检查未通过：" + "; ".join(c["name"] for c in errors) if errors
                  else "试跑未通过")
        ),
    }


# ── 增删改 ────────────────────────────────────────────────

def _must_binding(db: Session, binding_id: str) -> ObjectMetricBinding:
    b = db.get(ObjectMetricBinding, binding_id)
    if b is None or b.status != "active":
        raise BindingError("绑定不存在", status=404)
    return b


def create(db: Session, payload: dict[str, Any]) -> dict[str, Any]:
    spec = _normalize(payload)

    dup = (
        db.query(ObjectMetricBinding)
        .filter(
            ObjectMetricBinding.object_type_id == spec["objectTypeId"],
            ObjectMetricBinding.cube_name == spec["cube"],
            ObjectMetricBinding.key_column == spec["keyColumn"],
            ObjectMetricBinding.status == "active",
        )
        .first()
    )
    if dup is not None:
        raise BindingError(
            "已存在相同绑定",
            detail=f"{spec['objectTypeId']} + {spec['cube']} + {spec['keyColumn']} "
                   f"（id={dup.id}），请直接编辑它",
        )

    b = ObjectMetricBinding(
        object_type_id=spec["objectTypeId"],
        label=spec["label"] or f"{spec['cube']} / {spec['keyColumn']}",
        cube_name=spec["cube"],
        key_column=spec["keyColumn"],
        filter_member=spec["filterMember"],
        metric_names=spec["metrics"],
        extra_filters=spec["extraFilters"],
        description=spec["description"],
        status="active",
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    return {"ok": True, "id": b.id, "message": "绑定已创建"}


def update(db: Session, binding_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    b = _must_binding(db, binding_id)
    spec = _normalize({**payload, "objectTypeId": payload.get("objectTypeId") or b.object_type_id})

    b.object_type_id = spec["objectTypeId"]
    b.label = spec["label"] or b.label
    b.cube_name = spec["cube"]
    b.key_column = spec["keyColumn"]
    b.filter_member = spec["filterMember"]
    b.metric_names = spec["metrics"]
    b.extra_filters = spec["extraFilters"]
    b.description = spec["description"]
    db.commit()
    return {"ok": True, "id": b.id, "message": "绑定已更新"}


def remove(db: Session, binding_id: str) -> dict[str, Any]:
    b = _must_binding(db, binding_id)
    # 软删除：版本影响面、字段血缘都会读这张表，硬删会让历史记录失去依据
    b.status = "deleted"
    db.commit()
    return {"ok": True, "id": b.id, "message": "绑定已删除"}


def probe_existing(db: Session, binding_id: str, object_key: str | None = None) -> dict[str, Any]:
    """按已有绑定试跑一次（前端"测一下"按钮）。"""
    b = _must_binding(db, binding_id)
    spec = {
        "objectTypeId": b.object_type_id,
        "cube": b.cube_name,
        "keyColumn": b.key_column,
        "filterMember": b.resolved_filter_member(),
        "metrics": b.metric_names or [],
        "extraFilters": b.extra_filters or [],
    }
    if object_key:
        from app.services.data_plane.object_index_service import ObjectIndexService
        from app.services.metrics_cube import CubeClient, CubeError

        props = ObjectIndexService(db).get_props(b.object_type_id, object_key)
        if props is None:
            raise BindingError(f"对象实例不存在: {b.object_type_id}:{object_key}", status=404)
        value = props.get(b.key_column)
        try:
            return {
                "ok": True,
                "objectKey": object_key,
                "filterValue": None if value is None else str(value),
                "query": {
                    "measures": [f"{b.cube_name}.{m}" for m in (b.metric_names or [])],
                    "filters": [{
                        "member": spec["filterMember"],
                        "operator": "equals",
                        "values": [str(value)],
                    }, *(b.extra_filters or [])],
                },
                "data": CubeClient().load({
                    "measures": [f"{b.cube_name}.{m}" for m in (b.metric_names or [])],
                    "filters": [{
                        "member": spec["filterMember"],
                        "operator": "equals",
                        "values": [str(value)],
                    }, *(b.extra_filters or [])],
                    "limit": 10,
                }).get("data") or [],
            }
        except CubeError as e:
            return {"ok": False, "error": {"reason": e.reason, "message": e.message}}
    return _probe(db, spec)


def _theoretical_metrics(obj_type: str, cube: str, key_col: str) -> list[str]:
    return []
