"""Cube 指标层客户端。

Cube 的查询是**异步**的：POST /load 可能返回 `{"error":"Continue wait"}`，
表示查询已入队；客户端必须**重发同一个请求**（Cube 按查询哈希去重），
直到拿到结果或真实错误。这里封装了这个重试循环。

失败语义：
    - 数据源不可达（如 connect ETIMEDOUT）会被原样抛出，不做"假装有数"的兜底
    - 超时、鉴权失败都给出明确原因码
"""
from __future__ import annotations

import logging
import time
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


class CubeError(Exception):
    """Cube 调用失败。reason 是机器可读原因码。"""

    def __init__(self, reason: str, message: str) -> None:
        self.reason = reason
        self.message = message
        super().__init__(f"{reason}: {message}")


class CubeClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_secret: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.base_url = (base_url or settings.CUBE_API_URL or "").rstrip("/")
        self.api_secret = api_secret or settings.CUBE_API_SECRET or ""
        self.timeout = timeout or settings.CUBE_TIMEOUT_SECONDS

    # ── 基础设施 ────────────────────────────────────────────
    def _headers(self) -> dict[str, str]:
        # Cube 生产模式（CUBEJS_DEV_MODE=false）校验 JWT（HS256，用 CUBEJS_API_SECRET）；
        # 开发模式不校验但接受任意 Authorization。签 JWT 兼容两种模式。
        from jose import jwt

        now = int(time.time())
        token = jwt.encode(
            {"sub": "ontology-ask", "iat": now, "exp": now + 300},
            self.api_secret or "unified-cube-local-dev-secret-change-me",
            algorithm="HS256",
        )
        return {"Authorization": token, "Content-Type": "application/json"}

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        import httpx

        if not self.base_url:
            raise CubeError("not_configured", "未配置 CUBE_API_URL")
        url = f"{self.base_url}{path}"
        try:
            resp = httpx.post(
                url, json=payload, headers=self._headers(), timeout=self.timeout,
            )
        except Exception as e:  # noqa: BLE001
            raise CubeError("unreachable", f"连接 Cube 失败：{e}") from None

        if resp.status_code == 401:
            raise CubeError("unauthorized", "Cube 鉴权失败，检查 CUBE_API_SECRET")
        if resp.status_code >= 500:
            raise CubeError("server_error", f"Cube 返回 {resp.status_code}")

        try:
            return resp.json()
        except Exception:  # noqa: BLE001
            raise CubeError("bad_response", f"Cube 返回非 JSON（{resp.status_code}）") from None

    def _get(self, path: str) -> dict[str, Any]:
        import httpx

        if not self.base_url:
            raise CubeError("not_configured", "未配置 CUBE_API_URL")
        try:
            resp = httpx.get(
                f"{self.base_url}{path}", headers=self._headers(), timeout=self.timeout,
            )
        except Exception as e:  # noqa: BLE001
            raise CubeError("unreachable", f"连接 Cube 失败：{e}") from None
        if resp.status_code == 401:
            raise CubeError("unauthorized", "Cube 鉴权失败，检查 CUBE_API_SECRET")
        try:
            return resp.json()
        except Exception:  # noqa: BLE001
            raise CubeError("bad_response", f"Cube 返回非 JSON（{resp.status_code}）") from None

    # ── 元数据 ──────────────────────────────────────────────
    def fetch_meta(self, *, include_datasets: bool = False) -> dict[str, Any]:
        """拉取全部 cube 的指标/维度定义。

        Cube 会为每个业务 cube 自动生成一个 `ds_<view>__<cube>` 数据集视图
        （dimensions 为空、只镜像 measures）。默认过滤掉它们，避免污染目录。
        """
        meta = self._get("/cubejs-api/v1/meta")
        cubes = meta.get("cubes") or []
        if not include_datasets:
            cubes = [c for c in cubes if not str(c.get("name", "")).startswith("ds_")]
        return {"cubes": cubes}

    def list_cubes(self, *, include_datasets: bool = False) -> list[dict[str, Any]]:
        meta = self.fetch_meta(include_datasets=include_datasets)
        out = []
        for c in meta.get("cubes") or []:
            out.append({
                "name": c.get("name"),
                "title": c.get("title") or c.get("name"),
                "description": c.get("description") or "",
                "measures": [
                    {
                        "name": m.get("name"),
                        "title": m.get("title") or m.get("name"),
                        "type": m.get("type"),
                        "description": m.get("description") or "",
                        # YAML 里写的 meta（unit / owner / prd / synonyms / caveat…）
                        # 原样带出来：问数回答要显示单位（65.76 还是 65.76%），
                        # 也要能引用口径来源。
                        "meta": m.get("meta") or {},
                    }
                    for m in (c.get("measures") or [])
                ],
                "dimensions": [
                    {
                        "name": d.get("name"),
                        "title": d.get("title") or d.get("name"),
                        "type": d.get("type"),
                        "description": d.get("description") or "",
                        "meta": d.get("meta") or {},
                    }
                    for d in (c.get("dimensions") or [])
                ],
            })
        return out

    # ── 查询 ────────────────────────────────────────────────
    def load(self, query: dict[str, Any]) -> dict[str, Any]:
        """执行一次 Cube 查询，处理 `Continue wait` 重试。

        返回 Cube 原始响应（含 data / annotation）。
        """
        deadline = time.monotonic() + settings.CUBE_QUERY_WAIT_SECONDS
        attempt = 0
        while True:
            attempt += 1
            payload = {"query": query}
            resp = self._post("/cubejs-api/v1/load", payload)

            err = resp.get("error")
            if err and str(err).strip().lower() == "continue wait":
                if time.monotonic() > deadline:
                    raise CubeError(
                        "query_timeout",
                        f"Cube 查询超过 {settings.CUBE_QUERY_WAIT_SECONDS}s 仍未完成",
                    )
                time.sleep(1.0)
                continue

            if err:
                # 数据源不可达、SQL 错误等都会走到这里。原样上报，不伪造结果。
                raise CubeError("query_failed", str(err))

            return resp


