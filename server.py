"""
Odoo GL MCP Server
==================
Exposes Third Man Group's Odoo 19 general ledger as MCP tools.
Supports multi-company via company_id filter on all queries.

Tools:
  - list_companies          → all companies in the DB
  - get_trial_balance       → account balances for a period
  - get_account_ledger      → journal items for one account
  - search_accounts         → find accounts by code or name
  - get_journal_entry       → full detail for one move (by name or id)
  - get_account_balance     → single account balance (quick lookup)
  - get_outstanding_items   → unreconciled items on an account

Transport: stdio (for Claude Desktop / Claude Code)
"""

import os
import xmlrpc.client
from datetime import date, datetime
from typing import Optional

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv()

ODOO_URL      = os.getenv("ODOO_URL",      "https://your-odoo.example.com")
ODOO_DB       = os.getenv("ODOO_DB",       "your_db")
ODOO_USER     = os.getenv("ODOO_USER",     "admin")
ODOO_PASSWORD = os.getenv("ODOO_PASSWORD", "admin")

# ---------------------------------------------------------------------------
# XML-RPC connection (lazy singletons)
# ---------------------------------------------------------------------------

_uid: Optional[int] = None
_models = None


def _get_uid() -> int:
    global _uid
    if _uid is None:
        common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common")
        _uid = common.authenticate(ODOO_DB, ODOO_USER, ODOO_PASSWORD, {})
        if not _uid:
            raise RuntimeError(
                "Odoo authentication failed — check ODOO_URL, ODOO_DB, "
                "ODOO_USER, ODOO_PASSWORD in your .env"
            )
    return _uid


def _get_models():
    global _models
    if _models is None:
        _models = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/object")
    return _models


def _call(model: str, method: str, domain: list, kwargs: dict = None) -> list:
    """Thin wrapper around models.execute_kw."""
    if kwargs is None:
        kwargs = {}
    return _get_models().execute_kw(
        ODOO_DB, _get_uid(), ODOO_PASSWORD,
        model, method, [domain], kwargs
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _company_domain(company_id: Optional[int]) -> list:
    return [["company_id", "=", company_id]] if company_id else []


def _date_domain(date_from: Optional[str], date_to: Optional[str],
                 field: str = "date") -> list:
    domain = []
    if date_from:
        domain.append([field, ">=", date_from])
    if date_to:
        domain.append([field, "<=", date_to])
    return domain


def _fmt(val) -> str:
    """Format floats cleanly."""
    if isinstance(val, float):
        return f"{val:,.2f}"
    return str(val)


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "odoo-gl",
    instructions=(
        "General Ledger tools for Third Man Group's Odoo 19 instance. "
        "Supports multi-company queries via company_id. "
        "Start with list_companies to get company ids."
    ),
)


# ---------------------------------------------------------------------------
# Tool 1: list_companies
# ---------------------------------------------------------------------------

