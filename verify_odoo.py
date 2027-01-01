"""Explicit, local acceptance check. Never executed on import or by CI."""

import argparse
import xmlrpc.client
from decimal import Decimal
import server


def total(report, width):
    totals = [row.split()[1:] for row in report.splitlines() if row.split()[:1] == ["TOTAL"]]
    if len(totals) != 1 or len(totals[0]) != width:
        raise ValueError("Missing or ambiguous control total. Check scope and activity.")
    return [Decimal(value.replace(",", "")) for value in totals[0]]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("company", type=int)
    p.add_argument("start")
    p.add_argument("end")
    for name in ("debit", "credit", "cash", "receivables"):
        p.add_argument("--" + name, type=Decimal, required=True)
    args = p.parse_args()
    server._validate_config()
    version = xmlrpc.client.ServerProxy(server.ODOO_URL + "/xmlrpc/2/common").version()
    if version["server_version_info"][0] != 19:
        raise ValueError("Expected Odoo 19")
    period = (args.start, args.end, args.company)
    dr, cr, net = total(server.get_trial_balance(*period), 3)
    opening, inflow, outflow, closing = total(server.get_cashflow_period(*period), 4)
    *buckets, ar = total(server.get_aged_receivables(args.end, args.company), 7)
    checks = {
        "Period journal debits": dr == args.debit,
        "Period journal credits": cr == args.credit,
        "Balanced journal": dr == cr and net == 0,
        "Cash closing": closing == args.cash and opening + inflow - outflow == closing,
        "Aged receivables": ar == args.receivables and sum(buckets) == ar,
    }
    for label, ok in checks.items():
        print("PASS" if ok else "FAIL", label)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
