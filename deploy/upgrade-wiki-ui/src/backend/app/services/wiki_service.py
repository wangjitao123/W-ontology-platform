"""wiki 口径知识库 —— 加载 ``wiki/global/*.md``（ktx 风格 frontmatter），提供检索与读取。

文件是唯一事实来源：加口径 = 加一个 md 文件，不改代码。
MCP（MOM/WMS 问数）和前端都通过本服务的 API 消费。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def _find_wiki_dir() -> Path:
    """定位 wiki 目录。

    本地开发：backend/app/services/wiki_service.py → 向上找 <项目根>/wiki/global
    容器部署：/app/app/services/wiki_service.py → 向上找 /app/wiki/global（volume 挂载）
    也可用 WIKI_DIR 环境变量直接指定。
    """
    env = os.environ.get("WIKI_DIR")
    if env:
        return Path(env)
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "wiki" / "global"
        if candidate.is_dir():
            return candidate
    return here.parents[3] / "wiki" / "global"


WIKI_DIR = _find_wiki_dir()

_FRONTMATTER_RE = re.compile(r"^---\n([\s\S]*?)\n---\n?([\s\S]*)$")


@dataclass
class WikiPage:
    path: str                 # 文件绝对路径
    key: str                  # 文件名（不含 .md），也是 API 的 key
    id: str = ""
    title: str = ""
    tags: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    sl_refs: list[str] = field(default_factory=list)
    severity: str = "info"
    usage_mode: str = "auto"
    source: str = ""
    description: str = ""     # frontmatter 里可选的 summary
    content: str = ""         # 正文（不含 frontmatter）

    def to_dict(self, *, with_content: bool = False) -> dict[str, Any]:
        data = {
            "key": self.key,
            "id": self.id,
            "title": self.title,
            "summary": self.description,
            "tags": self.tags,
            "metrics": self.metrics,
            "sl_refs": self.sl_refs,
            "severity": self.severity,
            "usage_mode": self.usage_mode,
            "source": self.source,
        }
        if with_content:
            data["content"] = self.content
        return data


def parse_page(raw: str, path: str, key: str) -> WikiPage:
    """解析 md 文件：YAML frontmatter + 正文。"""
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        # 没有 frontmatter 的文件也收进来（正文当描述），但不参与自动挂载
        return WikiPage(path=path, key=key, title=key, content=raw.strip())
    meta = yaml.safe_load(match.group(1)) or {}
    if not isinstance(meta, dict):
        meta = {}
    return WikiPage(
        path=path,
        key=key,
        id=str(meta.get("id") or ""),
        title=str(meta.get("title") or key),
        tags=[str(t) for t in (meta.get("tags") or []) if str(t).strip()],
        metrics=[str(m).upper() for m in (meta.get("metrics") or []) if str(m).strip()],
        sl_refs=[str(s) for s in (meta.get("sl_refs") or []) if str(s).strip()],
        severity=str(meta.get("severity") or "info"),
        usage_mode=str(meta.get("usage_mode") or "auto"),
        source=str(meta.get("source") or ""),
        description=str(meta.get("summary") or ""),
        content=match.group(2).strip(),
    )


def _search_text(page: WikiPage) -> str:
    """检索文本：key + 标题 + 标签 + 指标 + 正文（照 ktx 的 buildKnowledgeSearchText 思路）。"""
    parts = [page.key, page.title, " ".join(page.tags)]
    if page.metrics:
        parts.append(" ".join(page.metrics))
    parts.append(page.content)
    return "\n".join(parts)


def _bigrams(text: str) -> list[str]:
    """中文按二元组切，拉丁词按整词。用于无分词器时的关键词匹配。"""
    out: list[str] = []
    for chunk in re.findall(r"[\u4e00-\u9fff]+|[A-Za-z0-9_.\-]+", text or ""):
        if re.fullmatch(r"[\u4e00-\u9fff]+", chunk):
            if len(chunk) == 1:
                out.append(chunk)
            else:
                out.extend(chunk[i:i + 2] for i in range(len(chunk) - 1))
        else:
            out.append(chunk.lower())
    return [t for t in out if t.strip()]


def load_all(wiki_dir: Path | None = None) -> dict[str, WikiPage]:
    """加载目录下所有 md，返回 {key: WikiPage}。目录不存在时返回空。"""
    directory = wiki_dir or WIKI_DIR
    pages: dict[str, WikiPage] = {}
    if not directory.is_dir():
        return pages
    for path in sorted(directory.glob("*.md")):
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        pages[path.stem] = parse_page(raw, str(path), path.stem)
    return pages


def search(query: str, limit: int = 5, wiki_dir: Path | None = None) -> list[dict[str, Any]]:
    """关键词检索：tags 精确命中权重最高，其次标题，最后正文。"""
    pages = load_all(wiki_dir)
    tokens = _bigrams(query)
    if not tokens:
        return []

    scored: list[tuple[float, WikiPage]] = []
    for page in pages.values():
        tags_text = " ".join(page.tags)
        title_text = page.title
        full_text = _search_text(page)
        score = 0.0
        for token in tokens:
            if token in tags_text:
                score += 10
            if token in title_text:
                score += 5
            if token in full_text:
                score += 1
        if score > 0:
            # always 的条目略微优先（口径警示比 info 更重要）
            if page.usage_mode == "always":
                score *= 1.2
            scored.append((score, page))

    scored.sort(key=lambda item: (-item[0], item[1].key))
    return [
        {**page.to_dict(), "score": round(score, 1)}
        for score, page in scored[: max(1, min(limit, 50))]
    ]


def read(key: str, wiki_dir: Path | None = None) -> dict[str, Any] | None:
    """按 key（文件名）读完整条目。"""
    key = (key or "").strip()
    if not key:
        return None
    pages = load_all(wiki_dir)
    page = pages.get(key)
    if page is None:
        # 允许用 frontmatter 的 id 读
        page = next((p for p in pages.values() if p.id == key), None)
    return page.to_dict(with_content=True) if page else None


def by_metrics(metric_ids: list[str], *, usage_mode: str | None = None,
               wiki_dir: Path | None = None) -> list[dict[str, Any]]:
    """按指标编号取口径（query_mom/query_wms 自动挂载用）。

    metric_ids 命中 ``metrics`` 字段即返回；``usage_mode`` 非空时再按它过滤
    （自动挂载只取 always）。
    """
    wanted = {str(m).upper() for m in metric_ids if str(m).strip()}
    if not wanted:
        return []
    pages = load_all(wiki_dir)
    hits = [
        page for page in pages.values()
        if wanted & set(page.metrics) and (usage_mode is None or page.usage_mode == usage_mode)
    ]
    # block 最优先，其次 warn，最后 info
    order = {"block": 0, "warn": 1, "info": 2}
    hits.sort(key=lambda p: (order.get(p.severity, 3), p.key))
    return [{**p.to_dict(with_content=True), "severity": p.severity} for p in hits]


def list_pages(wiki_dir: Path | None = None) -> list[dict[str, Any]]:
    """列出全部条目（摘要 + 正文）。

    MCP 用 ``usage_mode=always`` 自动挂载口径时要从正文取摘要，所以带上 content；
    37 个条目总量只有几十 KB，不需要分页。
    """
    pages = load_all(wiki_dir)
    return [page.to_dict(with_content=True) for page in sorted(pages.values(), key=lambda p: p.key)]


_FILENAME_UNSAFE = re.compile(r'[\\/:*?"<>|]')


def _safe_key(key: str) -> str:
    """文件名安全化（去掉路径分隔符和 Windows 非法字符）。"""
    cleaned = _FILENAME_UNSAFE.sub("-", (key or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        raise ValueError("key 不能为空")
    return cleaned[:120]


def _find_page(key: str, wiki_dir: Path | None) -> Path | None:
    """按文件名或 frontmatter id 找文件。"""
    directory = wiki_dir or WIKI_DIR
    key = (key or "").strip()
    if not key:
        return None
    direct = directory / f"{_FILENAME_UNSAFE.sub('-', key)}.md"
    if direct.is_file():
        return direct
    for path in directory.glob("*.md"):
        if path.stem == key:
            return path
        try:
            page = parse_page(path.read_text(encoding="utf-8"), str(path), path.stem)
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if page.id == key:
            return path
    return None


def write_page(key: str, meta: dict[str, Any], content: str,
               wiki_dir: Path | None = None) -> dict[str, Any]:
    """新建或更新一条口径（按 key 定位文件）。

    ``meta`` 里的 ``summary`` 必填（ktx 的 frontmatter 契约），
    ``usage_mode`` 只能是 always/auto/never。
    """
    directory = wiki_dir or WIKI_DIR
    directory.mkdir(parents=True, exist_ok=True)
    safe = _safe_key(key)

    summary = str(meta.get("summary") or "").strip()
    if not summary:
        raise ValueError('frontmatter 字段 "summary" 必填')
    usage_mode = str(meta.get("usage_mode") or "always").strip().lower()
    if usage_mode not in ("always", "auto", "never"):
        raise ValueError('frontmatter 字段 "usage_mode" 只能是 always/auto/never')

    frontmatter: dict[str, Any] = {
        "id": str(meta.get("id") or safe),
        "title": str(meta.get("title") or safe),
        "summary": summary,
        "tags": [str(t) for t in (meta.get("tags") or []) if str(t).strip()],
        "metrics": [str(m).upper() for m in (meta.get("metrics") or []) if str(m).strip()],
        "sl_refs": [str(s) for s in (meta.get("sl_refs") or []) if str(s).strip()],
        "severity": str(meta.get("severity") or "info"),
        "usage_mode": usage_mode,
        "source": str(meta.get("source") or ""),
    }
    body = (content or "").strip()
    text = "---\n" + yaml.safe_dump(frontmatter, allow_unicode=True, sort_keys=False,
                                   default_flow_style=False).strip() + "\n---\n\n" + body + "\n"

    existing = _find_page(safe, directory)
    path = existing or (directory / f"{safe}.md")
    path.write_text(text, encoding="utf-8")
    return parse_page(text, str(path), path.stem).to_dict(with_content=True)


def delete_page(key: str, wiki_dir: Path | None = None) -> bool:
    """删除一条口径。找不到返回 False。"""
    path = _find_page(key, wiki_dir)
    if path is None:
        return False
    path.unlink()
    return True
