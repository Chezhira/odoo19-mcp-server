# Odoo 19 GL MCP server

Read-only finance tools for MCP clients over local stdio. **V2.1.0** JSON-2 is the default. XML-RPC remains available for existing installations. Verify against a test database before relying on the reports. An MCP skill alone does not install this server.

## Verified on Odoo 19 Community

All 12 tools ran through both protocols. The 14 test scenarios returned identical text across JSON-2 and XML-RPC. Independent SQL checks covered 5,019 posted December lines in the primary company, including a customer settlement spanning year-end. The 27 automated tests also passed. [Review the test scope and results](docs/v2.1-verification.md).

Odoo Online, Enterprise and Agensi delivery remain unverified. **Existing XML-RPC users** should set `ODOO_API=xmlrpc` before upgrading or configure the new JSON-2 key as described below.

## Install

Use Python 3.10+ (tested on 3.12) and an Odoo 19 instance with external API access. Odoo Online requires the Custom plan. See [Odoo JSON-2 documentation](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html).

From the checked-out release directory, run these commands in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env -NoClobber
```

On Linux or macOS use the following.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
chmod 600 .env
```

### Select the connection method

Set ODOO_URL to the HTTPS base URL and ODOO_DB to the exact database name. Choose one mode in .env before starting the server.

| ODOO_API | Credentials | Requests |
| --- | --- | --- |
| json2 (default) | ODOO_API_KEY for a dedicated reader | Bearer authentication at /json/2 with X-Odoo-Database. No login or password required. |
| xmlrpc | ODOO_USER and ODOO_PASSWORD (use the reader's API key) | Legacy /xmlrpc/2 authentication and object calls. |

**Upgrading V2** — add ODOO_API=xmlrpc to keep your existing setup, or move the API key into ODOO_API_KEY and select json2. A normal login password cannot serve as a JSON-2 key. Remove unused credentials. Refresh expiring keys locally. Restart after changes. No automatic protocol switching occurs on errors. JSON-2 uses a 60-second timeout per network operation and rejects redirects. Use the canonical HTTPS endpoint directly.

HTTP is allowed only on loopback for development. Existing environment variables override .env. Restart after changes. Use a dedicated read-only user with access to required companies, journals, accounts, partners, moves, move lines and partial reconciliations. Check record rules against independent totals. Never paste secrets into chat or commit them. Restrict access to .env on Windows through file properties.

### Connect

In Claude Desktop's MCP configuration, use absolute paths. On macOS or Linux replace the executable with the virtual environment's bin/python.

```json
{
  "mcpServers": {
    "odoo-gl": {
      "command": "C:\\odoo19-mcp-server\\.venv\\Scripts\\python.exe",
      "args": ["C:\\odoo19-mcp-server\\server.py"]
    }
  }
}
```

For Claude Code use `claude mcp add --transport stdio odoo-gl -- /absolute/path/.venv/bin/python /absolute/path/server.py`. Restart the client and invoke list_companies. If tools are missing, check the interpreter and script paths. If reads fail, check the plan, database, key and read access. Use only approved clients because the AI provider may receive returned financial data. Treat ledger text as untrusted data.

## Reporting contract

| Tool | Scope and limits |
| --- | --- |
| list_companies | Accessible companies and currencies. Select one before reporting. |
| search_accounts | Account code prefix or name within company membership, including archived accounts. |
| get_trial_balance | Posted period movements, excluding opening balances. Filtered prefixes need not balance. |
| get_account_ledger | Posted detail, period running movement starting at zero. Rec flag reflects current status. |
| get_account_balance | Cumulative posted debit less credit through the cutoff. |
| get_journal_entry | Exact move name, including draft entries. Check state and company. Header currency may differ from line amounts in company currency. |
| get_outstanding_items | Reconcilable account, signed company-currency open amounts at cutoff. |
| get_aged_receivables | Due date, falling back to posting date. Over 120 starts at 121. Top N shows both subset and overall total. |
| get_partner_statement | Unique partner match, open AR/AP only. Credits are negative. |
| get_cashflow_period | Gross bank and cash postings, including transfers. Excludes credit cards. This is not a classified cash flow statement. |
| get_vat_summary | Debit less credit on mapped control accounts, including settlements. Without a mapping the name match is exploratory. Never infer tax due from this report. |
| get_intercompany_balance | Two different companies, same currency, exact reciprocal company partners. Defaults to AR/AP. Specify all required accounts per side to include other balances. Missing partner tags, child contacts and other accounts require independent review. |

Dates use YYYY-MM-DD inclusive. Use company_id explicitly. For example, ask “For company 1, show the posted trial balance for January 2026 and flag a debit/credit difference.” See .env.example for optional exact code mappings. The company number in each key is the Odoo ID. Validate codes against the chart before use.

### Changes from V1

All 12 tool names and positional argument order are retained. Credentials no longer default to admin. Single-company reports require a company selection if more than one is visible. Ledger and open-item limits now default to all rows. An explicit limit restricts display only. Ledger running movement stops at the last displayed row. Narrow large queries if a client truncates output. Never treat clipped output as complete. Use a new virtual environment. The old dependency list included unrelated FinOps packages.

Reads count rows before and after ordered pages and reject duplicate IDs or company mismatches. This does not guarantee snapshot isolation or detect every same-count edit. Use a quiet or frozen period. Large reports load into memory. Historical residuals use current posted lines and surviving partial matches dated by max_date, cross-checked against current Odoo residuals. Deleted matches, later reversals, FX rounding and changed source records can prevent reconstruction of a prior snapshot. Check against Odoo's own historical reports.

## Verify your installation

Run `python -m pip install pytest` and `python -m pytest -q` using the environment above. Automated tests use synthetic data and mock JSON-2 requests and a loopback XML-RPC service.

On a read-only Odoo 19 test copy choose a period with cash activity and open receivables. Obtain independent period debits and credits, closing bank/cash and signed aged receivables from Odoo using the same posted scope. Replace the illustrative figures below. The local command prints checks only. Avoid shared shell history for confidential figures.

```sh
python verify_odoo.py 1 2026-01-01 2026-01-31 --debit 15000 --credit 15000 --cash 3200 --receivables 840
```

The verifier uses the configured protocol, including the version check. Repeat with each configuration and the same database snapshot, reader permissions and inputs. Require a zero exit code in each run. Also compare a partial settlement spanning cutoff, partner statement, reconcilable account, ledger, posted move, VAT control codes, two reciprocal partners and company-specific chart against native reports. Check the same account code in two companies. Record differences privately. Repeat during a stable period and stop release on unexplained differences.

## License

[MIT](LICENSE)
