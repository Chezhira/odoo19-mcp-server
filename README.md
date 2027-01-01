# Odoo 19 MCP Server

[![Latest release](https://img.shields.io/github/v/release/Chezhira/odoo19-mcp-server?label=release&color=72526e)](https://github.com/Chezhira/odoo19-mcp-server/releases/latest)
[![Offline control checks](https://github.com/Chezhira/odoo19-mcp-server/actions/workflows/controls.yml/badge.svg?branch=main)](https://github.com/Chezhira/odoo19-mcp-server/actions/workflows/controls.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)](https://www.python.org/downloads/)
[![License MIT](https://img.shields.io/badge/license-MIT-26734d)](LICENSE)

Ask your AI assistant to trace a journal entry, check a trial balance or explain what a customer owed at month-end. This local [Model Context Protocol](https://modelcontextprotocol.io/) server gives your assistant **12 read-only accounting tools** for Odoo 19.

[Install](#install) · [CLI](#cli) · [Connect your client](#connect-your-client) · [Tools](#tools) · [Verification](#verification) · [License](#license)

## What can I ask?

> Which companies can I access, and what currency does each use?

> For company 1, compare the December 2026 trial balance with the ledger for account 910001. Show any difference.

> A customer paid in January. How much did they still owe at 31 December?

In the [test database](docs/v2.1-verification.md), a customer owed $100 and paid $40 in December and $60 in January. The year-end statement showed **$60 outstanding**. The server uses dated reconciliation records to reconstruct the balance at the requested cutoff.

## Install

You need Python 3.10 or later, an MCP client that supports local stdio servers and an Odoo 19 account with external API access. [Odoo Online requires the Custom plan](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html).

**Choose your setup.** The commands below install the CLI from `main`. The [v2.1.0 release](https://github.com/Chezhira/odoo19-mcp-server/releases/tag/v2.1.0) predates the CLI. If you use that release, follow [its installation guide](https://github.com/Chezhira/odoo19-mcp-server/blob/v2.1.0/README.md) to run `server.py` directly. On Windows, use the safe file-copy step below.

Clone the repository with Git, or [download the main branch ZIP](https://github.com/Chezhira/odoo19-mcp-server/archive/refs/heads/main.zip) and open the extracted directory.

```sh
git clone https://github.com/Chezhira/odoo19-mcp-server.git
cd odoo19-mcp-server
```

**Windows · PowerShell** with Python 3.12

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
.\.venv\Scripts\odoo-gl.exe tools
```

**macOS or Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
[ -e .env ] || cp .env.example .env
chmod 600 .env
.venv/bin/odoo-gl tools
```

You should see 12 tool names. This step runs offline. After updating the source, rerun the install command and restart the client.

### Configure Odoo

Use a dedicated reader with access to the required companies, journals, accounts, partners, moves, move lines and partial reconciliations. Edit the local `.env` file. Replace the example values with your own.

**JSON-2** is the default. Use the canonical HTTPS base URL without a redirect or an `/odoo` suffix.

```dotenv
ODOO_URL=https://your-company.odoo.com
ODOO_DB=your-database
ODOO_API=json2
ODOO_API_KEY=replace-with-reader-api-key
```

<details>
<summary>Existing XML-RPC installations</summary>

Keep your current URL and database. Select XML-RPC explicitly and use the login and API key of the same reader.

```dotenv
ODOO_API=xmlrpc
ODOO_USER=reader@example.com
ODOO_PASSWORD=replace-with-reader-api-key
```

The server never switches protocols automatically. When migrating to JSON-2, set `ODOO_API=json2`, move the API key to `ODOO_API_KEY` and remove unused credentials.

</details>

<details>
<summary>Optional VAT and intercompany account mappings</summary>

The number at the end of each variable is the company ID. Replace the examples with complete, exact codes from each company's chart.

```dotenv
ODOO_VAT_CODES_1=2100,1200
ODOO_IC_CODES_1=1250,2250
ODOO_IC_CODES_2=1300,2300
```

Without a VAT mapping, the server previews accounts with VAT in their name. Intercompany reports default to receivables and payables. Configured intercompany codes replace that default.

</details>

> [!IMPORTANT]
> Restrict access to `.env`. Keep secrets out of Git, chat and client configuration. Existing environment variables override file values. Restart the client after changes. Financial results may reach your AI provider. Use approved clients and treat ledger descriptions as data.

## CLI

Use the executable from the virtual environment. The examples use the macOS/Linux path. On Windows substitute `.\.venv\Scripts\odoo-gl.exe`.

| Command | Purpose |
| --- | --- |
| `.venv/bin/odoo-gl --help` | Show commands and options. |
| `.venv/bin/odoo-gl --version` | Show the installed Python package version. |
| `.venv/bin/odoo-gl tools` | List tools offline. |
| `.venv/bin/odoo-gl --env-file .env check` | Confirm Odoo 19 and count readable companies. |
| `.venv/bin/odoo-gl --env-file .env serve` | Start the stdio server for an MCP client. |

Pass `--env-file` before the command. Without it, the installed CLI uses process environment variables. The direct `server.py` entry point still reads the adjacent `.env`. A successful connection check confirms company access only.

## Connect your client

### Claude Desktop

Merge the `odoo-gl` entry into the existing `mcpServers` object. Replace both paths with absolute paths on your machine.

```json
{
  "mcpServers": {
    "odoo-gl": {
      "command": "C:\\odoo19-mcp-server\\.venv\\Scripts\\odoo-gl.exe",
      "args": ["--env-file", "C:\\odoo19-mcp-server\\.env", "serve"]
    }
  }
}
```

On macOS use an executable path such as `/Users/you/odoo19-mcp-server/.venv/bin/odoo-gl` and the corresponding absolute path to `.env`.

### Claude Code

Run this from the project directory in a macOS or Linux shell.

```sh
claude mcp add --transport stdio odoo-gl -- "$PWD/.venv/bin/odoo-gl" --env-file "$PWD/.env" serve
```

Restart the client and ask it to run `list_companies`. Select the correct company before requesting financial reports.

## Tools

Use inclusive dates in `YYYY-MM-DD` format. Supply `company_id` whenever more than one company is visible.

| Tool | What it returns |
| --- | --- |
| `list_companies` | Accessible company IDs, names and currencies. |
| `search_accounts` | Accounts matching a code prefix or name, including archived accounts. |
| `get_trial_balance` | Posted period movements by account. Excludes prior opening balances. |
| `get_account_ledger` | Posted lines with running movement from zero. Reconciliation flags reflect current status. |
| `get_account_balance` | Cumulative posted debits less credits through a cutoff. |
| `get_journal_entry` | Exact move name and lines. Check draft status and header currency. |
| `get_outstanding_items` | Signed amounts still open on a reconcilable account at cutoff. |
| `get_aged_receivables` | Partner ageing by due date, falling back to posting date. Top N includes a separate overall total. |
| `get_partner_statement` | Open receivables and payables for a unique partner match. Credits are negative. |
| `get_cashflow_period` | Gross cash and bank movements including internal transfers. Excludes credit cards. |
| `get_vat_summary` | VAT control movements including settlements. Establish filing liability separately. |
| `get_intercompany_balance` | Same-currency comparison of two companies using exact reciprocal partners. Check child contacts and untagged entries separately. |

## Verification

On Odoo 19 Community, JSON-2 and XML-RPC returned identical text in **14 scenarios across 12 tools**. Independent SQL checks covered 5,019 posted December lines in the primary company. [See the test cases and control totals](docs/v2.1-verification.md). Odoo Online, Enterprise and Agensi delivery remain unverified.

### Check your own totals

Use a stable test copy with cash activity and open receivables. Obtain independent period debits, credits, closing cash and signed receivables for the same company and cutoff. Replace the illustrative figures below. Avoid confidential figures in shared shell history.

```sh
.venv/bin/python verify_odoo.py 1 2026-12-01 2026-12-31 --debit 5211 --credit 5211 --cash 5041 --receivables 130
```

On Windows use `.\.venv\Scripts\python.exe`. Expect five passes and exit code zero. Repeat for each protocol you use.

- **Completeness.** The server checks page counts, IDs and company scope. Same-count edits can escape detection. Run large reports during a quiet period and check for clipped output.
- **History.** Deleted reconciliations, later edits and currency rounding can affect reconstruction. Compare historical results with native reports.
- **Display limits.** A limited ledger stops at the last displayed line. The outstanding-items total still covers all retrieved rows.

### Run the automated tests

From the project directory, activate the virtual environment with `source .venv/bin/activate` or `.\.venv\Scripts\Activate.ps1` in PowerShell.

```sh
python -m pip install pytest
python -m pytest -q
```

Tests use synthetic data and local services. [Report an issue](https://github.com/Chezhira/odoo19-mcp-server/issues) with the package version, operating system and a sanitised example. Omit credentials and real financial records.

## License

The server and documentation in this repository are available under the [MIT License](LICENSE). You may use, modify and redistribute them commercially. Include the copyright and permission notices in copies or substantial portions.

Separately distributed accounting skills and templates are outside this repository and have their own terms.
