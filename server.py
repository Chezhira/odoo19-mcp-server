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

from decimal import Decimal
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
    if isinstance(val, (float, Decimal)):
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
                      Mixed-company reports require an explicit company.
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
        company_id:           Filter to one company. Mixed-company reports require an explicit company.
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

    expected = _call("account.move.line", "search_count", domain)
    lines_data = []
    previous = 0
    while len(lines_data) < expected:
        limit = min(1000, expected - len(lines_data))
        page = _call("account.move.line", "search_read", domain, {
            "fields": ["id", "account_id", "debit", "credit", "company_id"],
            "order": "id asc", "limit": limit, "offset": len(lines_data),
        })
        if len(page) != limit:
            raise ValueError("Incomplete journal population")
        for line in page:
            if line["id"] <= previous:
                raise ValueError("Duplicate or unordered journal items")
            previous = line["id"]
        lines_data.extend(page)
    if _call("account.move.line", "search_count", domain) != len(lines_data):
        raise ValueError("Journal count changed during read")
    if len({line["company_id"][0] for line in lines_data}) > 1:
        raise ValueError("Select a single company for this trial balance")

    if not lines_data:
        return f"No posted journal items found for {date_from} → {date_to}."

    # Aggregate by account
    totals: dict = {}
    for line in lines_data:
        acc_id   = line["account_id"][0]
        acc_name = line["account_id"][1]
        if acc_id not in totals:
            totals[acc_id] = {"code": "", "name": acc_name, "dr": Decimal(0), "cr": Decimal(0)}
        for key, field in (("dr", "debit"), ("cr", "credit")):
            value = Decimal(str(line[field]))
            if not value.is_finite():
                raise ValueError("Invalid journal amount")
            totals[acc_id][key] += value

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
    grand_dr = grand_cr = Decimal(0)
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
# Tool 8: get_aged_receivables
# ---------------------------------------------------------------------------

