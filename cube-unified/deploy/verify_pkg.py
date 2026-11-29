# -*- coding: utf-8 -*-
"""
统一部署包自检 —— 解压检查结构 / Python 语法 / 关键文件 / shell 语法

用法：python deploy/verify_pkg.py [包路径]
不传则自动找最新的 bi-qa-unified-*.tar.gz
"""
import glob
import io
import os
import shutil
import subprocess
import sys
import tarfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

if len(sys.argv) > 1:
    PKG = sys.argv[1]
else:
    cands = sorted(glob.glob(os.path.join(ROOT, "..", "bi-qa-unified-*.tar.gz")))
    if not cands:
        print("没找到部署包，请先运行 python deploy/package.py")
        sys.exit(1)
    PKG = cands[-1]

print(f"检查部署包: {PKG}\n")

tmp = os.path.join(HERE, "_verify_tmp")
shutil.rmtree(tmp, ignore_errors=True)
os.makedirs(tmp, exist_ok=True)
with tarfile.open(PKG, "r:gz") as t:
    t.extractall(tmp)

root = os.path.join(tmp, "bi-qa")
fails = []

# ---------- 1. Python 语法（四个项目 + cube-unified 根） ----------
print("=== Python 语法检查 ===")
errs = checked = 0
for dp, dns, fns in os.walk(root):
    dns[:] = [d for d in dns if d != "__pycache__"]
    for f in fns:
        if f.endswith(".py"):
            fp = os.path.join(dp, f)
            checked += 1
            try:
                with open(fp, encoding="utf-8") as fh:
                    compile(fh.read(), fp, "exec")
            except SyntaxError as e:
                errs += 1
                fails.append(f"语法错误 {f}: {e}")
                print(f"  FAIL {f}: {e}")
print(f"  {checked} 个文件，{'全部通过' if not errs else str(errs) + ' 个有错'}")

# ---------- 2. Shell 语法 ----------
print("\n=== Shell 语法检查 ===")
sh_files = ["deploy/install.sh", "deploy/uninstall.sh"]


def usable_bash():
    cands = [shutil.which("bash"), shutil.which("bash.exe")]
    cands += [r"D:\git\Git\bin\bash.exe", r"C:\Program Files\Git\bin\bash.exe"]
    for b in cands:
        if not b or not os.path.exists(b):
            continue
        try:
            r = subprocess.run([b, "-c", "exit 0"], capture_output=True, timeout=15)
            if r.returncode == 0:
                return b
        except Exception:
            continue
    return None


bash = usable_bash()
if bash:
    print(f"  用 {bash}")
    for rel in sh_files:
        fp = os.path.join(root, *rel.split("/"))
        r = subprocess.run([bash, "-n", fp], capture_output=True, text=True)
        ok = r.returncode == 0
        if not ok:
            fails.append(f"shell 语法 {rel}: {r.stderr[:120]}")
        print(f"  {'OK  ' if ok else 'FAIL'} {rel}")
else:
    print("  ⚠️ 本机没有可用的 bash，跳过（部署到 Linux 后 bash -n 自查）")

# ---------- 3. 关键文件 ----------
print("\n=== 关键文件 ===")
required = [
    # 统一 Cube
    "cube/package.json", "cube/cube.js", "cube/model/cubes/sales.yml",
    "cube/model/cubes/inventory.yml", "cube/model/cubes/finance.yml",
    "cube/model/cubes/ar.yml", "cube/model/cubes/fund.yml", "README.md",
    # 销售
    "sales/sales_agent.py", "sales/sales_semantic.yaml", "sales/mcp_server.py",
    "sales/cube_client.py", "sales/verify_metrics.py",
    # 库存
    "inventory/inventory_agent.py", "inventory/inventory_aging_semantic.yaml",
    "inventory/mcp_server.py", "inventory/verify_metrics.py",
    # 财务
    "finance/finance_agent.py", "finance/finance_semantic.yaml",
    "finance/mcp_server.py", "finance/run_eval.py",
    # 应收
    "ar/ar_agent.py", "ar/ar_semantic.yaml", "ar/mcp_server.py",
    "ar/verify_metrics.py",
    # 资金
    "fund/fund_agent.py", "fund/fund_semantic.yaml", "fund/mcp_server.py",
    "fund/verify_metrics.py", "fund/test_fund.py",
    # deploy
    "deploy/install.sh", "deploy/uninstall.sh",
    "deploy/bi-qa-cube.service",
    "deploy/bi-qa-sales-mcp.service", "deploy/bi-qa-inventory-mcp.service",
    "deploy/bi-qa-finance-mcp.service", "deploy/bi-qa-ar-mcp.service",
    "deploy/bi-qa-fund-mcp.service",
    "deploy/env.example", "deploy/cube.env.example", "deploy/Linux部署指南.md",
]
for rel in required:
    ok = os.path.exists(os.path.join(root, *rel.split("/")))
    if not ok:
        fails.append(f"缺文件 {rel}")
    print(f"  {'OK  ' if ok else 'MISS'} {rel}")

# ---------- 4. 不该进包的 ----------
print("\n=== 不该进包的文件 ===")
bad = []
for dp, dns, fns in os.walk(root):
    for f in fns:
        rel = os.path.relpath(os.path.join(dp, f), root).replace("\\", "/")
        if (rel.endswith(".env") or rel.endswith(".env.retired.bak")
                or "node_modules/" in rel or rel.startswith("vendor/")
                or ".cubestore" in rel or rel.endswith(".log")):
            bad.append(rel)
if bad:
    fails.append(f"混入不该进包的文件 {len(bad)} 个")
    for b in bad[:10]:
        print(f"  ⚠️ {b}")
else:
    print("  ✅ 无 node_modules / vendor / .env / 日志")

# ---------- 5. 可执行权限 ----------
print("\n=== 可执行权限 ===")
with tarfile.open(PKG, "r:gz") as t:
    for m in t.getmembers():
        if m.name.endswith(("install.sh", "uninstall.sh")):
            ok = bool(m.mode & 0o111)
            if not ok:
                fails.append(f"{m.name} 缺可执行权限")
            print(f"  {'OK  ' if ok else 'FAIL'} {oct(m.mode)[-3:]}  {m.name}")

shutil.rmtree(tmp, ignore_errors=True)
print("\n（临时目录已清理）")

print()
print("=" * 66)
if fails:
    print(f"❌ {len(fails)} 个问题：")
    for f in fails:
        print(f"   - {f}")
else:
    print("✅ 部署包自检全部通过")
print("=" * 66)
sys.exit(1 if fails else 0)
