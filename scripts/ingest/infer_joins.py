"""关系推断 + 真库验证（对应 ktx ingest 的 relationship 发现阶段）。

思路：
1. 从 `_schema/<target>.json` 找外键候选：`xxx_code` / `xxx_id` / `xxx_no` 字段
2. 按命名约定匹配目标表（去掉 wip_/base_/qua_/equ_/conf_ 前缀后同名）
3. 在真库跑 join 验证：匹配率、目标端唯一性 → 判定 many_to_one / one_to_many / 不可用
4. 输出 `_schema/<target>.joins.json`，供 gen_cube_yml.py 生成 join 定义

命名约定只是"候选"，最终以真库验证结果为准（ktx 也是这个原则）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pymysql

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / "cube-unified" / "cube" / ".env"
SCHEMA_DIR = ROOT / "cube-unified" / "cube" / "model" / "cubes" / "_schema"

TARGETS = {
    "mom": {"prefix": "CUBEJS_DS_MOM"},
    "wms": {"prefix": "CUBEJS", "scan_db": "dwh_ods"},
}

# 表名前缀：用于「去前缀后同名」匹配
TABLE_PREFIXES = ("wip_", "base_", "qua_", "equ_", "conf_", "ods_", "dwd_", "dws_", "dim_")

# 候选字段后缀 → 目标列常见名
FK_SUFFIXES = {
    "_code": ("code",),
    "_id": ("id",),
    "_no": ("no", "code"),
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


def strip_prefix(table_name: str) -> str:
    lowered = table_name.lower()
    for prefix in TABLE_PREFIXES:
        if lowered.startswith(prefix):
            return lowered[len(prefix):]
    return lowered


def build_table_index(tables: list[dict]) -> dict[str, str]:
    """去前缀的（小写）表名 → 实际表名。"""
    index: dict[str, str] = {}
    for table in tables:
        name = table["name"]
        index[name] = name
        index[name.lower()] = name
        bare = strip_prefix(name)
        if bare != name.lower():
            index.setdefault(bare, name)
        if bare.endswith("s"):
            index.setdefault(bare[:-1], name)
    return index


def find_candidates(schema: dict) -> list[dict]:
    """按命名约定找外键候选（只是候选，未经验证）。"""
    tables = schema["tables"]
    index = build_table_index(tables)
    table_names = {t["name"] for t in tables}
    table_names_lower = {t["name"].lower(): t["name"] for t in tables}

    candidates: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for table in tables:
        for col in table["columns"]:
            cname = col["name"]
            cname_lower = cname.lower()
            for suffix, target_cols in FK_SUFFIXES.items():
                if not cname_lower.endswith(suffix):
                    continue
                stem = cname_lower[: -len(suffix)]
                if not stem:
                    continue
                # 候选目标表：去前缀同名 / 加常见前缀
                target = index.get(stem) or index.get(f"{stem}s")
                if not target:
                    for guess in (f"base_{stem}", f"ods_{stem}", f"dim_{stem}"):
                        if guess in table_names_lower:
                            target = table_names_lower[guess]
                            break
                if not target or target == table["name"]:
                    continue

                target_table = next(t for t in tables if t["name"] == target)
                target_columns_lower = {c["name"].lower(): c["name"] for c in target_table["columns"]}
                join_col = next((target_columns_lower[c] for c in target_cols
                                 if c in target_columns_lower), None)
                if not join_col:
                    continue

                key = (table["name"], cname, target)
                if key in seen:
                    continue
                seen.add(key)
                candidates.append({
                    "from_table": table["name"],
                    "from_column": cname,
                    "to_table": target,
                    "to_column": join_col,
                })
    return candidates


def verify_join(conn, cand: dict, sample: int = 2000) -> dict | None:
    """真库验证：匹配率 + 目标端唯一性。

    判定依据是「目标端在 join 列上是否唯一」，而不是 join 后的行数比——
    目标端重复会让 join 放大行数，不能当 many_to_one 用。
    """
    from_t = cand["from_table"]
    from_c = cand["from_column"]
    to_t = cand["to_table"]
    to_c = cand["to_column"]

    sql = f"""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN b.`{to_c}` IS NOT NULL THEN 1 ELSE 0 END) AS matched,
               (SELECT COUNT(*) FROM `{to_t}`) AS b_total,
               (SELECT COUNT(DISTINCT `{to_c}`) FROM `{to_t}`) AS b_distinct
        FROM (SELECT `{from_c}` FROM `{from_t}`
              WHERE `{from_c}` IS NOT NULL LIMIT {sample}) a
        LEFT JOIN `{to_t}` b ON a.`{from_c}` = b.`{to_c}`
    """
    try:
        cur = conn.cursor()
        cur.execute(sql)
        total, matched, b_total, b_distinct = cur.fetchone()
    except pymysql.MySQLError as exc:
        return {**cand, "status": "error", "error": str(exc)[:120]}

    total = int(total or 0)
    matched = int(matched or 0)
    b_total = int(b_total or 0)
    b_distinct = int(b_distinct or 0)
    if total == 0:
        return None

    match_rate = matched / total
    # 目标端在 join 列上的唯一性：1.0 表示每个键只对应一行（可作为维度表）
    target_unique = (b_distinct / b_total) if b_total else 0.0

    if match_rate < 0.5:
        status = "rejected"             # 匹配率太低，多半不是同一个东西
    elif target_unique >= 0.98:
        status = "many_to_one"          # 目标端唯一 → 事实表指维度表，可安全 join
    elif target_unique <= 0.5:
        status = "one_to_many"          # 目标端大量重复 → join 会放大，只适合作维度标签
    else:
        status = "many_to_many"         # 目标端半重复，join 有放大风险，慎用

    return {
        **cand,
        "status": status,
        "match_rate": round(match_rate, 4),
        "target_unique": round(target_unique, 4),
        "target_rows": b_total,
        "sampled_rows": total,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", choices=sorted(TARGETS), default="mom")
    parser.add_argument("--sample", type=int, default=2000, help="每对候选取多少行验证")
    parser.add_argument("--env-file", default=str(ENV_FILE))
    args = parser.parse_args()

    schema_path = SCHEMA_DIR / f"{args.target}.json"
    if not schema_path.is_file():
        print(f"先跑 scan_schema.py 生成 {schema_path}")
        return 2
    schema = json.loads(schema_path.read_text(encoding="utf-8"))

    candidates = find_candidates(schema)
    print(f"候选 join：{len(candidates)} 对（命名约定，未验证）")

    env = load_env(Path(args.env_file))
    spec = TARGETS[args.target]
    prefix = spec["prefix"]
    params = {
        "host": env.get(f"{prefix}_DB_HOST", ""),
        "port": int(env.get(f"{prefix}_DB_PORT", "3306")),
        "user": env.get(f"{prefix}_DB_USER", ""),
        "password": env.get(f"{prefix}_DB_PASS", ""),
        "database": spec.get("scan_db") or env.get(f"{prefix}_DB_NAME", ""),
    }
    if not params["host"] or not params["user"]:
        print(f"{prefix}_DB_* 配置不完整")
        return 2

    conn = pymysql.connect(charset="utf8mb4", connect_timeout=10, **params)
    verified: list[dict] = []
    for i, cand in enumerate(candidates, 1):
        result = verify_join(conn, cand, sample=args.sample)
        if result:
            verified.append(result)
        if i % 20 == 0:
            print(f"  已验证 {i}/{len(candidates)} ...")
    conn.close()

    accepted = [r for r in verified if r["status"] in ("many_to_one", "one_to_many")]
    rejected = [r for r in verified if r["status"] == "rejected"]
    risky = [r for r in verified if r["status"] == "many_to_many"]

    out_path = SCHEMA_DIR / f"{args.target}.joins.json"
    out_path.write_text(
        json.dumps({
            "target": args.target,
            "candidate_count": len(candidates),
            "verified_count": len(verified),
            "joins": verified,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n验证完成：{len(verified)} 对")
    print(f"  可用（many_to_one / one_to_many）：{len(accepted)}")
    print(f"  拒绝（匹配率 < 50%）：{len(rejected)}")
    print(f"  慎用（many_to_many）：{len(risky)}")
    print(f"→ {out_path}")

    print("\n=== 可用 join（前 10）===")
    for r in sorted(accepted, key=lambda x: -x["match_rate"])[:10]:
        print(f"  {r['from_table']}.{r['from_column']} → {r['to_table']}.{r['to_column']}"
              f"  [{r['status']}] match={r['match_rate']:.1%} target_unique={r['target_unique']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