@mcp.tool()
def list_companies() -> str:
    """
    List all companies in the Odoo database.
    Returns id, name, and currency for each company.
    Use the returned id as company_id in other tools.
    """
    records = _call(
        "res.company", "search_read", [],
        {"fields": ["id", "name", "currency_id"], "order": "id asc"}
    )
    if not records:
        return "No companies found."
    lines = ["id  | name | currency"]
    lines.append("-" * 50)
    for r in records:
        ccy = r["currency_id"][1] if r["currency_id"] else "—"
        lines.append(f"{r['id']:<4}| {r['name']:<30}| {ccy}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 2: search_accounts
# ---------------------------------------------------------------------------

@mcp.tool()
def search_accounts(
    query: str,
    company_id: Optional[int] = None,
    account_type: Optional[str] = None,
) -> str:
    """
    Search the chart of accounts by code prefix or name keyword.

    Args:
        query:        Account code prefix (e.g. "121") or name keyword
                      (e.g. "receivable"). Case-insensitive.
        company_id:   Filter to one company (use list_companies to get ids).
                      Omit for all companies.
        account_type: Optional Odoo account type filter, e.g. "asset_receivable",
                      "liability_payable", "income", "expense".

    Returns a table of matching accounts with id, code, name, type.
    """
    domain: list = []

    if query:
        domain.append("|")
        domain.append(["code", "=ilike", f"{query}%"])
        domain.append(["name", "ilike", query])

    if company_id:
        domain.append(["company_id", "=", company_id])

    if account_type:
        domain.append(["account_type", "=", account_type])

    records = _call(
        "account.account", "search_read", domain,
        {
            "fields": ["id", "code", "name", "account_type", "company_id"],
            "order": "code asc",
            "limit": 60,
        }
    )
    if not records:
        return f"No accounts found matching '{query}'."

    lines = [f"{'id':<6} {'code':<12} {'name':<40} {'type':<25} company"]
    lines.append("-" * 100)
    for r in records:
        co = r["company_id"][1] if r["company_id"] else "—"
        lines.append(
            f"{r['id']:<6} {r['code']:<12} {r['name'][:38]:<40} "
            f"{r['account_type']:<25} {co}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 3: get_trial_balance
# ---------------------------------------------------------------------------

@mcp.tool()
def get_trial_balance(
    date_from: str,
    date_to: str,
    company_id: Optional[int] = None,
    account_code_prefix: Optional[str] = None,
) -> str:
    """
    Return a trial balance: debit total, credit total, and net balance
    per account for the specified period.

    Args:
        date_from:            Period start date, format YYYY-MM-DD.
        date_to:              Period end date, format YYYY-MM-DD.
        company_id:           Filter to one company. Omit for all companies.
        account_code_prefix:  Optional — restrict to accounts whose code starts
                              with this prefix (e.g. "12" for all assets,
                              "41" for revenue).

    Returns:
        Columnar report: code | name | debit | credit | balance
    """
    domain: list = [
        ["date", ">=", date_from],
        ["date", "<=", date_to],
        ["parent_state", "=", "posted"],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])
    if account_code_prefix:
        domain.append(["account_id.code", "=like", f"{account_code_prefix}%"])

    lines_data = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": [
                "account_id", "debit", "credit",
                "company_id", "currency_id"
            ],
            "limit": 5000,
        }
    )

    if not lines_data:
        return f"No posted journal items found for {date_from} → {date_to}."

    # Aggregate by account
    totals: dict = {}
    for line in lines_data:
        acc_id   = line["account_id"][0]
        acc_name = line["account_id"][1]
        if acc_id not in totals:
            totals[acc_id] = {"code": "", "name": acc_name, "dr": 0.0, "cr": 0.0}
        totals[acc_id]["dr"] += line["debit"]
        totals[acc_id]["cr"] += line["credit"]

    # Fetch account codes
    acc_ids = list(totals.keys())
    acc_records = _call(
        "account.account", "search_read",
        [["id", "in", acc_ids]],
        {"fields": ["id", "code"]}
    )
    for r in acc_records:
        if r["id"] in totals:
            totals[r["id"]]["code"] = r["code"]

    # Sort by code, build output
    rows = sorted(totals.values(), key=lambda x: x["code"])
    out = [
        f"\nTrial Balance  {date_from} → {date_to}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        "",
        f"{'Code':<14} {'Account Name':<42} {'Debit':>16} {'Credit':>16} {'Balance':>16}",
        "-" * 108,
    ]
    grand_dr = grand_cr = 0.0
    for r in rows:
        bal = r["dr"] - r["cr"]
        out.append(
            f"{r['code']:<14} {r['name'][:40]:<42} "
            f"{_fmt(r['dr']):>16} {_fmt(r['cr']):>16} {_fmt(bal):>16}"
        )
        grand_dr += r["dr"]
        grand_cr += r["cr"]

    out.append("-" * 108)
    grand_bal = grand_dr - grand_cr
    out.append(
        f"{'TOTAL':<14} {'':<42} "
        f"{_fmt(grand_dr):>16} {_fmt(grand_cr):>16} {_fmt(grand_bal):>16}"
    )
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 4: get_account_ledger
# ---------------------------------------------------------------------------

