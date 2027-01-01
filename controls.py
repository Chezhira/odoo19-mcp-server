"""Read-only Odoo reporting controls. All amounts in company currency."""

from contextvars import ContextVar
from datetime import date
from decimal import Decimal
from functools import wraps
from inspect import signature

scope = ContextVar("company_id", default=None)


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Non-finite amount")
    return number


def report(call):
    """Bind company context per invocation, including related account reads."""

    def decorate(fn):
        sig = signature(fn)

        @wraps(fn)
        def checked(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            values = bound.arguments
            for key, value in values.items():
                if key in ("date_from", "date_to", "as_at_date"):
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError("Use YYYY-MM-DD")
                if (
                    key
                    in ("company_id", "company_a_id", "company_b_id", "limit", "top_n")
                    and value is not None
                    and value <= 0
                ):
                    raise ValueError(f"{key} must be positive")
            if "date_from" in values and values["date_from"] > values["date_to"]:
                raise ValueError("Reversed date range")
            if "company_id" in values and values["company_id"] is None:
                companies = call(
                    "res.company", "search_read", [], {"fields": ["id"], "limit": 2}
                )
                if len(companies) != 1:
                    raise ValueError("Select a company using list_companies")
                values["company_id"] = companies[0]["id"]
            token = scope.set(values.get("company_id"))
            try:
                return fn(*bound.args, **bound.kwargs)
            finally:
                scope.reset(token)

        return checked

    return decorate


def population(call, domain, fields, model="account.move.line"):
    """Count on both sides of an ordered read. This is not snapshot isolation."""
    selected = scope.get()
    fields = set(fields) | {"id", "company_id"}
    expected = call(model, "search_count", domain)
    rows = []
    previous = 0
    while len(rows) < expected:
        size = min(1000, expected - len(rows))
        page = call(
            model,
            "search_read",
            domain,
            {
                "fields": sorted(fields),
                "order": "id asc",
                "offset": len(rows),
                "limit": size,
            },
        )
        if len(page) != size:
            raise ValueError("Incomplete journal population")
        for row in page:
            if row["id"] <= previous:
                raise ValueError("Duplicate or unordered journal items")
            previous = row["id"]
            if not selected or row["company_id"][0] != selected:
                raise ValueError("Unexpected company")
            for key in fields & {
                "debit",
                "credit",
                "amount",
                "amount_residual",
                "amount_total",
            }:
                row[key] = amount(row[key])
        rows.extend(page)
    if call(model, "search_count", domain) != len(rows):
        raise ValueError("Journal count changed during read")
    return rows


def open_items(call, domain, cutoff):
    """Rebuild signed balances from posted lines and dated partial matches."""
    rows = population(
        call,
        domain,
        [
            "date",
            "date_maturity",
            "account_id",
            "account_type",
            "move_id",
            "name",
            "partner_id",
            "debit",
            "credit",
            "amount_residual",
            "matched_debit_ids",
            "matched_credit_ids",
        ],
    )
    ids = sorted(
        {
            i
            for row in rows
            for i in row["matched_debit_ids"] + row["matched_credit_ids"]
        }
    )
    matches = {}
    for start in range(0, len(ids), 500):
        batch = ids[start : start + 500]
        parts = population(
            call,
            [["id", "in", batch]],
            ["amount", "max_date", "debit_move_id", "credit_move_id"],
            "account.partial.reconcile",
        )
        if {part["id"] for part in parts} != set(batch):
            raise ValueError("Missing reconciliation detail")
        matches.update({part["id"]: part for part in parts})
    result = []
    for row in rows:
        balance = current = row["debit"] - row["credit"]
        for field, endpoint, sign in (
            ("matched_credit_ids", "debit_move_id", -1),
            ("matched_debit_ids", "credit_move_id", 1),
        ):
            for part_id in row[field]:
                part = matches[part_id]
                if part[endpoint][0] != row["id"] or not part["max_date"]:
                    raise ValueError("Invalid reconciliation link")
                delta = sign * part["amount"]
                current += delta
                if part["max_date"] <= cutoff:
                    balance += delta
        if current != row["amount_residual"]:
            raise ValueError(
                "Reconstructed residual differs from Odoo. Check access and retry."
            )
        if balance:
            row["amount_residual"] = balance
            result.append(row)
    return sorted(result, key=lambda r: (r["date"], r["id"]))
