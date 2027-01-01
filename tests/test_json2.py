import json
from decimal import Decimal

import httpx
import pytest
import server as s


@pytest.fixture
def api(monkeypatch):
    for key, value in dict(
        ODOO_API="json2",
        ODOO_URL="https://odoo.example",
        ODOO_DB="ledger",
        ODOO_API_KEY="synthetic",
        ODOO_PASSWORD=None,
        ODOO_USER=None,
    ).items():
        monkeypatch.setattr(s, key, value)

    def setup(handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(s._connections, "http", client, raising=False)

    return setup


def test_request(api):
    def respond(request):
        assert request.headers["X-Odoo-Database"] == "ledger"
        if request.url.path == "/web/version":
            assert "authorization" not in request.headers
            return httpx.Response(200, json={"version_info": [19, 0]})
        assert request.headers["Authorization"] == "bearer synthetic"
        assert request.url.path == "/json/2/account.move.line/search_read"
        assert request.method == "POST"
        assert json.loads(request.content) == dict(
            domain=[["company_id", "=", 2]],
            fields=["debit"],
            offset=1000,
            limit=500,
            order="id asc",
            context=dict(allowed_company_ids=[2], active_test=False),
        )
        return httpx.Response(200, content=b'[{"debit":0.01}]')

    api(respond)
    assert s.odoo_major_version() == 19
    token = s.scope.set(2)
    try:
        assert s._call(
            "account.move.line",
            "search_read",
            [["company_id", "=", 2]],
            dict(fields=["debit"], limit=500, order="id asc", offset=1000),
        ) == [{"debit": Decimal("0.01")}]
    finally:
        s.scope.reset(token)


@pytest.mark.parametrize("status", [302, 401, 403, 500])
def test_fail_closed(api, monkeypatch, status):
    monkeypatch.setattr(s, "_get_models", lambda: pytest.fail("Unexpected fallback"))

    def respond(request):
        return httpx.Response(
            status, headers={"Location": "https://elsewhere.example"}, text="confidential"
        )

    api(respond)
    with pytest.raises(RuntimeError, match=str(status)) as e:
        s._call("account.move", "search_count", [])
    assert "confidential" not in str(e.value)


@pytest.mark.parametrize(
    "method,data",
    [("search_count", True), ("search_count", -1), ("search_read", {}), ("search_read", [False])],
)
def test_response_type(api, method, data):
    api(lambda req: httpx.Response(200, json=data))
    with pytest.raises(ValueError):
        s._call("account.move", method, [])


def test_bad_config(api, monkeypatch):
    monkeypatch.setattr(s, "ODOO_API_KEY", "")
    with pytest.raises(ValueError, match="ODOO_API_KEY"):
        s._validate_config()
    monkeypatch.setattr(s, "ODOO_API", "invalid")
    with pytest.raises(ValueError, match="xmlrpc"):
        s._validate_config()
