# -*- coding: utf-8 -*-
"""
同步四套 Cube 模型到统一实例（cube-unified/cube/model/cubes/）。

流程：从四个项目目录取各自 build_cube_model.py 生成出的 yml，
逐个先做 YAML 可解析校验（防止单份坏文件把整个统一实例拖挂），
全部通过才落盘。改口径永远去各项目的语义 YAML 改 + 重跑生成脚本，
然后跑本脚本同步。

用法：python sync_model.py
"""
import io
import os
import shutil
import sys

import yaml

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = os.path.dirname(os.path.abspath(__file__))
DEST = os.path.join(ROOT, "cube", "model", "cubes")
if not os.path.isdir(DEST):
    os.makedirs(DEST, exist_ok=True)

SOURCES = [
    ("sales", os.path.join(ROOT, "..", "cube版销售智能问数", "cube", "model", "cubes", "sales.yml")),
    ("inventory", os.path.join(ROOT, "..", "cube版库存库龄智能问数", "cube", "model", "cubes", "inventory.yml")),
    ("finance", os.path.join(ROOT, "..", "cube版智能问数", "cube", "model", "cubes", "finance.yml")),
    ("ar", os.path.join(ROOT, "..", "cube版应收账款智能问数", "cube", "model", "cubes", "ar.yml")),
    ("fund", os.path.join(ROOT, "..", "cube版资金智能问数", "cube", "model", "cubes", "fund.yml")),
]

ok = 0
loaded = []
for name, src in SOURCES:
    if not os.path.exists(src):
        print(f"  ✗ {name}: 源文件不存在 {src}")
        sys.exit(1)
    with open(src, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    cubes = [c["name"] for c in data.get("cubes", [])]
    loaded.append((name, src, data, cubes))
    print(f"  ✓ {name}: {len(cubes)} 个 cube（{'、'.join(cubes)}）")

# cube 名唯一性校验（统一实例里不允许重名）
all_names = [n for _, _, _, cubes in loaded for n in cubes]
dupes = {n for n in all_names if all_names.count(n) > 1}
if dupes:
    print(f"  ✗ cube 名重复：{dupes} —— 统一实例不允许")
    sys.exit(1)

for name, src, data, _cubes in loaded:
    dest = os.path.join(DEST, os.path.basename(src))
    shutil.copyfile(src, dest)
    print(f"  → 已同步 {name} -> {os.path.relpath(dest, ROOT)}")

print(f"\n同步完成：{len(loaded)} 份模型，{len(all_names)} 个 cube，无重名冲突。")
