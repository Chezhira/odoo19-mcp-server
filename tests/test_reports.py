"""Synthetic control populations. Never connect to a client database."""

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import server as s
from controls import scope

START, END = "2026-01-01", "2026-12-31"


def line(i, **changes):
    row = dict(
        id=i,
        company_id=[1, "A"],
        account_id=[11, "100 Cash"],
        date=START,
        debit=1,
        credit=0,
        amount_residual=1,
        matched_debit_ids=[],
        matched_credit_ids=[],
        move_id=[1, "INV"],
        name="Test",
        partner_id=[3, "Acme"],
        date_maturity=START,
        account_type="asset_receivable",
        reconciled=False,
    )
    return row | changes


@pytest.fixture
def db(monkeypatch):
    data = {
        "account.move.line": [line(1)],
        "account.account": [
            dict(id=11, code="100", company_ids=[1], account_type="asset_cash", name="Cash")
        ],
        "res.partner": [dict(id=3, name="Acme")],
        "res.company": [
            dict(id=i, name=str(i), partner_id=[i + 10, "Partner"], currency_id=[1, "USD"])
            for i in (1, 2)
        ],
        "account.move": [
            dict(
                id=1,
                name="INV",
                company_id=[1, "A"],
                journal_id=[2, "Misc"],
                partner_id=False,
                currency_id=[1, "USD"],
                amount_total=1,
                state="posted",
                date=START,
            )
        ],
    }

    def read(model, method, domain, kwargs=None):
        rows = data[model]
        if model == "account.account":
            assert all(d[0] != "company_id" for d in domain)
        if model == "account.move.line" and any(
            d[0] == "partner_id" and d[2] in (11, 12) for d in domain
        ):
            assert ["partner_id", "=", 13 - scope.get()] in domain
            rows = [r for r in rows if r["company_id"][0] == scope.get()]
        if method == "search_count":
            return len(rows)
        assert method == "search_read"
        start = kwargs.get("offset", 0)
        return [dict(r) for r in rows[start : start + kwargs.get("limit", len(rows))]]

    monkeypatch.setattr(s, "_call", read)
    for kind in ["IC", "VAT"]:
        for i in [1, 2]:
            monkeypatch.delenv(f"ODOO_{kind}_CODES_{i}", raising=False)
    return data


def test_cashflow_no_silent_cap(db):
    db["account.move.line"] = [line(i) for i in range(1, 5002)]
    assert "Net cash movement for period: 5,001.00" in s.get_cashflow_period(START, END, 1)


def test_cash_opening(db):
    db["account.move.line"] = [line(1, date="2025-12-31", debit=10), line(2, debit=0, credit=3)]
    assert "10.00 0.00 3.00 7.00" in " ".join(s.get_cashflow_period(START, END, 1).split())


def test_controls_over_2000(db, monkeypatch):
    db["account.move.line"] = [line(i) for i in range(1, 2002)]
    assert "2,001.00" in s.get_aged_receivables(END, 1)
    assert "2,001.00" in s.get_partner_statement("Acme", END, 1)
    assert "PREVIEW" in s.get_vat_summary(START, END, 1)
    monkeypatch.setenv("ODOO_VAT_CODES_1", "100")
    assert "2,001.00" in s.get_vat_summary(START, END, 1)
    monkeypatch.setenv("ODOO_VAT_CODES_1", "999")
    with pytest.raises(ValueError):
        s.get_vat_summary(START, END, 1)


def test_historical_payment(db):
    db["account.move.line"] = [
        line(1, debit=100, amount_residual=0, matched_credit_ids=[4, 5], reconciled=True)
    ]
    db["account.partial.reconcile"] = [
        dict(
            id=i,
            company_id=[1, "A"],
            max_date=day,
            amount=value,
            debit_move_id=[1, "INV"],
            credit_move_id=[i, "Payment"],
        )
        for i, day, value in [(4, END, 40), (5, "2027-01-15", 60)]
    ]
    assert "60.00" in s.get_aged_receivables(END, 1)
    assert "60.00" in s.get_partner_statement("Acme", END, 1)
    assert "60.00" in s.get_outstanding_items("100", END, 1)
    assert "No outstanding" in s.get_aged_receivables("2027-01-15", 1)
    db["account.partial.reconcile"].pop()
    with pytest.raises(ValueError, match="Missing"):
        s.get_aged_receivables(END, 1)


def test_credit_and_residual_control(db):
    db["account.move.line"] = [
        line(1, debit=0, credit=9, amount_residual=-6, matched_debit_ids=[8])
    ]
    db["account.partial.reconcile"] = [
        dict(id=8, company_id=[1, "A"], max_date=END, amount=3, credit_move_id=[1, "CR"])
    ]
    assert "-6.00" in s.get_aged_receivables(END, 1)
    db["account.move.line"][0]["amount_residual"] = 0
    with pytest.raises(ValueError, match="residual"):
        s.get_aged_receivables(END, 1)


def test_scope_and_limits(db):
    assert "USD" in s.list_companies()
    assert "Cash" in s.search_accounts("100", 1)
    assert "INV" in s.get_journal_entry("INV", 1)
    db["account.move.line"] = [line(1), line(2)]
    assert "PARTIAL" in s.get_account_ledger("100", START, END, 1, 1)
    assert "2.00" in s.get_outstanding_items("100", END, 1, 1)
    assert "2.00" in s.get_account_balance("100", END, 1)
    with pytest.raises(ValueError):
        s.get_account_balance("100", END)
    with pytest.raises(ValueError):
        s.get_trial_balance(START, END, 2)
    assert scope.get() is None