@mcp.tool()
def get_aged_receivables(
    as_at_date: str,
    company_id: Optional[int] = None,
    top_n: Optional[int] = None,
) -> str:
    """
    Return AR aging buckets by partner as at a date.
    Buckets: Current (not yet due), 1-30, 31-60, 61-90, 91-120, 120+ days overdue.
    Useful for collections prioritisation and credit control.

    Args:
        as_at_date:  Aging reference date, YYYY-MM-DD.
        company_id:  Filter to one company. Omit for all.
        top_n:       Return only the top N partners by total outstanding.
                     Omit for all partners.

    Returns:
        Aging table by partner with bucket totals and grand total row.
    """
    domain: list = [
        ["account_id.account_type", "=", "asset_receivable"],
        ["date", "<=", as_at_date],
        ["parent_state", "=", "posted"],
        ["reconciled", "=", False],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": [
                "partner_id", "date_maturity", "date",
                "amount_residual", "move_id", "currency_id"
            ],
            "limit": 2000,
        }
    )

    if not records:
        return f"No outstanding receivables as at {as_at_date}."

    from datetime import date as date_cls
    ref = date_cls.fromisoformat(as_at_date)

    def _bucket(maturity_str):
        if not maturity_str:
            return "current"
        mat = date_cls.fromisoformat(maturity_str)
        days = (ref - mat).days
        if days <= 0:   return "current"
        if days <= 30:  return "1_30"
        if days <= 60:  return "31_60"
        if days <= 90:  return "61_90"
        if days <= 120: return "91_120"
        return "120+"

    # Aggregate by partner
    partners: dict = {}
    for r in records:
        pid  = r["partner_id"][0] if r["partner_id"] else 0
        pname = r["partner_id"][1] if r["partner_id"] else "Unknown"
        if pid not in partners:
            partners[pid] = {
                "name": pname,
                "current": 0.0, "1_30": 0.0, "31_60": 0.0,
                "61_90": 0.0, "91_120": 0.0, "120+": 0.0,
            }
        bkt = _bucket(r.get("date_maturity"))
        partners[pid][bkt] += r.get("amount_residual", 0.0)

    rows = sorted(partners.values(), key=lambda x: -(
        x["current"] + x["1_30"] + x["31_60"] +
        x["61_90"] + x["91_120"] + x["120+"]
    ))
    if top_n:
        rows = rows[:top_n]

    header = (
        f"\nAR Aging  |  as at {as_at_date}"
        + (f"  |  company_id={company_id}" if company_id else "")
        + (f"  |  top {top_n}" if top_n else "")
    )
    col = f"{'Partner':<35} {'Current':>13} {'1-30':>13} {'31-60':>13} "    \
          f"{'61-90':>13} {'91-120':>13} {'120+':>13} {'Total':>14}"
    out = [header, "", col, "-" * 130]

    grand = {k: 0.0 for k in ["current","1_30","31_60","61_90","91_120","120+"]}
    for r in rows:
        total = sum(r[k] for k in grand)
        out.append(
            f"{r['name'][:33]:<35} {_fmt(r['current']):>13} {_fmt(r['1_30']):>13} "
            f"{_fmt(r['31_60']):>13} {_fmt(r['61_90']):>13} {_fmt(r['91_120']):>13} "
            f"{_fmt(r['120+']):>13} {_fmt(total):>14}"
        )
        for k in grand:
            grand[k] += r[k]

    gt = sum(grand.values())
    out += [
        "-" * 130,
        f"{'TOTAL':<35} {_fmt(grand['current']):>13} {_fmt(grand['1_30']):>13} "
        f"{_fmt(grand['31_60']):>13} {_fmt(grand['61_90']):>13} "
        f"{_fmt(grand['91_120']):>13} {_fmt(grand['120+']):>13} {_fmt(gt):>14}",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 9: get_intercompany_balance
# ---------------------------------------------------------------------------

@mcp.tool()
def get_intercompany_balance(
    company_a_id: int,
    company_b_id: int,
    as_at_date: str,
) -> str:
    """
    Return the intercompany balance between two entities as at a date.
    Shows the net position from both sides and flags any mismatch.
    Useful for intercompany reconciliation before consolidation.

    Args:
        company_a_id:  ID of the first company (use list_companies).
        company_b_id:  ID of the second company.
        as_at_date:    Cutoff date, YYYY-MM-DD.

    Returns:
        Balance from each entity's perspective and the mismatch amount.
    """
    def _get_ic_balance(company_id: int, counterparty_id: int) -> tuple:
        """Get intercompany account balances for one side."""
        # Find intercompany accounts for this company
        accounts = _call(
            "account.account", "search_read",
            [
                ["company_id", "=", company_id],
                "|",
                ["code", "=ilike", "134%"],   # common IC account prefix
                ["name", "ilike", "intercompany"],
            ],
            {"fields": ["id", "code", "name"], "limit": 20}
        )
        if not accounts:
            return 0.0, []

        acc_ids = [a["id"] for a in accounts]
        lines = _call(
            "account.move.line", "search_read",
            [
                ["account_id", "in", acc_ids],
                ["company_id", "=", company_id],
                ["date", "<=", as_at_date],
                ["parent_state", "=", "posted"],
            ],
            {"fields": ["account_id", "debit", "credit"], "limit": 2000}
        )
        balance = sum(l["debit"] - l["credit"] for l in lines)
        return balance, accounts

    bal_a, accs_a = _get_ic_balance(company_a_id, company_b_id)
    bal_b, accs_b = _get_ic_balance(company_b_id, company_a_id)

    # Get company names
    cos = _call(
        "res.company", "search_read",
        [["id", "in", [company_a_id, company_b_id]]],
        {"fields": ["id", "name"]}
    )
    names = {c["id"]: c["name"] for c in cos}
    name_a = names.get(company_a_id, f"Company {company_a_id}")
    name_b = names.get(company_b_id, f"Company {company_b_id}")

    mismatch = bal_a + bal_b  # should net to zero if balanced

    out = [
        f"\nIntercompany Balance  |  as at {as_at_date}",
        f"  {name_a}  ↔  {name_b}",
        "",
        f"  {name_a} IC balance (Dr - Cr) : {_fmt(bal_a)}",
        f"  {name_b} IC balance (Dr - Cr) : {_fmt(bal_b)}",
        "",
        f"  Net mismatch               : {_fmt(mismatch)}",
        "",
    ]

    if abs(mismatch) < 1:
        out.append("  ✓ Intercompany accounts are in balance.")
    else:
        out.append(f"  ✗ Mismatch of {_fmt(abs(mismatch))} — investigation required.")

    if accs_a:
        out += ["", f"  Accounts scanned — {name_a}:"]
        for a in accs_a:
            out.append(f"    {a['code']}  {a['name']}")
    if accs_b:
        out += ["", f"  Accounts scanned — {name_b}:"]
        for a in accs_b:
            out.append(f"    {a['code']}  {a['name']}")

    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 10: get_vat_summary
# ---------------------------------------------------------------------------

@mcp.tool()
def get_vat_summary(
    date_from: str,
    date_to: str,
    company_id: Optional[int] = None,
) -> str:
    """
    Return a VAT control account summary for a period.
    Shows output VAT (sales), input VAT (purchases), and net VAT payable/refundable.
    Useful for reconciling the VAT control account against TRA filings.

    Args:
        date_from:   Period start, YYYY-MM-DD.
        date_to:     Period end, YYYY-MM-DD.
        company_id:  Filter to one company. Omit for all.

    Returns:
        VAT output, input, and net position for the period.
    """
    # VAT-related account patterns
    vat_patterns = ["31300003", "22300003", "2230%", "3130%"]
    tax_domain: list = [
        ["date", ">=", date_from],
        ["date", "<=", date_to],
        ["parent_state", "=", "posted"],
        "|", "|", "|",
        ["account_id.code", "=", "31300003"],
        ["account_id.code", "=", "22300003"],
        ["account_id.code", "=ilike", "2230%"],
        ["account_id.code", "=ilike", "3130%"],
    ]
    if company_id:
        tax_domain.append(["company_id", "=", company_id])

    # Broader fallback: search by tax_ids presence or account name
    fallback_domain: list = [
        ["date", ">=", date_from],
        ["date", "<=", date_to],
        ["parent_state", "=", "posted"],
        ["account_id.name", "ilike", "vat"],
    ]
    if company_id:
        fallback_domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "search_read", fallback_domain,
        {
            "fields": ["account_id", "debit", "credit", "move_id", "date"],
            "limit": 2000,
        }
    )

    if not records:
        return f"No VAT account movements found for {date_from} → {date_to}."

    # Aggregate by account
    accounts: dict = {}
    for r in records:
        acc_id   = r["account_id"][0]
        acc_name = r["account_id"][1]
        if acc_id not in accounts:
            accounts[acc_id] = {"name": acc_name, "dr": 0.0, "cr": 0.0}
        accounts[acc_id]["dr"] += r["debit"]
        accounts[acc_id]["cr"] += r["credit"]

    # Fetch codes
    acc_records = _call(
        "account.account", "search_read",
        [["id", "in", list(accounts.keys())]],
        {"fields": ["id", "code"]}
    )
    for a in acc_records:
        if a["id"] in accounts:
            accounts[a["id"]]["code"] = a["code"]

    out = [
        f"\nVAT Summary  |  {date_from} → {date_to}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        "",
        f"{'Code':<14} {'Account Name':<40} {'Debit':>16} {'Credit':>16} {'Balance':>16}",
        "-" * 106,
    ]

    total_dr = total_cr = 0.0
    for acc in sorted(accounts.values(), key=lambda x: x.get("code", "")):
        bal = acc["dr"] - acc["cr"]
        out.append(
            f"{acc.get('code',''):<14} {acc['name'][:38]:<40} "
            f"{_fmt(acc['dr']):>16} {_fmt(acc['cr']):>16} {_fmt(bal):>16}"
        )
        total_dr += acc["dr"]
        total_cr += acc["cr"]

    net = total_dr - total_cr
    out += [
        "-" * 106,
        f"{'NET VAT POSITION':<56} {_fmt(total_dr):>16} {_fmt(total_cr):>16} {_fmt(net):>16}",
        "",
        f"  {'Positive balance = VAT payable to TRA' if net > 0 else 'Negative balance = VAT refundable from TRA'}",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 11: get_cashflow_period
# ---------------------------------------------------------------------------

@mcp.tool()
def get_cashflow_period(
    date_from: str,
    date_to: str,
    company_id: Optional[int] = None,
) -> str:
    """
    Return operating cash movements for a period by summarising all
    bank and cash account activity. Shows inflows, outflows, and net movement
    per cash/bank account.

    Args:
        date_from:   Period start, YYYY-MM-DD.
        date_to:     Period end, YYYY-MM-DD.
        company_id:  Filter to one company. Omit for all.

    Returns:
        Cash movement summary per bank/cash account with opening,
        total inflows, total outflows, and closing balance.
    """
    domain: list = [
        ["account_id.account_type", "in", ["asset_cash", "asset_bank"]],
        ["parent_state", "=", "posted"],
        ["date", "<=", date_to],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    all_records = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": ["account_id", "date", "debit", "credit"],
            "limit": 5000,
        }
    )

    if not all_records:
        return f"No cash/bank movements found up to {date_to}."

    # Separate into opening (before date_from) and period
    opening: dict = {}
    period_in: dict = {}
    period_out: dict = {}
    acc_names: dict = {}

    records = all_records
    for r in records:
        acc_id   = r["account_id"][0]
        acc_name = r["account_id"][1]
        acc_names[acc_id] = acc_name

        if acc_id not in opening:
            opening[acc_id] = period_in[acc_id] = period_out[acc_id] = 0.0

        if r["date"] < date_from:
            opening[acc_id] += r["debit"] - r["credit"]
        else:
            period_in[acc_id]  += r["debit"]
            period_out[acc_id] += r["credit"]

    # Fetch account codes
    acc_records = _call(
        "account.account", "search_read",
        [["id", "in", list(acc_names.keys())]],
        {"fields": ["id", "code"]}
    )
    codes = {a["id"]: a["code"] for a in acc_records}

    out = [
        f"\nCash Flow Summary  |  {date_from} → {date_to}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        "",
        f"{'Code':<14} {'Account':<35} {'Opening':>16} {'Inflows':>16} "
        f"{'Outflows':>16} {'Closing':>16}",
        "-" * 100,
    ]

    grand_open = grand_in = grand_out = 0.0
    for acc_id, name in sorted(acc_names.items(), key=lambda x: codes.get(x[0], "")):
        op  = opening[acc_id]
        ins = period_in[acc_id]
        out_ = period_out[acc_id]
        closing = op + ins - out_
        out.append(
            f"{codes.get(acc_id,''):<14} {name[:33]:<35} "
            f"{_fmt(op):>16} {_fmt(ins):>16} {_fmt(out_):>16} {_fmt(closing):>16}"
        )
        grand_open += op
        grand_in   += ins
        grand_out  += out_

    grand_close = grand_open + grand_in - grand_out
    out += [
        "-" * 100,
        f"{'TOTAL':<50} {_fmt(grand_open):>16} {_fmt(grand_in):>16} "
        f"{_fmt(grand_out):>16} {_fmt(grand_close):>16}",
        "",
        f"  Net cash movement for period: {_fmt(grand_in - grand_out)}",
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 12: get_partner_statement
# ---------------------------------------------------------------------------

@mcp.tool()
def get_partner_statement(
    partner_name: str,
    as_at_date: str,
    company_id: Optional[int] = None,
    statement_type: str = "both",
) -> str:
    """
    Return a full AR/AP statement for one partner as at a date.
    Shows all posted, unreconciled items — invoices, payments, credit notes.

    Args:
        partner_name:    Partner name (partial match, case-insensitive).
        as_at_date:      Statement date, YYYY-MM-DD.
        company_id:      Filter to one company. Omit for all.
        statement_type:  "receivable" for AR only, "payable" for AP only,
                         "both" for full statement (default).

    Returns:
        Itemised statement with invoice dates, references, amounts, and balance.
    """
    # Resolve partner
    partners = _call(
        "res.partner", "search_read",
        [["name", "ilike", partner_name]],
        {"fields": ["id", "name"], "limit": 10}
    )
    if not partners:
        return f"No partner found matching '{partner_name}'."
    if len(partners) > 1:
        names = ", ".join(f"{p['name']} (id={p['id']})" for p in partners)
        return f"Multiple partners matched: {names}\nPlease be more specific."

    partner = partners[0]

    # Build account type filter
    type_map = {
        "receivable": ["asset_receivable"],
        "payable":    ["liability_payable"],
        "both":       ["asset_receivable", "liability_payable"],
    }
    acc_types = type_map.get(statement_type, ["asset_receivable", "liability_payable"])

    domain: list = [
        ["partner_id", "=", partner["id"]],
        ["account_id.account_type", "in", acc_types],
        ["date", "<=", as_at_date],
        ["parent_state", "=", "posted"],
        ["reconciled", "=", False],
    ]
    if company_id:
        domain.append(["company_id", "=", company_id])

    records = _call(
        "account.move.line", "search_read", domain,
        {
            "fields": [
                "date", "date_maturity", "move_id", "name",
                "account_id", "debit", "credit", "amount_residual",
                "currency_id"
            ],
            "order": "date asc, id asc",
            "limit": 200,
        }
    )

    if not records:
        return (
            f"No outstanding items for '{partner['name']}' as at {as_at_date}."
        )

    out = [
        f"\nPartner Statement  |  {partner['name']}  |  as at {as_at_date}"
        + (f"  |  company_id={company_id}" if company_id else ""),
        f"Statement type: {statement_type}",
        "",
        f"{'Date':<12} {'Due Date':<12} {'Reference':<22} {'Description':<30} "
        f"{'Type':<12} {'Residual':>14}",
        "-" * 108,
    ]

    total = 0.0
    for r in records:
        move_name  = r["move_id"][1] if r["move_id"] else "—"
        desc       = (r["name"] or "")[:28]
        acc_type   = r["account_id"][1] if r["account_id"] else ""
        due        = r.get("date_maturity") or "—"
        residual   = r.get("amount_residual", r["debit"] - r["credit"])
        type_label = "Receivable" if "receivable" in acc_type.lower() else "Payable"

        out.append(
            f"{r['date']:<12} {str(due):<12} {move_name:<22} {desc:<30} "
            f"{type_label:<12} {_fmt(residual):>14}"
        )
        total += residual

    out += [
        "-" * 108,
        f"{'TOTAL OUTSTANDING':<90} {_fmt(total):>14}",
        f"\nRows: {len(records)}" +
        (" (limit reached — use a narrower date range)" if len(records) == 200 else ""),
    ]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
