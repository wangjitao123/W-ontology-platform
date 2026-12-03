"""生成 cube yml 骨架（对应 ktx 的 `semantic-layer/<源>.yaml` 覆盖层）。

输入：
    _schema/<target>.json        表结构（scan_schema.py 产物）
    _schema/<target>.joins.json  已验证的 join（infer_joins.py 产物）

输出：
    cubes/_generated/<target>_autogen.yml

**只生成骨架，不生成 measure**：dimension 可从列推出，measure 的聚合口径必须人写
（sum/count/distinct 选哪个是业务决定，自动猜会出错——ktx 也是这个立场）。

生成的文件与手写 yml 隔离，需要人工审后决定是否合并进 mom.yml / wms.yml。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = ROOT / "cube-unified" / "cube" / "model" / "cubes" / "_schema"
OUT_DIR = ROOT / "cube-unified" / "cube" / "model" / "cubes" / "_generated"

TARGETS = {
    "mom": {"data_source": "mom", "label": "整车 MOM"},
    "wms": {"data_source": "default", "label": "WMS"},
}

# SQL 类型 → Cube dimension 类型
TYPE_MAP = (
    (("datetime", "timestamp", "date", "time"), "time"),
    (("int", "bigint", "smallint", "tinyint", "mediumint", "decimal", "numeric", "float", "double"), "number"),
    (("bool",), "boolean"),
)

# 不生成 dimension 的列（技术字段，查数用不上）
SKIP_COLUMNS = {
    "del_flag", "tenant_id", "version_lock", "trace_id", "create_by", "update_by",
    "create_time", "update_time", "id", "pid",
}

# 生成上限：太宽的表自动跳过（几百列的表做 dimension 没意义）
MAX_COLUMNS = 40


def cube_type(col_type: str) -> str:
    lowered = (col_type or "").lower()
    for needles, cube_t in TYPE_MAP:
        if any(n in lowered for n in needles):
            return cube_t
    return "string"


def yaml_str(text: str) -> str:
    """YAML 字符串安全化：一律加单引号。

    注释里常出现括号、冒号、逗号、空格等 YAML 敏感字符，逐个判断容易漏；
    统一引号化最稳（ktx 的 yaml 序列化也是走库，不手拼）。
    """
    text = (text or "").replace("\n", " ").strip()
    if not text:
        return "''"
    return "'" + text.replace("'", "''") + "'"


def gen_cube(table: dict, joins: list[dict], data_source: str) -> str:
    name = table["name"]
    title = table["comment"] or name
    lines = [
        f"  - name: {name}",
        f"    title: {yaml_str(title)}",
        f"    dataSource: {data_source}",
        f'    sql: "SELECT * FROM {name}"',
        "    dimensions:",
    ]
    emitted = 0
    for col in table["columns"]:
        if col["name"] in SKIP_COLUMNS:
            continue
        if emitted >= MAX_COLUMNS:
            break
        col_title = col["comment"] or col["name"]
        lines.append(f"      - name: {col['name']}")
        lines.append(f"        title: {yaml_str(col_title)}")
        lines.append(f"        sql: {col['name']}")
        lines.append(f"        type: {cube_type(col['type'])}")
        emitted += 1
    if emitted == 0:
        lines.append("      []")

    # 只挂 many_to_one（多维表指向单维表，join 安全）
    safe_joins = [j for j in joins if j.get("status") == "many_to_one"]
    if safe_joins:
        lines.append("    joins:")
        for j in safe_joins:
            alias = re.sub(r"[^a-zA-Z0-9_]", "_", j["to_table"])
            lines.append(f"      - name: {alias}")
            lines.append(f"        relationship: many_to_one")
            lines.append(f"        sql: \"{{CUBE}}.{j['from_column']} = {{{alias}}}.{j['to_column']}\"")
    # measures 故意留空：聚合口径必须人写
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=sorted(TARGETS), default="mom")
    parser.add_argument("--max-tables", type=int, default=200, help="最多生成多少张表")
    args = parser.parse_args()

    schema_path = SCHEMA_DIR / f"{args.target}.json"
    joins_path = SCHEMA_DIR / f"{args.target}.joins.json"
    if not schema_path.is_file():
        print(f"缺结构文件：{schema_path}（先跑 scan_schema.py）")
        return 2
    if not joins_path.is_file():
        print(f"缺 join 文件：{joins_path}（先跑 infer_joins.py）")
        return 2

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    join_data = json.loads(joins_path.read_text(encoding="utf-8"))
    spec = TARGETS[args.target]

    # 表 → 它的 join 列表（按 from_table 分组）
    joins_by_table: dict[str, list[dict]] = {}
    for j in join_data.get("joins") or []:
        joins_by_table.setdefault(j["from_table"], []).append(j)

    blocks = [
        f"# 由 scripts/ingest/gen_cube_yml.py 自动生成（{spec['label']}）",
        "# 只含 dimension + 已验证的 many_to_one join；measures 需人工补写聚合口径。",
        "# 审阅后手工合并进 mom.yml / wms.yml，不要直接让 Cube 加载本文件。",
        "",
        "cubes:",
    ]
    generated = 0
    skipped = 0
    for table in schema["tables"]:
        if len(table["columns"]) > MAX_COLUMNS * 2:
            skipped += 1
            continue
        if generated >= args.max_tables:
            break
        blocks.append(gen_cube(table, joins_by_table.get(table["name"], []), spec["data_source"]))
        generated += 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / f"{args.target}_autogen.yml"
    out_path.write_text("\n".join(blocks) + "\n", encoding="utf-8")

    print(f"生成 {generated} 个 cube（跳过超宽表 {skipped} 个）")
    print(f"→ {out_path}  ({out_path.stat().st_size / 1024:.0f} KB)")
    print("注意：本文件不含 measures，需人工补聚合口径后再合并。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