@mcp.tool()
def get_account_ledger(
    account_code: str,
    date_from: str,
    date_to: str,
    company_id: Optional[int] = None,
    limit: int = 200,
) -> str:
    """
    Return all posted journal items for a single account in date order.
    Equivalent to the GL drill-down in Odoo's General Ledger report.

    Args:
        account_code:  Exact account code, e.g. "12700001".
        date_from:     Period start, YYYY-MM-DD.
        date_to:       Period end, YYYY-MM-DD.
        company_id:    Filter to one company. Omit for all.
        limit:         Max rows to return (default 200).

    Returns:
        Columnar ledger with running balance.
    """
    domain: list = [
        ["account_id.code", "=", account_code],
        ["date", ">=", date_from],
        ["date", "<=", date_to],
        ["parent_state", "=", "posted"],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": [
                "date", "move_id", "name", "partner_id",
                "debit", "credit", "amount_currency", "currency_id",
                "reconciled", "full_reconcile_id"
            ],
            "order": "date asc, id asc",
            "limit": limit,
        }
    )

    if not records:
        return f"No posted items found on account {account_code} for {date_from} → {date_to}."

    # Header
    out = [
        f"\nGL Ledger  |  Account: {account_code}  |  {date_from} → {date_to}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        "",
        f"{'Date':<12} {'Journal Entry':<20} {'Description':<35} {'Partner':<22} "
        f"{'Debit':>14} {'Credit':>14} {'Balance':>14} {'Rec':>5}",
        "-" * 140,
    ]

    running = 0.0
    for r in records:
        running += r["debit"] - r["credit"]
        move_name  = r["move_id"][1] if r["move_id"] else "—"
        desc       = (r["name"] or "")[:33]
        partner    = (r["partner_id"][1] if r["partner_id"] else "")[:20]
        rec_flag   = "✓" if r["reconciled"] else ""
        out.append(
            f"{r['date']:<12} {move_name:<20} {desc:<35} {partner:<22} "
            f"{_fmt(r['debit']):>14} {_fmt(r['credit']):>14} "
            f"{_fmt(running):>14} {rec_flag:>5}"
        )

    out.append("-" * 140)
    out.append(f"Rows returned: {len(records)}" +
               (" (limit reached — narrow date range or increase limit)"
                if len(records) == limit else ""))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 5: get_account_balance
# ---------------------------------------------------------------------------

@mcp.tool()
def get_account_balance(
    account_code: str,
    as_at_date: str,
    company_id: Optional[int] = None,
) -> str:
    """
    Return the cumulative posted balance on a single account as at a date.
    Includes all posted items from the beginning of records through as_at_date.

    Args:
        account_code:  Exact account code, e.g. "12700001".
        as_at_date:    Date in YYYY-MM-DD format.
        company_id:    Filter to one company. Omit for all.

    Returns:
        Total debit, total credit, and net balance.
    """
    domain: list = [
        ["account_id.code", "=", account_code],
        ["date", "<=", as_at_date],
        ["parent_state", "=", "posted"],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "read_group", domain,
        {
            "fields": ["debit:sum", "credit:sum"],
            "groupby": ["account_id"],
        }
    )

    if not records:
        return f"No posted items found on account {account_code} as at {as_at_date}."

    total_dr = sum(r.get("debit", 0) for r in records)
    total_cr = sum(r.get("credit", 0) for r in records)
    balance  = total_dr - total_cr

    return (
        f"Account {account_code}  |  as at {as_at_date}"
        + (f"  |  company_id={company_id}" if company_id else "") + "\n"
        f"  Debit  : {_fmt(total_dr)}\n"
        f"  Credit : {_fmt(total_cr)}\n"
        f"  Balance: {_fmt(balance)}"
    )


# ---------------------------------------------------------------------------
# Tool 6: get_journal_entry
# ---------------------------------------------------------------------------

