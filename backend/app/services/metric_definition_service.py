"""在平台上新建指标：写 Cube 的 YAML 模型文件。

## 为什么是"写文件"而不是"存数据库"

Cube 的模型是 **YAML 文件**，启动时编译进内存。要让一个新指标能被查询，
只有两条路：

    A. 平台把 YAML 写对 → Cube 热重载 → 指标生效        ← 本项目采用
    B. 平台自己存一份指标定义，查询时翻译成 SQL

B 的问题在于**口径会有两份**：Cube 一份、平台一份，必然漂移。你改了 Cube 的
cube，平台那份不知道；于是两个人问同一个问题会得到两个数——这正是语义层要
消灭的东西。所以口径的唯一真相必须留在 Cube 的 YAML 里。

## 三个关键设计

### 1. 绝不改生成产物里的东西（但允许追加）

现有 6 个 yml 的文件头都写着：

    本文件由 build_cube_model.py 从 xxx_semantic.yaml 自动生成
    不要手改 —— 改 xxx_semantic.yaml 然后重跑生成脚本

也就是说往这些文件里写，**重新生成时会被覆盖掉**。所以：

    · 平台新建的 cube → 写进**独立的平台自有文件**，永不与生成物冲突
    · 往生成物里加 measure → 允许，但响应里必须带 `warning`，
      并且把内容记进 `metric_definitions` 表，生成物被重新生成后可以按记录**重新施加**

### 2. 写完必须"真跑一条查询"再算成功

实测：Cube **编译阶段不校验列名**。写了一个引用不存在列的 cube，
`/meta` 照样返回它，只有真正 `/load` 查询时才报
`Unknown column 'x' in 'table list'`。

所以校验流程是：

    备份 → 写文件 → 等 Cube 重载 → 打一条 limit=1 的 probe 查询
      ├─ 查询成功 → 保留改动
      └─ 查询失败 → 立刻从备份还原，把 Cube 的原始报错返回

### 3. 文本插入，不做 YAML 往返

`yaml.safe_load` + `yaml.dump` 会**丢掉所有注释和字段顺序**。
现有文件里有大量 PRD 标注、口径说明、我加的日期过滤注释，不能毁。

所以改动是**按缩进把文本插进 measures 块**，然后：
    重新 `yaml.safe_load` → 断言"能解析 + 新指标在 + 原有指标一个不少"
不满足就从备份还原。这样既能保住注释，又能保证结构没写坏。
"""
from __future__ import annotations

import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from app.config import settings
from app.models.metric_definition import MetricDefinition

logger = logging.getLogger(__name__)

# Cube 支持的度量类型
ALLOWED_TYPES = {"sum", "count", "countDistinct", "countDistinctApprox", "avg", "min", "max", "number"}

IDENT_RE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
PLATFORM_MARKER = "# 该 cube 由元枢平台创建，不参与 build_cube_model.py 的生成"


class MetricDefinitionError(Exception):
    """指标定义操作失败（带用户可读原因）。"""

    def __init__(self, message: str, *, detail: str | None = None, status: int = 400) -> None:
        self.message = message
        self.detail = detail
        self.status = status
        super().__init__(message)

    def to_dict(self) -> dict[str, Any]:
        out = {"ok": False, "message": self.message}
        if self.detail:
            out["detail"] = self.detail
        return out


# ── 文件与目录 ────────────────────────────────────────────

def model_dir() -> Path:
    d = Path(settings.CUBE_MODEL_DIR or "")
    if not d.is_dir():
        raise MetricDefinitionError(
            "Cube 模型目录不存在，无法新建指标",
            detail=f"CUBE_MODEL_DIR={settings.CUBE_MODEL_DIR}",
            status=503,
        )
    return d


def _is_generated(text: str) -> bool:
    """判断这个文件是不是 build_cube_model.py 的生成产物。

    注意顺序：**先看平台标记**。平台自有文件的注释里也会提到
    "不参与 build_cube_model.py 的生成"，只按关键字判断会把它误判成生成物。
    """
    head = "\n".join(text.splitlines()[:3])
    if PLATFORM_MARKER in head:
        return False
    return "自动生成" in head and "不要手改" in head


