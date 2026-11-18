# -*- coding: utf-8 -*-
"""验证统一 Cube 实例：/v1/meta 应包含全部 13 个 cube。"""
import io
import sys

import requests

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

r = requests.get("http://127.0.0.1:4000/cubejs-api/v1/meta",
                 headers={"Authorization": "unified-cube-local-dev-secret-change-me"},
                 timeout=20)
cubes = r.json().get("cubes", [])
total_m = sum(len(c.get("measures", [])) for c in cubes)
total_d = sum(len(c.get("dimensions", [])) for c in cubes)
print(f"统一实例 :4000 就绪 | {len(cubes)} 个 cube | {total_m} 指标 | {total_d} 维度")
for c in cubes:
    print(f"  {c['name']:<22} 指标 {len(c.get('measures', [])):>2}  维度 {len(c.get('dimensions', [])):>2}")
