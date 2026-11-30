# Auto-Ontology（临时分析引擎）源码树

本目录是 Auto-Ontology 在**本仓库内的完整可构建源码树**，包含三部分：

```
upstream/                   上游 NVIDIA 源码（vendored）+ 两处本地改造
├── vendor/ossie-converters/nvidia/   ← 原 git 依赖，已 vendored（11 个文件 / 0.3 MB）
├── pyproject.toml                    ← 依赖改为 path: vendor/ossie-converters/nvidia
├── uv.lock                           ← 重新 lock 过，已无任何 github.com 引用
└── ...（上游 1000+ 文件）

Dockerfile                  覆盖上游：装 patch 包 + COPY patches/ + 构建期打补丁
patches/                    DeepSeek / bge-m3 兼容补丁
.env                        Postgres / embedding / CONNECTION_STRINGS 预置
```

> 上游版本：`NVIDIA/auto-ontology` @ `c4495670947eb7b4616f0dd9900e5ced2a48ca1e`（v1.2.0，Apache-2.0）

## 为什么要 vendored 依赖

上游 `pyproject.toml` 有一条 git 依赖：

```toml
"apache-ossie-nvidia-auto-ontology @ git+https://github.com/apache/ossie-converters.git@cb4b46b...#subdirectory=nvidia"
```

目标部署机 `git` 协议不通（`GnuTLS recv error (-110)`），`uv sync` 卡在这一步，
构建直接失败 —— 三个容器都起不来。把该子包 vendored 进构建上下文、
依赖改成 path 后，**构建过程完全不碰外网**。

同时 `uv.lock` 是在清华源上重新 lock 的，部署机下载 wheel 也走快线。

## 我们改过上游的两处（`patches/apply_local_patches.py`）

1. **`llm_invoke.py`**：默认走 `ChatNVIDIA` 并强制 `response_format=json_schema`，
   DeepSeek 兼容网关返回 `400 This response_format type is unavailable now`
   → 改为 `ChatOpenAI` + `function_calling`。
2. **`vdb/postgres.py`**：向量列写死 `halfvec(2048)`，bge-m3 输出 **1024 维**，
   插入全部失败（日志刷 `inline embed failed`）→ 改为读 `EMBED_DIMENSION`。

> 用 Python 字符串替换而非 `git apply`：上游 `core.autocrlf=true`，磁盘上是 CRLF、
> 补丁是 LF，GNU patch 会报 `different line endings` 拒绝。

## 怎么用

```bash
# 离线准备源码树（不联网），再打包
bash deploy/fetch-auto-ontology.sh
AUTO_ONTOLOGY_DIR=../auto-ontology bash deploy/build-package.sh

# 或直接在源码树上构建镜像
cd ../auto-ontology && docker build -t auto-ontology:latest .
```

## 升级上游时要做的事

```bash
① 更新 deploy/auto-ontology/upstream/（新 commit 的完整树）
② 检查 patches/apply_local_patches.py 的两处替换点是否还在
③ 若依赖有变动，重新 lock：
     cd deploy/auto-ontology/upstream
     uv lock --default-index https://pypi.tuna.tsinghua.edu.cn/simple
④ 重新打包并跑一遍 ingest / 编译验证
```

## 这里放了什么、没放什么

| | 状态 |
|---|---|
| 上游完整源码（含 frontend / helm / mcp / skills） | ✅ vendored 在 `upstream/` |
| 那个 git 依赖的子包 | ✅ vendored 在 `upstream/vendor/ossie-converters/nvidia/` |
| `uv.lock` | ✅ 已改为纯索引 + path 依赖，无外网 git 引用 |
| 构建出来的镜像 | ❌ 走 Release／本机构建 |