def test_ic(db):
    db["account.move.line"].append(line(2, company_id=[2, "B"], debit=0, credit=0.99))
    assert "0.01" in s.get_intercompany_balance(1, 2, END)
    db["res.company"][1]["currency_id"] = [2, "EUR"]
    with pytest.raises(ValueError, match="currencies"):
        s.get_intercompany_balance(1, 2, END)


def test_dates_and_nonfinite(db):
    with pytest.raises(ValueError):
        s.get_cashflow_period(END, START, 1)
    db["account.move.line"][0]["credit"] = float("nan")
    with pytest.raises(ValueError):
        s.get_cashflow_period(START, END, 1)


def test_credentials(monkeypatch):
    monkeypatch.setattr(s, "ODOO_API", "xmlrpc")
    for key in ["ODOO_DB", "ODOO_USER", "ODOO_PASSWORD"]:
        monkeypatch.setattr(s, key, "test")
    monkeypatch.setattr(s, "ODOO_URL", "http://example.com")
    with pytest.raises(ValueError):
        s._validate_config()
    monkeypatch.setattr(s, "ODOO_URL", "https://example.com")
    with pytest.raises(ValueError):
        s._call("account.move", "write", [])
    monkeypatch.setattr(s, "ODOO_PASSWORD", "")
    with pytest.raises(ValueError):
        s._validate_config()


def test_stdio():
    async def discover():
        config = StdioServerParameters(
            command=sys.executable, args=[str(Path(s.__file__).resolve())]
        )
        async with stdio_client(config) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert len(tools) == 12
                assert next(t for t in tools if t.name == "get_trial_balance").inputSchema[
                    "required"
                ] == ["date_from", "date_to"]

    asyncio.run(discover())


def test_xmlrpc_roundtrip(monkeypatch):
    """Exercise a real local HTTP/XML-RPC exchange through an MCP subprocess."""
    from threading import Thread
    from xmlrpc.server import SimpleXMLRPCRequestHandler, SimpleXMLRPCServer

    class Handler(SimpleXMLRPCRequestHandler):
        rpc_paths = ("/xmlrpc/2/common", "/xmlrpc/2/object")

    calls = []

    def execute(db, uid, password, model, method, args, options):
        assert (db, uid, password, model) == ("test", 9, "demo", "account.move.line")
        assert options["context"]["allowed_company_ids"] == [1]
        assert ["company_id", "=", 1] in args[0]
        calls.append(method)
        if method == "search_count":
            return 1
        return [line(1, debit=125.5)]

    async def invoke(port):
        config = StdioServerParameters(
            command=sys.executable,
            args=[str(Path(s.__file__).resolve())],
            env={
                "ODOO_URL": f"http://127.0.0.1:{port}",
                "ODOO_DB": "test",
                "ODOO_API": "xmlrpc",
                "ODOO_USER": "reader",
                "ODOO_PASSWORD": "demo",
            },
        )
        async with stdio_client(config) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                result = await session.call_tool(
                    "get_account_balance",
                    {"account_code": "100", "as_at_date": END, "company_id": 1},
                )
                assert not result.isError and "125.50" in result.content[0].text

    with SimpleXMLRPCServer(("127.0.0.1", 0), requestHandler=Handler, logRequests=False) as rpc:
        rpc.register_function(
            lambda db, user, password, ctx: 9 if user == "reader" else False, "authenticate"
        )
        rpc.register_function(execute, "execute_kw")
        worker = Thread(target=rpc.serve_forever, daemon=True)
        worker.start()
        try:
            asyncio.run(invoke(rpc.server_address[1]))
        finally:
            rpc.shutdown()
            worker.join()
    assert calls == ["search_count", "search_read", "search_count"]


def test_changed_count(monkeypatch):
    counts = iter([1, 2])
    monkeypatch.setattr(
        s,
        "_call",
        lambda model, method, *args: next(counts) if method == "search_count" else [line(1)],
    )
    with pytest.raises(ValueError, match="changed"):
        s.get_cashflow_period(START, END, 1)


def test_top_and_cutoffs(db):
    from datetime import date, timedelta

    db["account.move.line"] = [
        line(
            i + 1,
            date_maturity=(date.fromisoformat(END) - timedelta(days=d)).isoformat(),
            partner_id=[i + 1, str(i)],
        )
        for i, d in enumerate([0, 1, 30, 31, 60, 61, 90, 91, 120, 121])
    ]
    assert s.get_aged_receivables(END, 1).splitlines()[-1].split()[1:] == [
        "1.00",
        "2.00",
        "2.00",
        "2.00",
        "2.00",
        "1.00",
        "10.00",
    ]
    assert "All partners: 10.00" in s.get_aged_receivables(END, 1, 1)


def test_acceptance_parser():
    from verify_odoo import total

    assert total("header\nTOTAL 1,234.50 1,234.50 0.00", 3) == [1234.5, 1234.5, 0]
    with pytest.raises(ValueError):
        total("No posted items", 3)