@mcp.tool()
def get_journal_entry(
    move_name: str,
    company_id: Optional[int] = None,
) -> str:
    """
    Return full detail for a journal entry by its reference name,
    e.g. "INV/2025/00123", "BNK2/2025/00045", "MISC/2025/00001".

    Args:
        move_name:   The journal entry reference (move name).
        company_id:  Filter to one company. Omit for all.

    Returns:
        Header info (date, journal, state, partner, amount) plus all lines.
    """
    domain: list = [["name", "=", move_name]]
    if company_id:
        domain.append(["company_id", "=", company_id])

    moves = _call(
        "account.move", "search_read", domain,
        {
            "fields": [
                "name", "date", "journal_id", "partner_id",
                "state", "amount_total", "currency_id",
                "ref", "narration", "company_id"
            ],
            "limit": 5,
        }
    )

    if not moves:
        return f"Journal entry '{move_name}' not found."

    out = []
    for move in moves:
        co       = move["company_id"][1] if move["company_id"] else "—"
        journal  = move["journal_id"][1] if move["journal_id"] else "—"
        partner  = move["partner_id"][1] if move["partner_id"] else "—"
        currency = move["currency_id"][1] if move["currency_id"] else "—"

        out += [
            f"\n{'='*70}",
            f"  Journal Entry : {move['name']}",
            f"  Date          : {move['date']}",
            f"  Company       : {co}",
            f"  Journal       : {journal}",
            f"  Partner       : {partner}",
            f"  Status        : {move['state']}",
            f"  Total         : {_fmt(move['amount_total'])} {currency}",
            f"  Reference     : {move.get('ref') or '—'}",
            f"  Narration     : {(move.get('narration') or '—')[:80]}",
            f"{'='*70}",
            "",
            f"  {'Account Code':<14} {'Account Name':<35} {'Label':<30} "
            f"{'Debit':>14} {'Credit':>14}",
            f"  {'-'*110}",
        ]

        # Fetch lines
        lines = _call(
            "account.move.line", "search_read",
            [["move_id", "=", move["id"]]],
            {
                "fields": ["account_id", "name", "debit", "credit",
                           "partner_id", "amount_currency", "currency_id"],
                "order": "id asc",
            }
        )

        line_dr = line_cr = 0.0
        for ln in lines:
            acc_code = ""
            acc_name = ""
            if ln["account_id"]:
                # account_id is [id, "CODE name"] — split to get code
                full = ln["account_id"][1]
                parts = full.split(" ", 1)
                acc_code = parts[0] if parts else ""
                acc_name = parts[1][:33] if len(parts) > 1 else full[:33]

            label = (ln.get("name") or "")[:28]
            out.append(
                f"  {acc_code:<14} {acc_name:<35} {label:<30} "
                f"{_fmt(ln['debit']):>14} {_fmt(ln['credit']):>14}"
            )
            line_dr += ln["debit"]
            line_cr += ln["credit"]

        out += [
            f"  {'-'*110}",
            f"  {'TOTAL':<14} {'':<35} {'':<30} "
            f"{_fmt(line_dr):>14} {_fmt(line_cr):>14}",
        ]

    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 7: get_outstanding_items
# ---------------------------------------------------------------------------

@mcp.tool()
def get_outstanding_items(
    account_code: str,
    as_at_date: str,
    company_id: Optional[int] = None,
    limit: int = 100,
) -> str:
    """
    Return unreconciled (outstanding) posted items on an account as at a date.
    Useful for AR/AP aging, suspense account clean-up, and recon work.

    Args:
        account_code:  Exact account code, e.g. "11100001".
        as_at_date:    Cutoff date, YYYY-MM-DD.
        company_id:    Filter to one company. Omit for all.
        limit:         Max rows (default 100).

    Returns:
        List of unreconciled items with date, move, partner, and amount.
    """
    domain: list = [
        ["account_id.code", "=", account_code],
        ["date", "<=", as_at_date],
        ["parent_state", "=", "posted"],
        ["reconciled", "=", False],
        ["account_id.reconcile", "=", True],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": [
                "date", "move_id", "name", "partner_id",
                "debit", "credit", "amount_residual", "currency_id"
            ],
            "order": "date asc",
            "limit": limit,
        }
    )

    if not records:
        return (
            f"No unreconciled items on account {account_code} as at {as_at_date}. "
            f"(Note: account must have 'Allow Reconciliation' enabled in Odoo.)"
        )

    out = [
        f"\nOutstanding Items  |  Account: {account_code}  |  as at {as_at_date}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        "",
        f"{'Date':<12} {'Journal Entry':<22} {'Description':<35} "
        f"{'Partner':<22} {'Residual':>14}",
        "-" * 112,
    ]

    total_residual = 0.0
    for r in records:
        move_name = r["move_id"][1] if r["move_id"] else "—"
        desc      = (r["name"] or "")[:33]
        partner   = (r["partner_id"][1] if r["partner_id"] else "")[:20]
        residual  = r.get("amount_residual", r["debit"] - r["credit"])
        out.append(
            f"{r['date']:<12} {move_name:<22} {desc:<35} "
            f"{partner:<22} {_fmt(residual):>14}"
        )
        total_residual += residual

    out += [
        "-" * 112,
        f"{'TOTAL OUTSTANDING':<92} {_fmt(total_residual):>14}",
        f"\nRows returned: {len(records)}" +
        (" (limit reached)" if len(records) == limit else ""),
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
