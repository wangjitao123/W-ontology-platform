# -*- coding: utf-8 -*-
"""四个项目的 cube_client.py 统一切换到统一实例（:4000 + 统一 secret）。"""
import io
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = r"D:\pythonWorkSpace\bi-qa"
FILES = [
    "cube版销售智能问数\\cube_client.py",
    "cube版库存库龄智能问数\\cube_client.py",
    "cube版智能问数\\cube_client.py",
    "cube版应收账款智能问数\\cube_client.py",
]
URL_NEW = 'os.getenv("CUBE_API_URL", "http://127.0.0.1:4000")'
SECRET_NEW = 'os.getenv("CUBEJS_API_SECRET", "unified-cube-local-dev-secret-change-me")'

pat_url = re.compile(r'os\.getenv\("CUBE_API_URL",\s*"http://127\.0\.0\.1:400\d"\)')
pat_sec = re.compile(r'os\.getenv\("CUBEJS_API_SECRET",\s*"[^"]+"\)')

for rel in FILES:
    path = ROOT + "\\" + rel
    text = open(path, encoding="utf-8").read()
    text, n1 = pat_url.subn(URL_NEW, text, count=1)
    text, n2 = pat_sec.subn(SECRET_NEW, text, count=1)
    open(path, "w", encoding="utf-8", newline="\n").write(text)
    print(f"  {rel}: url替换{n1} 处, secret替换{n2} 处")

# 语法验证
import py_compile
for rel in FILES:
    py_compile.compile(ROOT + "\\" + rel, doraise=True)
print("四个 cube_client.py 语法全部通过")
