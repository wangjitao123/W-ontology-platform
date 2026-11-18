# -*- coding: utf-8 -*-
"""
打包统一 Linux 部署包 —— 1 个统一 Cube + 4 个 MCP + 3 个页面

用法（在 Windows 上执行）：
    python deploy/package.py

产出：项目根目录下的 bi-qa-unified-<日期-时间>.tar.gz

服务器上的目录结构（install.sh 部署到 /opt/bi-qa/）：
    bi-qa/
    ├── cube/                 统一 Cube（四套 yml 共存）
    ├── sales/  inventory/  finance/  ar/    四个项目的 Python 侧
    ├── venv/                 Python 虚拟环境（install.sh 创建）
    ├── .env                  共享环境变量（LLM / Cube 地址 / secret）
    └── deploy/

说明：
    - 排除 node_modules（平台相关，服务器 npm install）与 vendor（服务器 pip install）
    - Cube 模型 yml 直接用 cube-unified/cube/model/cubes/ 下已同步的最新版
    - install.sh / uninstall.sh 保留可执行权限
"""
import datetime
import io
import os
import sys
import tarfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                    # cube-unified/
BIQA = os.path.dirname(ROOT)                    # bi-qa 仓库根
PKG_NAME = "bi-qa"

# 每个项目要进包的文件（相对各项目根；页面版不上服务器，不含 app.py）
PROJECT_FILES = {
    "sales": [
        "sales_agent.py", "sales_semantic.yaml", "cube_client.py", "llm_client.py",
        "nl_to_cube.py", "semantic_loader.py", "mcp_server.py",
        "verify_metrics.py", "test_sales.py", "test_mcp.py", "README.md",
    ],
    "inventory": [
        "inventory_agent.py", "inventory_aging_semantic.yaml", "cube_client.py",
        "llm_client.py", "nl_to_cube.py", "semantic_loader.py", "mcp_server.py",
        "verify_metrics.py", "test_inventory.py", "README.md",
    ],
    "finance": [
        "finance_agent.py", "finance_semantic.yaml", "cube_client.py", "llm_client.py",
        "nl_to_cube.py", "semantic_loader.py", "mcp_server.py",
        "run_eval.py", "test_fin_v2.py", "README.md",
    ],
    "ar": [
        "ar_agent.py", "ar_semantic.yaml", "cube_client.py", "llm_client.py",
        "nl_to_cube.py", "semantic_loader.py", "mcp_server.py",
        "verify_metrics.py", "test_ar.py", "README.md",
    ],
    "fund": [
        "fund_agent.py", "fund_semantic.yaml", "cube_client.py", "llm_client.py",
        "nl_to_cube.py", "semantic_loader.py", "mcp_server.py",
        "verify_metrics.py", "test_fund.py", "README.md",
    ],
}
PROJECT_DIRS = {
    "sales": os.path.join(BIQA, "cube版销售智能问数"),
    "inventory": os.path.join(BIQA, "cube版库存库龄智能问数"),
    "finance": os.path.join(BIQA, "cube版智能问数"),
    "ar": os.path.join(BIQA, "cube版应收账款智能问数"),
    "fund": os.path.join(BIQA, "cube版资金智能问数"),
}

# 统一 Cube 文件（相对 cube-unified）
CUBE_FILES = [
    "cube/package.json", "cube/cube.js",
    "cube/model/cubes/sales.yml", "cube/model/cubes/inventory.yml",
    "cube/model/cubes/finance.yml", "cube/model/cubes/ar.yml",
    "cube/model/cubes/fund.yml",
    "README.md",
]

DEPLOY_FILES = [
    "deploy/install.sh", "deploy/uninstall.sh",
    "deploy/bi-qa-cube.service",
    "deploy/bi-qa-sales-mcp.service", "deploy/bi-qa-inventory-mcp.service",
    "deploy/bi-qa-finance-mcp.service", "deploy/bi-qa-ar-mcp.service",
    "deploy/bi-qa-fund-mcp.service",
    "deploy/env.example", "deploy/cube.env.example",
    "deploy/Linux部署指南.md",
]

EXECUTABLES = {"deploy/install.sh", "deploy/uninstall.sh"}
SKIP = {"deploy/package.py", "deploy/verify_pkg.py"}
EXCLUDE_DIRS = {"__pycache__", "node_modules", "vendor", "venv", ".git",
                ".cubestore", ".npm-cache", "output", "dev"}
EXCLUDE_FILES = {".env", ".DS_Store", ".env.retired.bak"}
EXCLUDE_SUFFIX = (".pyc", ".pyo", ".log")


def add_file(tar, full, arcname, count_ref):
    # 可执行权限按【包内相对路径】判断（bi-qa/deploy/install.sh → deploy/install.sh）
    rel_key = arcname.split("/", 1)[1] if "/" in arcname else arcname
    if rel_key in EXECUTABLES:
        info = tar.gettarinfo(full, arcname=arcname)
        info.mode = 0o755
        with open(full, "rb") as f:
            tar.addfile(info, f)
    else:
        tar.add(full, arcname=arcname)
    count_ref[0] += 1
    print(f"  + {arcname}")


def main():
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    out_path = os.path.join(BIQA, f"{PKG_NAME}-unified-{stamp}.tar.gz")

    print("=" * 70)
    print("打包统一 Linux 部署包 —— 1 Cube + 4 MCP + 3 页面")
    print("=" * 70)
    print(f"输出: {out_path}\n")

    count = [0]
    missing = []
    with tarfile.open(out_path, "w:gz") as tar:
        # 1) 统一 Cube
        for rel in CUBE_FILES:
            full = os.path.join(ROOT, rel.replace("/", os.sep))
            if not os.path.exists(full):
                missing.append(rel)
                continue
            add_file(tar, full, f"{PKG_NAME}/{rel}", count)

        # 2) 四个项目 Python 侧
        for proj, files in PROJECT_FILES.items():
            src_root = PROJECT_DIRS[proj]
            for fn in files:
                full = os.path.join(src_root, fn)
                if not os.path.exists(full):
                    missing.append(f"{proj}/{fn}")
                    continue
                if fn.endswith(EXCLUDE_SUFFIX):
                    continue
                add_file(tar, full, f"{PKG_NAME}/{proj}/{fn}", count)

        # 3) deploy/（package.py 自己就在 deploy/ 里，直接取本目录文件）
        for rel in DEPLOY_FILES:
            full = os.path.join(HERE, rel.split("/")[-1])
            if not os.path.exists(full):
                missing.append(rel)
                continue
            add_file(tar, full, f"{PKG_NAME}/{rel}", count)

    if missing:
        print(f"\n⚠️ 缺文件 {len(missing)} 个：")
        for m in missing:
            print(f"   - {m}")
        sys.exit(1)

    size_kb = os.path.getsize(out_path) / 1024
    print()
    print("=" * 70)
    print(f"完成：{count[0]} 个文件，{size_kb:.1f} KB")
    print(f"输出：{out_path}")
    print("=" * 70)
    print()
    print("部署到 Linux：")
    print(f"  1. 上传:  scp {os.path.basename(out_path)} user@server:/tmp/")
    print(f"  2. 解压:  tar xzf /tmp/{os.path.basename(out_path)} -C /tmp/")
    print(f"  3. 部署:  cd /tmp/{PKG_NAME} && sudo bash deploy/install.sh")
    print("  只装 Cube + 4 个 MCP 不要页面：WITH_WEB=0 sudo -E bash deploy/install.sh")


if __name__ == "__main__":
    main()
