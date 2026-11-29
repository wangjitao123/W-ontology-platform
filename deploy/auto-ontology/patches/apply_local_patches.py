#!/usr/bin/env python3
"""把本地兼容补丁应用到 Auto-Ontology 源码。

## 为什么不用 .patch 文件

`git diff` 生成的是 LF 补丁，但本仓库 `core.autocrlf=true`，磁盘上所有文件是 CRLF。
GNU patch 见到这种不一致会直接报 "different line endings" 并拒绝应用。
用 Python 做字符串替换则不受换行符影响，也不需要镜像里装 git。

`deepseek-compat.patch` 仍然保留，用途是**审计**：
    git apply --reverse --check patches/deepseek-compat.patch
能验证"补丁内容与源码当前状态是否一致"。

## 要修的两处

1. `auto_ontology/utils/llm_invoke.py`
   DeepSeek 必须走 `ChatOpenAI` + `function_calling`。
   默认的 `ChatNVIDIA` 只会发 `response_format=json_schema`，
   DeepSeek 直接返回 400 `This response_format type is unavailable now`。

2. `auto_ontology/vdb/postgres.py`
   向量维度改成读 `EMBED_DIMENSION`（默认 2048）。
   bge-m3 输出 1024 维，写进 `halfvec(2048)` 会维度不匹配，导致**每一条向量都插入失败**，
   表现为日志里刷 "inline embed failed"，语义层等于没建。

## 幂等

每处都先检查特征字符串。已经打过的直接跳过，所以可以重复执行。
打完做一次替换计数，任何一处没成功就退出码 1 —— 让镜像构建失败，
而不是等到运行时报 "LLM failed to produce a response" 才去查。
"""
from __future__ import annotations

import sys
from pathlib import Path

# Windows 控制台默认是 GBK，打中文/符号会 UnicodeEncodeError。
# 构建镜像时（Linux/UTF-8）本不需要，但为了本地也能直接跑，统一强制 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass

# 允许从任意根目录执行（构建时默认 /app，测试时传参）
APP_ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "/app")

LLM_INVOKE = APP_ROOT / "auto_ontology" / "utils" / "llm_invoke.py"
VDB_POSTGRES = APP_ROOT / "auto_ontology" / "vdb" / "postgres.py"


def read(path: Path) -> str:
    # newline="" 关闭换行符转换，读进来是什么就是什么
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def write(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def nl_of(text: str) -> str:
    """沿用文件自己的换行符，避免混入 LF 造成 diff 噪声。"""
    return "\r\n" if "\r\n" in text else "\n"


def patch_llm_invoke() -> str:
    if not LLM_INVOKE.is_file():
        raise SystemExit(f"[patch] 找不到 {LLM_INVOKE}")

    text = read(LLM_INVOKE)
    nl = nl_of(text)
    changed: list[str] = []

    # ── 1) _build_client：DeepSeek 也走 ChatOpenAI ──
    old_cond = '    if model.startswith(("openai/", "azure/", "aws/")):'
    new_cond = (
        '    # DeepSeek 讲 OpenAI 兼容协议，但 ChatNVIDIA 不支持'
        ' with_structured_output(method="json_mode")，'
        f"{nl}"
        "    # 它会一直发 response_format=json_schema，DeepSeek 直接 400。"
        f"{nl}"
        '    if model.startswith(("openai/", "azure/", "aws/"))'
        f' or "deepseek" in (base_url or "").lower():'
    )
    if "deepseek" in (text.split("def _build_client", 1)[-1].split("def ")[0]):
        pass  # 已经打过
    elif old_cond in text:
        text = text.replace(old_cond, new_cond, 1)
        changed.append("_build_client 条件")

    # ── 2) _structured_output_kwargs：DeepSeek 用 function_calling ──
    old_kw = (
        '    if _is_claude(llm):' + nl
        + '        return {"method": "function_calling", "tool_choice": None}' + nl
        + "    return {}"
    )
    new_kw = (
        '    if _is_claude(llm):' + nl
        + '        return {"method": "function_calling", "tool_choice": None}' + nl
        + "    # DeepSeek 只支持 response_format=json_object，不支持 json_schema；" + nl
        + "    # 而 json_mode 会把 schema 塞进提示词，模型会把 schema 里的 type 抄进输出，" + nl
        + '    # 目标模型又是 extra="forbid"，于是报 Extra inputs are not permitted。' + nl
        + "    # 用 tools/function_calling 做结构化输出最稳。" + nl
        + '    _base = str(getattr(llm, "base_url", "") or getattr(llm, "openai_api_base", "") or "")' + nl
        + '    _model = str(getattr(llm, "model", "") or getattr(llm, "model_name", "") or "")' + nl
        + '    if "deepseek" in _base.lower() or "deepseek" in _model.lower():' + nl
        + '        return {"method": "function_calling"}' + nl
        + "    return {}"
    )
    if "_structured_output_kwargs" in text and old_kw in text:
        text = text.replace(old_kw, new_kw, 1)
        changed.append("_structured_output_kwargs 分支")

    write(LLM_INVOKE, text)
    return ", ".join(changed) if changed else "已是目标状态"


def patch_vdb_postgres() -> str:
    if not VDB_POSTGRES.is_file():
        raise SystemExit(f"[patch] 找不到 {VDB_POSTGRES}")

    text = read(VDB_POSTGRES)
    nl = nl_of(text)

    if "EMBED_DIMENSION" in text:
        return "已是目标状态"

    old = '        self.vector_size: Optional[int] = kwargs.get("vector_size", 2048)'
    new = nl.join([
        "        # 向量维度必须和 embedding 模型一致。2048 是默认 NVIDIA 模型的宽度；",
        "        # 换 bge-m3（1024 维）等模型时必须显式配置，否则列比向量宽，",
        "        # **每一条向量插入都会因维度不匹配失败**（日志表现为 inline embed failed）。",
        '        self.vector_size: Optional[int] = kwargs.get("vector_size") or int(',
        '            os.environ.get("EMBED_DIMENSION", "2048")',
        "        )",
    ])
    if old not in text:
        raise SystemExit("[patch] vdb/postgres.py 里找不到 vector_size 默认值那一行，补丁脚本需要更新")

    text = text.replace(old, new, 1)
    if "import os" not in text.split("class ")[0]:
        raise SystemExit("[patch] vdb/postgres.py 缺 import os，无法读取 EMBED_DIMENSION")
    write(VDB_POSTGRES, text)
    return "vector_size 改为可配"


def main() -> int:
    print("[patch] 应用 Auto-Ontology 本地兼容补丁（幂等）")
    a = patch_llm_invoke()
    b = patch_vdb_postgres()
    print(f"[patch]   llm_invoke.py   : {a}")
    print(f"[patch]   vdb/postgres.py : {b}")

    # 结果自检：两处特征都必须存在
    llm_text = read(LLM_INVOKE)
    pg_text = read(VDB_POSTGRES)
    ok = (
        'if "deepseek" in _base.lower()' in llm_text
        and 'or "deepseek" in (base_url or "").lower()' in llm_text
        and "EMBED_DIMENSION" in pg_text
    )
    if not ok:
        print("[patch] ✗ 自检失败：补丁未完整应用", file=sys.stderr)
        return 1
    print("[patch] ✓ 自检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
