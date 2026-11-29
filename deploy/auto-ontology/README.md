# Auto-Ontology 本地叠加层

> **这里不是 Auto-Ontology 的源码**，而是我们对 NVIDIA 开源项目
> [`NVIDIA/auto-ontology`](https://github.com/NVIDIA/auto-ontology) 的**本地改动**。
> 上游源码用 `deploy/fetch-auto-ontology.sh` 按固定 commit 拉取，再把本目录覆盖上去。

## 为什么要单独放一层

Auto-Ontology 是第三方项目（Apache-2.0，约 29 MB / 2100 个文件）。整份拷进本仓库有两个坏处：
体积翻倍、上游升级时无法区分"哪些是上游的、哪些是我们改的"。所以只存**差异**。

## 上游版本

```
仓库    https://github.com/NVIDIA/auto-ontology.git
commit  c4495670947eb7b4616f0dd9900e5ced2a48ca1e   (v1.2.0)
```

## 本目录内容

| 文件 | 说明 |
|---|---|
| `Dockerfile` | 上游 147 行 → 本版 159 行：加装 `patch` 包、`COPY patches/`、构建期执行 `apply_local_patches.py` |
| `patches/apply_local_patches.py` | 幂等补丁脚本，改两处源码（见下） |
| `patches/deepseek-compat.patch` | 同一改动的 .patch 形态，仅用于审计 |
| `.env` | 预置配置：Postgres、embedding（bge-m3 / **1024 维**）、`CONNECTION_STRINGS` |

## 补丁解决的两个问题

接内网模型（非 NVIDIA NIM）时，上游代码有两处会直接不可用：

1. **`llm_invoke.py`**
   默认走 `ChatNVIDIA` 并强制发 `response_format=json_schema`；
   DeepSeek 兼容网关会返回 `400 This response_format type is unavailable now`。
   → 改为 `ChatOpenAI` + `function_calling`。

2. **`vdb/postgres.py`**
   向量列维度写死 `halfvec(2048)`；bge-m3 输出 **1024 维**，插入全部失败
   （日志里刷 `inline embed failed`）。→ 改为读 `EMBED_DIMENSION`。

> 为什么用 Python 脚本而不是 `git apply`：
> 上游仓库 `core.autocrlf=true`，磁盘上是 CRLF 而 `git diff` 产出 LF 补丁，
> GNU patch 会报 `different line endings` 直接拒绝。Python 做字符串替换不受换行符影响。

## 用法

```bash
# 1. 拉上游 + 覆盖本目录
bash deploy/fetch-auto-ontology.sh                      # 默认拉到 ../auto-ontology

# 2. 打包（把引擎一并装进部署包）
AUTO_ONTOLOGY_DIR=../auto-ontology bash deploy/build-package.sh
```

## 已知限制

- 该叠加层**未经上游测试**，升级上游 commit 后必须重新验证 `apply_local_patches.py` 的两个替换点是否还在。
- 目标机若无法访问 github.com，脚本会失败。替代方案见 `docs/部署实施记录.md` §7.1（代理 / 镜像站重写 / 离线镜像传输）。
- 本期**未部署**该引擎（12 个 PRD 指标尚未经业务方验收，先不开第二个可能算错数的入口）。