def _read_all() -> dict[str, dict[str, Any]]:
    """{cube_name: {file, text, spec, generated}}"""
    out: dict[str, dict[str, Any]] = {}
    for path in sorted(model_dir().glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        try:
            doc = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            logger.warning("跳过无法解析的模型文件 %s: %s", path.name, e)
            continue
        for cube in doc.get("cubes") or []:
            name = cube.get("name")
            if not name:
                continue
            out[name] = {
                "file": path.name,
                "path": path,
                "text": text,
                "spec": cube,
                "generated": _is_generated(text),
            }
    return out


# ── 列表 ──────────────────────────────────────────────────

def list_definitions(db: Session | None = None) -> dict[str, Any]:
    """列出所有 cube 及其度量，标注来源文件与是否生成产物。"""
    cubes = _read_all()
    platform = {}
    if db is not None:
        for row in db.query(MetricDefinition).filter(MetricDefinition.status == "active").all():
            platform[(row.cube_name, row.measure_name)] = row

    items = []
    for name, info in sorted(cubes.items()):
        spec = info["spec"]
        measures = []
        for m in spec.get("measures") or []:
            mname = m.get("name")
            row = platform.get((name, mname))
            measures.append({
                "name": mname,
                "title": m.get("title") or "",
                "type": m.get("type") or "",
                "sql": m.get("sql") if isinstance(m.get("sql"), str) else "",
                "description": (m.get("description") or "")[:200],
                "createdByPlatform": row is not None,
            })
        items.append({
            "cube": name,
            "title": spec.get("title") or "",
            "fileName": info["file"],
            "generated": info["generated"],
            "measureCount": len(measures),
            "measures": measures,
            "dimensions": [
                {"name": d.get("name"), "title": d.get("title") or "", "type": d.get("type") or ""}
                for d in spec.get("dimensions") or []
            ],
        })
    return {
        "modelDir": str(model_dir()),
        "cubeCount": len(items),
        "measureCount": sum(c["measureCount"] for c in items),
        "cubes": items,
    }


# ── 生成 YAML 片段 ────────────────────────────────────────

def _validate_payload(payload: dict[str, Any]) -> dict[str, Any]:
    cube = str(payload.get("cube") or "").strip()
    measure = str(payload.get("measure") or payload.get("name") or "").strip()
    if not IDENT_RE.match(cube):
        raise MetricDefinitionError(
            "cube 名称不合法",
            detail="只能用小写字母开头、字母数字下划线，最长 63 字符",
        )
    if not IDENT_RE.match(measure):
        raise MetricDefinitionError(
            "measure 名称不合法",
            detail="只能用小写字母开头、字母数字下划线，最长 63 字符",
        )
    mtype = str(payload.get("type") or "sum")
    if mtype not in ALLOWED_TYPES:
        raise MetricDefinitionError(
            f"不支持的度量类型 {mtype}",
            detail="可选：" + ", ".join(sorted(ALLOWED_TYPES)),
        )
    sql_expr = str(payload.get("sql") or "").strip()
    if not sql_expr:
        raise MetricDefinitionError("缺少度量表达式 sql")
    return {
        "cube": cube,
        "measure": measure,
        "title": str(payload.get("title") or measure),
        "type": mtype,
        "sql": sql_expr,
        "description": str(payload.get("description") or ""),
        "meta": payload.get("meta") or {},
    }


def _yaml_scalar(v: Any) -> str:
    s = str(v)
    if any(ch in s for ch in (":", "#", "'", '"', "\n", "{", "}", "[", "]")):
        return "'" + s.replace("'", "''") + "'"
    return s


def _measure_block(spec: dict[str, Any], indent: str = "  ") -> list[str]:
    """生成一个 measure 的 YAML 行（不含 cube 层级缩进）。"""
    lines = [f"{indent}- name: {spec['measure']}"]
    lines.append(f"{indent}  title: {_yaml_scalar(spec['title'])}")
    lines.append(f"{indent}  sql: {_yaml_scalar(spec['sql'])}")
    lines.append(f"{indent}  type: {spec['type']}")
    if spec["description"]:
        lines.append(f"{indent}  description: {_yaml_scalar(spec['description'])}")
    meta = spec.get("meta") or {}
    if meta:
        lines.append(f"{indent}  meta:")
        for k, v in meta.items():
            if isinstance(v, list):
                lines.append(f"{indent}    {k}:")
                for item in v:
                    lines.append(f"{indent}    - {_yaml_scalar(item)}")
            else:
                lines.append(f"{indent}    {k}: {_yaml_scalar(v)}")
    return lines


def _new_cube_file(spec: dict[str, Any], payload: dict[str, Any]) -> str:
    """生成一个完整的、平台自有的 cube 文件内容。"""
    cube_sql = str(payload.get("cubeSql") or "").strip()
    if not cube_sql:
        raise MetricDefinitionError(
            "新建 cube 需要提供 cubeSql（源表的 SELECT 语句）",
            detail="例如：SELECT * FROM mom.work_order",
        )
    dims = payload.get("dimensions") or []
    lines = [
        PLATFORM_MARKER,
        f"# 创建时间：{datetime.utcnow().isoformat(timespec='seconds')}Z",
        "# 需要修改口径时直接改本文件，或用平台接口重新提交",
        "",
        "cubes:",
        f"- name: {spec['cube']}",
        f"  title: {_yaml_scalar(payload.get('cubeTitle') or spec['cube'])}",
        f"  sql: {_yaml_scalar(cube_sql)}",
    ]
    if dims:
        lines.append("  dimensions:")
        for d in dims:
            dname = d.get("name")
            if not IDENT_RE.match(str(dname or "")):
                raise MetricDefinitionError(f"维度名不合法: {dname}")
            lines.append(f"  - name: {dname}")
            lines.append(f"    title: {_yaml_scalar(d.get('title') or dname)}")
            lines.append(f"    sql: {_yaml_scalar(d.get('sql') or dname)}")
            lines.append(f"    type: {_yaml_scalar(d.get('type') or 'string')}")
    else:
        lines.append("  dimensions: []")
    lines.append("  measures:")
    lines.append("")
    # 先把 measure 块占位（后面统一插）
    head = lines[:-1]  # 去掉空行
    head.append("__MEASURES__")
    return "\n".join(head) + "\n"


def _insert_measure_into_cube_text(
    text: str, cube: str, spec: dict[str, Any],
) -> str:
    """把 measure 文本插进指定 cube 的 measures 块，保留所有注释与顺序。

    步骤：
      1. 定位 `- name: <cube>` 这一行
      2. 找该 cube 块的结束（下一个 `- name:` 在行首，或文件结束）
      3. 在块内找 `  measures:` 行
         · 有 → 紧跟其后插入
         · 没有 → 在块末尾补一个 `  measures:` 块
    """
    lines = text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^-\s*name:\s*{re.escape(cube)}\s*$", line):
            start = i
            break
    if start is None:
        raise MetricDefinitionError(f"文件里找不到 cube {cube}")

    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^-\s*name:\s*\S+", lines[j]):
            end = j
            break

    block = lines[start:end]
    measure_lines = _measure_block(spec)

    measures_idx = None
    for k, line in enumerate(block):
        if re.match(r"^\s{2}measures:\s*$", line):
            measures_idx = k
            break

    if measures_idx is not None:
        # 追加到 measures 列表**末尾**，而不是紧跟 `measures:` 之后。
        # 插在最前面会打乱原有顺序（新指标跑到最上），看起来像覆盖了第一项。
        starts = [
            k for k, line in enumerate(block)
            if re.match(r"^\s{2}-\s*name:\s*\S+", line)
        ]
        if starts:
            insert_at = len(block)
            for j in range(starts[-1] + 1, len(block)):
                if re.match(r"^\s{2}-\s*name:\s*\S+", block[j]):
                    insert_at = j
                    break
        else:
            insert_at = measures_idx + 1
        new_block = block[:insert_at] + measure_lines + block[insert_at:]
    else:
        # 没有 measures 块：插到块末尾（去掉尾部空行）
        tail = len(block)
        while tail > 0 and not block[tail - 1].strip():
            tail -= 1
        new_block = block[:tail] + ["  measures:"] + measure_lines + block[tail:]

    return "\n".join(lines[:start] + new_block + lines[end:]) + "\n"


def _verify_text(text: str, cube: str, measure: str, prev_names: set[str]) -> None:
    """断言：能解析、新指标在、原有指标一个不少。"""
    try:
        doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise MetricDefinitionError("写出的 YAML 无法解析，已回滚", detail=str(e)) from None
    target = next((c for c in doc.get("cubes") or [] if c.get("name") == cube), None)
    if target is None:
        raise MetricDefinitionError(f"写出的 YAML 里没有 cube {cube}，已回滚")
    names = {m.get("name") for m in target.get("measures") or []}
    if measure not in names:
        raise MetricDefinitionError(f"新指标 {measure} 没写进去，已回滚")
    lost = prev_names - names
    if lost:
        raise MetricDefinitionError(
            "检测到原有指标丢失，已回滚", detail=f"丢失: {sorted(lost)[:5]}"
        )


# ── 与 Cube 交互：等重载 + probe ──────────────────────────

def _wait_for_measure(cube: str, measure: str, timeout: float = 20.0) -> bool:
    """等 Cube 把这个指标编译出来（dev mode 下改文件会自动重载）。"""
    from app.services.metrics_cube import CubeClient, CubeError

    client = CubeClient()
    deadline = time.time() + timeout
    qualified = f"{cube}.{measure}"
    while time.time() < deadline:
        try:
            for c in client.list_cubes():
                if c.get("name") != cube:
                    continue
                # 注意：CubeClient.list_cubes() 返回的指标名是**带 cube 前缀**的
                # （"cube.measure"），不是裸名。拿裸名比较会永远不相等，
                # 表现为"20 秒内没编译出来"，而其实 Cube 1 秒就好了。
                for m in c.get("measures") or []:
                    name = m.get("name") or ""
                    if name == qualified or name == measure or name.endswith(f".{measure}"):
                        return True
        except CubeError:
            pass
        time.sleep(1.0)
    return False


def _probe(cube: str, measure: str) -> tuple[bool, str]:
    """真跑一条 limit=1 的查询。Cube 编译阶段不校验列名，只有查询才知道对不对。"""
    from app.services.metrics_cube import CubeClient, CubeError

    client = CubeClient()
    try:
        client.load({"measures": [f"{cube}.{measure}"], "limit": 1})
        return True, ""
    except CubeError as e:
        return False, f"{e.reason}: {e.message}"
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"


# ── 对外：校验 / 保存 / 删除 ──────────────────────────────

def _apply(payload: dict[str, Any], *, persist: bool) -> dict[str, Any]:
    """写文件 + 校验。persist=False 时无论成败都还原（这就是"校验"）。"""
    spec = _validate_payload(payload)
    cubes = _read_all()
    existing = cubes.get(spec["cube"])

    if existing is None:
        # 新建平台自有 cube
        file_name = f"{spec['cube']}.yml"
        path = model_dir() / file_name
        if path.exists():
            raise MetricDefinitionError(
                f"文件 {file_name} 已存在但里面没有 cube {spec['cube']}，请换一个 cube 名"
            )
        text = _new_cube_file(spec, payload)
        text = text.replace("__MEASURES__", "\n".join(_measure_block(spec)))
        _verify_text(text, spec["cube"], spec["measure"], set())
        prev_text = None
        generated = False
        warning = None
    else:
        path = existing["path"]
        file_name = existing["file"]
        generated = existing["generated"]
        prev_names = {m.get("name") for m in existing["spec"].get("measures") or []}
        if spec["measure"] in prev_names:
            raise MetricDefinitionError(
                f"cube {spec['cube']} 里已经有指标 {spec['measure']}",
                detail="换个名字，或先用删除接口移除旧的",
            )
        text = _insert_measure_into_cube_text(existing["text"], spec["cube"], spec)
        _verify_text(text, spec["cube"], spec["measure"], prev_names)
        prev_text = existing["text"]
        warning = (
            f"{file_name} 是 build_cube_model.py 的生成产物，重新生成会覆盖本次新增的指标。"
            "平台已在 metric_definitions 表记录该指标，生成后可据此重新施加。"
            if generated else None
        )

    # 备份 → 写 → 等重载 → probe → 失败回滚
    backup = path.with_suffix(path.suffix + f".bak-{datetime.utcnow():%Y%m%d%H%M%S}")
    if path.exists():
        shutil.copy2(path, backup)
    path.write_text(text, encoding="utf-8")

    ok, detail = False, ""
    if _wait_for_measure(spec["cube"], spec["measure"]):
        ok, detail = _probe(spec["cube"], spec["measure"])
    else:
        detail = "Cube 20 秒内没有编译出这个指标（检查 YAML 缩进/语法）"

    if not ok or not persist:
        # 还原
        if backup.exists():
            shutil.copy2(backup, path)
            backup.unlink(missing_ok=True)
        elif prev_text is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(prev_text, encoding="utf-8")
        # 等 Cube 回滚编译
        time.sleep(1.5)
        if not ok:
            raise MetricDefinitionError(
                "指标校验失败，改动已回滚",
                detail=detail,
            )
        return {
            "ok": True,
            "validated": True,
            "persisted": False,
            "cube": spec["cube"],
            "measure": spec["measure"],
            "fileName": file_name,
            "generatedFile": generated,
            "warning": warning,
            "message": "校验通过（未保存）",
        }

    return {
        "ok": True,
        "validated": True,
        "persisted": True,
        "cube": spec["cube"],
        "measure": spec["measure"],
        "title": spec["title"],
        "fileName": file_name,
        "generatedFile": generated,
        "warning": warning,
        "backup": backup.name if backup.exists() else None,
        "message": f"指标 {spec['cube']}.{spec['measure']} 已生效",
    }


def validate(payload: dict[str, Any]) -> dict[str, Any]:
    return _apply(payload, persist=False)


def save(db: Session, payload: dict[str, Any], *, created_by: str | None = None) -> dict[str, Any]:
    result = _apply(payload, persist=True)

    row = (
        db.query(MetricDefinition)
        .filter(
            MetricDefinition.cube_name == result["cube"],
            MetricDefinition.measure_name == result["measure"],
        )
        .first()
    )
    if row is None:
        row = MetricDefinition(
            cube_name=result["cube"],
            measure_name=result["measure"],
        )
        db.add(row)
    row.title = result.get("title") or ""
    row.file_name = result["fileName"]
    row.generated_file = bool(result["generatedFile"])
    row.payload_json = payload
    row.yaml_snippet = "\n".join(_measure_block(_validate_payload(payload)))
    row.status = "active"
    row.created_by = created_by
    db.commit()
    db.refresh(row)
    result["definition"] = row.to_dict()
    return result


def delete(db: Session, cube: str, measure: str) -> dict[str, Any]:
    """删除由平台创建的指标。人手写的指标不允许从这里删。"""
    row = (
        db.query(MetricDefinition)
        .filter(
            MetricDefinition.cube_name == cube,
            MetricDefinition.measure_name == measure,
            MetricDefinition.status == "active",
        )
        .first()
    )
    if row is None:
        raise MetricDefinitionError(
            f"{cube}.{measure} 不是平台创建的指标，不能从这里删除",
            detail="人手写的指标请直接改对应的 YAML 文件",
            status=403,
        )

    cubes = _read_all()
    info = cubes.get(cube)
    if info is None:
        row.status = "deleted"
        db.commit()
        return {"ok": True, "message": f"cube {cube} 已不存在，仅清理记录"}

    path = info["path"]
    lines = info["text"].splitlines()
    # 精确移除该 measure 的整块（- name: X 到下一个同级 - name:）
    start = None
    for i, line in enumerate(lines):
        if re.match(r"^\s{2}-\s*name:\s*" + re.escape(measure) + r"\s*$", line):
            start = i
            break
    if start is None:
        row.status = "deleted"
        db.commit()
        return {"ok": True, "message": "文件里已找不到该指标，仅清理记录"}

    end = len(lines)
    for j in range(start + 1, len(lines)):
        if re.match(r"^\s{2}-\s*name:\s*\S+", lines[j]) or re.match(r"^-\s*name:", lines[j]):
            end = j
            break
    new_text = "\n".join(lines[:start] + lines[end:]) + "\n"

    backup = path.with_suffix(path.suffix + f".bak-{datetime.utcnow():%Y%m%d%H%M%S}")
    shutil.copy2(path, backup)

    # 平台自有的 cube 被删空后，把整个文件清掉，不留空壳。
    # 生成产物绝不删文件——里面还有别人的 cube。
    remove_file = False
    if not info["generated"]:
        try:
            doc = yaml.safe_load(new_text) or {}
            cubes = doc.get("cubes") or []
            if not cubes:
                remove_file = True
            else:
                for c in cubes:
                    if c.get("name") == cube and not (c.get("measures") or []):
                        remove_file = True
        except yaml.YAMLError:
            pass

    if remove_file:
        path.unlink(missing_ok=True)
    else:
        path.write_text(new_text, encoding="utf-8")
    time.sleep(2.0)

    row.status = "deleted"
    db.commit()
    return {
        "ok": True,
        "message": f"已删除 {cube}.{measure}",
        "backup": backup.name,
        "fileRemoved": remove_file,
        "generatedFile": info["generated"],
        "warning": (
            "该文件是生成产物，重新生成后该指标可能再次出现；"
            "平台记录已标记为 deleted" if info["generated"] else None
        ),
    }
