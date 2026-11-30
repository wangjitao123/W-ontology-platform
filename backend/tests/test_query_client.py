"""query_client 工厂：区分 ontology 管理端 JWT（特权直连 Cube）与 SSO/dev token（走 adg）。

管理端 admin/bonc 登录态是 ontology 自己签的 JWT（SECRET_KEY + HS256），
管理员特权直连 Cube；终端用户（Dify 透传 SSO token）/ dev token 走 adg 治理。
"""
from app.config import settings
from app.core.security import create_access_token
from app.services.metrics_cube import (
    CubeClient,
    GatewayCubeClient,
    _is_ontology_jwt,
    query_client,
)
from jose import jwt


def test_ontology_jwt_is_ontology():
    t = create_access_token("admin")
    assert _is_ontology_jwt(t) is True
    assert _is_ontology_jwt(f"Bearer {t}") is True


def test_dev_token_not_ontology():
    assert _is_ontology_jwt("dev:u9001:plant_a_manager") is False


def test_sso_jwt_not_ontology():
    # SSO token 用不同 secret 签 → ontology 验签失败
    sso = jwt.encode({"sub": "u1"}, "another-secret", algorithm="HS256")
    assert _is_ontology_jwt(sso) is False


def test_empty_not_ontology():
    assert _is_ontology_jwt("") is False


def test_query_client_ontology_jwt_direct(monkeypatch):
    """管理端 ontology JWT → 直连 Cube（即使配了 ADG_GATEWAY_URL）。"""
    monkeypatch.setattr(settings, "ADG_GATEWAY_URL", "http://adg")
    t = create_access_token("admin")
    client = query_client(t)
    assert isinstance(client, CubeClient)
    assert not isinstance(client, GatewayCubeClient)


def test_query_client_dev_token_via_gateway(monkeypatch):
    """dev token → 走 adg（治理）。"""
    monkeypatch.setattr(settings, "ADG_GATEWAY_URL", "http://adg")
    client = query_client("dev:u9001:plant_a_manager")
    assert isinstance(client, GatewayCubeClient)


def test_query_client_sso_token_via_gateway(monkeypatch):
    """SSO token（非 ontology JWT）→ 走 adg。"""
    monkeypatch.setattr(settings, "ADG_GATEWAY_URL", "http://adg")
    sso = jwt.encode({"sub": "u1"}, "sso-secret", algorithm="HS256")
    client = query_client(sso)
    assert isinstance(client, GatewayCubeClient)


def test_query_client_no_token_direct(monkeypatch):
    """无 token → 直连 Cube。"""
    monkeypatch.setattr(settings, "ADG_GATEWAY_URL", "http://adg")
    client = query_client(None)
    assert isinstance(client, CubeClient)


def test_gateway_client_strips_bearer(monkeypatch):
    """GatewayCubeClient.load 剥 Bearer 前缀（adg 约定裸 token；Dify 透传 Bearer 不剥会被 adg 当 JWT → 401）。"""
    import httpx

    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": [], "decision": "empty"}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["headers"] = headers
        return FakeResp()

    monkeypatch.setattr(httpx, "post", fake_post)
    client = GatewayCubeClient("Bearer dev:u9001:test_role_01", gateway_url="http://adg")
    client.load({"measures": ["wip_prod_order.count"]})
    assert captured["headers"]["Authorization"] == "dev:u9001:test_role_01"


def test_gateway_client_keeps_bare_token(monkeypatch):
    """裸 token（无 Bearer 前缀）原样发送。"""
    import httpx

    captured = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": [], "decision": "empty"}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["headers"] = headers
        return FakeResp()

    monkeypatch.setattr(httpx, "post", fake_post)
    client = GatewayCubeClient("dev:u9001:test_role_01", gateway_url="http://adg")
    client.load({"measures": ["wip_prod_order.count"]})
    assert captured["headers"]["Authorization"] == "dev:u9001:test_role_01"


def test_cube_client_headers_signs_jwt():
    """CubeClient._headers 签 HS256 JWT（Cube 生产模式 CUBEJS_DEV_MODE=false 校验 JWT）。"""
    client = CubeClient(api_secret="test-secret")
    headers = client._headers()
    token = headers["Authorization"]
    payload = jwt.decode(token, "test-secret", algorithms=["HS256"])
    assert payload["sub"] == "ontology-ask"
    assert "iat" in payload
    assert "exp" in payload
    assert payload["exp"] > payload["iat"]