class GatewayCubeClient:
    """通过 adg 数据权限网关查 Cube（认人 → 表级准入 → 转发 → 出口脱敏 → 审计）。

    与直连 ``CubeClient`` 的区别：
    - 请求头带 SSO/dev token，网关 ``resolve_claims`` 决定该身份可见的表/行/列；
    - 表级/行级过滤在网关执行，本端不拼权限条件；
    - 返回 adg 响应 ``{data, decision, masked_columns, policy_version, ...}``。
      ``ask_service`` 只消费 ``data``，与直连 Cube 响应兼容。

    ⚠️ 元数据接口（list_cubes/fetch_meta）**不走网关**：网关 ``/v1/cube/meta``
    只返回受策略过滤后的 members（无 title/meta），而问数需要完整 title/unit/synonyms。
    元数据继续走直连 CubeClient（属管理用途，不暴露业务行数据）。

    ⚠️ Cube 异步 ``Continue wait``：adg 的 cube_client.load 目前**不重试**
    ``Continue wait``，会把它当 empty 返回。本地 dev 查询通常不触发；若线上
    遇到空结果可疑，需在 adg 侧补 Continue wait 重试（见阶段2步骤2）。
    """

    def __init__(
        self,
        token: str,
        gateway_url: str | None = None,
        agent_id: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.token = token
        self.base_url = (gateway_url or settings.ADG_GATEWAY_URL or "").rstrip("/")
        self.agent_id = agent_id or settings.ADG_AGENT_ID
        self.timeout = timeout or settings.ADG_GATEWAY_TIMEOUT_SECONDS

    def load(self, query: dict[str, Any]) -> dict[str, Any]:
        """走网关执行一次 Cube 查询。返回 adg 响应（含 data/decision/...）。"""
        import httpx

        if not self.base_url:
            raise CubeError("not_configured", "未配置 ADG_GATEWAY_URL")
        if not self.token:
            raise CubeError("unauthorized", "走权限网关需要 token，但未提供")

        url = f"{self.base_url}/v1/cube/load"
        # adg 约定：裸 token（不加 Bearer）或 dev 令牌；Dify/前端透传可能带 "Bearer " 前缀，剥掉以免被 adg 当 JWT
        raw_token = self.token.removeprefix("Bearer ").strip()
        headers = {
            "Authorization": raw_token,
            "Content-Type": "application/json",
        }
        body = {"query": query, "agent_id": self.agent_id}
        try:
            resp = httpx.post(url, json=body, headers=headers, timeout=self.timeout)
        except Exception as e:  # noqa: BLE001
            raise CubeError("unreachable", f"连接权限网关失败：{e}") from None

        if resp.status_code == 401:
            raise CubeError("unauthorized", "权限网关鉴权失败：token 缺失/无效/过期")
        if resp.status_code == 403:
            # 网关拒绝（未匹配可访问表/默认拒绝/角色无 query 动作）——权限决策，非错误
            try:
                detail = resp.json().get("detail") or "查询被权限网关拒绝"
            except Exception:  # noqa: BLE001
                detail = "查询被权限网关拒绝"
            raise CubeError("forbidden", str(detail))
        if resp.status_code == 502:
            raise CubeError("upstream_error", "权限网关上游 Cube 查询失败")
        if resp.status_code == 503:
            raise CubeError("upstream_unavailable", "权限网关上游不可用或审计写入失败")
        if resp.status_code >= 500:
            raise CubeError("server_error", f"权限网关返回 {resp.status_code}")

        try:
            return resp.json()
        except Exception:  # noqa: BLE001
            raise CubeError("bad_response", f"权限网关返回非 JSON（{resp.status_code}）") from None


def _is_ontology_jwt(token: str) -> bool:
    """token 是 ontology 自己签的 JWT（管理端 admin/bonc 登录态）→ True。

    管理端是管理员特权，直连 Cube（不走 adg）；终端用户（Dify 透传 SSO token）
    走 adg 治理。ontology JWT 用 SECRET_KEY + HS256 签（core/security.py），
    SSO token / dev token 用不同 secret → 验签失败 → False。
    """
    if not token:
        return False
    raw = token.removeprefix("Bearer ").strip()
    try:
        from jose import jwt

        jwt.decode(raw, settings.SECRET_KEY, algorithms=["HS256"])
        return True
    except Exception:  # noqa: BLE001
        return False


def query_client(user_token: str | None) -> "CubeClient | GatewayCubeClient":
    """问数数据查询的客户端工厂。

    - 配了 ``ADG_GATEWAY_URL`` 且带 token 且**非 ontology 自身 JWT** → 走权限网关（受治理）；
    - 否则（无 token / ontology 管理端 JWT）→ 直连 Cube（特权，无 adg 治理）。

    管理端（admin/bonc 登录态 ontology JWT）是管理员特权，直连 Cube；
    终端用户（Dify 透传 SSO token）走 adg。
    只用于数据查询（load）。元数据（list_cubes）始终用直连 ``CubeClient()``。
    """
    if user_token and settings.ADG_GATEWAY_URL and not _is_ontology_jwt(user_token):
        return GatewayCubeClient(token=user_token)
    return CubeClient()
