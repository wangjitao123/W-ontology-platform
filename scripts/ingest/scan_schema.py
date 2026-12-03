"""扫 MOM/WMS 生产库表结构 → _schema/*.json（ktx ingest 的最小版本·第一步）。

产物是「结构词典」：表、列、类型、注释、主键。不含 measure/grain/join，
那两样分别由 infer_joins.py 和人工负责（对应 ktx 的 `_schema/*.yaml`）。

用法：
    python scan_schema.py --target mom
    python scan_schema.py --target wms
    python scan_schema.py --target mom --out custom/path.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pymysql

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / "cube-unified" / "cube" / ".env"
OUT_DIR = ROOT / "cube-unified" / "cube" / "model" / "cubes" / "_schema"

# 目标库 → 环境变量前缀（cube .env 里两套数据源）
TARGETS = {
    "mom": {
        "prefix": "CUBEJS_DS_MOM",
        "label": "整车 MOM（MySQL 从库）",
        # 只扫业务表：排除框架元数据、日志、临时表
        "exclude_prefixes": ("sys_", "qrtz_", "act_", "gen_", "app_"),
        "exclude_suffixes": ("_log", "_history", "_bak", "_tmp", "_copy1"),
    },
    "wms": {
        "prefix": "CUBEJS",   # 默认数据源（Doris）：CUBEJS_DB_HOST / CUBEJS_DB_USER ...
        "label": "WMS（Doris ODS）",
        # Cube 默认连 dwh_dwd，但 WMS 表在 dwh_ods（ods_wms_edd_*），扫描时覆盖
        "scan_db": "dwh_ods",
        "exclude_prefixes": ("sys_", "qrtz_", "act_", "gen_", "app_"),
        "exclude_suffixes": ("_log", "_history", "_bak", "_tmp"),
    },
}


def load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def _conn_params(env: dict[str, str], prefix: str) -> dict:
    return {
        "host": env.get(f"{prefix}_DB_HOST", ""),
        "port": int(env.get(f"{prefix}_DB_PORT", "3306")),
        "user": env.get(f"{prefix}_DB_USER", ""),
        "password": env.get(f"{prefix}_DB_PASS", ""),
        "database": env.get(f"{prefix}_DB_NAME", ""),
    }


def scan(params: dict, exclude_prefixes: tuple[str, ...],
         exclude_suffixes: tuple[str, ...] = ()) -> dict:
    conn = pymysql.connect(charset="utf8mb4", connect_timeout=10, **params)
    cur = conn.cursor()

    schema = params["database"]
    cur.execute(
        """SELECT TABLE_NAME, TABLE_COMMENT, TABLE_ROWS
           FROM information_schema.TABLES
           WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
           ORDER BY TABLE_NAME""",
        (schema,),
    )
    table_rows = cur.fetchall()

    tables = []
    for table_name, table_comment, est_rows in table_rows:
        if any(table_name.startswith(p) for p in exclude_prefixes):
            continue
        if any(table_name.endswith(s) for s in exclude_suffixes):
            continue
        cur.execute(
            """SELECT COLUMN_NAME, COLUMN_TYPE, COLUMN_COMMENT, IS_NULLABLE, COLUMN_KEY
               FROM information_schema.COLUMNS
               WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
               ORDER BY ORDINAL_POSITION""",
            (schema, table_name),
        )
        columns = [
            {
                "name": col_name,
                "type": col_type,
                "comment": col_comment or "",
                "nullable": null_able == "YES",
                "primary_key": col_key == "PRI",
            }
            for col_name, col_type, col_comment, null_able, col_key in cur.fetchall()
        ]
        tables.append({
            "name": table_name,
            "comment": table_comment or "",
            "estimated_rows": int(est_rows or 0),
            "primary_key": [c["name"] for c in columns if c["primary_key"]],
            "columns": columns,
        })

    conn.close()
    return {
        "database": schema,
        "table_count": len(tables),
        "tables": tables,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=sorted(TARGETS), default="mom")
    parser.add_argument("--out", default="", help="输出路径（默认 _schema/<target>.json）")
    parser.add_argument("--env-file", default=str(ENV_FILE))
    args = parser.parse_args()

    spec = TARGETS[args.target]
    env = load_env(Path(args.env_file))
    if not env:
        print(f"读不到环境变量文件：{args.env_file}")
        return 2

    params = _conn_params(env, spec["prefix"])
    if spec.get("scan_db"):
        params["database"] = spec["scan_db"]
    if not params["host"] or not params["user"]:
        print(f"{spec['prefix']}_DB_* 配置不完整（host/user 为空）")
        return 2

    print(f"扫描 {spec['label']}：{params['host']}:{params['port']}/{params['database']}")
    result = scan(params, spec["exclude_prefixes"], spec.get("exclude_suffixes", ()))

    out_path = Path(args.out) if args.out else (OUT_DIR / f"{args.target}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    print(f"表数：{result['table_count']}  → {out_path}")
    print(f"文件大小：{out_path.stat().st_size / 1024:.0f} KB")

    # 抽查前 3 张表
    for table in result["tables"][:3]:
        cols = ", ".join(c["name"] for c in table["columns"][:6])
        print(f"  {table['name']:<40} {len(table['columns']):>2} 列  {cols} ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
