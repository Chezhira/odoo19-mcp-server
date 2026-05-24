# odoo19-mcp-server

A Model Context Protocol (MCP) server that connects Claude Desktop and Claude Code directly to an Odoo 19 general ledger. Ask Claude natural language questions about your chart of accounts, trial balance, journal entries, aging, VAT, cash flow, and partner statements — across multiple companies in a single Odoo database.

Built with [FastMCP](https://github.com/jlowin/fastmcp) and Odoo's XML-RPC API.

---

## What it does

Instead of logging into Odoo and navigating reports manually, you can ask Claude:

> *"Show me the trial balance for company_id=1 for Q1 2025"*
> *"What is the balance on account 12700001 as at 31 December 2025?"*
> *"Give me the full ledger for account 13300001 from January to March 2025"*
> *"Show all unreconciled items on our AR account as at today"*
> *"Pull the full detail for journal entry MISC/2025/00001"*
> *"Show me AR aging as at today — top 10 partners by outstanding balance"*
> *"What is the intercompany balance between company 1 and company 9?"*
> *"Give me the VAT summary for Q4 2025"*
> *"Show cash flow movements for January 2025"*
> *"Pull the full statement for partner Acme Ltd as at today"*

Claude calls the MCP tools, queries Odoo live via XML-RPC, and returns formatted results directly in the chat.

---

## Tools

### Core GL tools

| Tool | Description |
|------|-------------|
| `list_companies` | List all companies in the database with IDs and currencies. Start here. |
| `search_accounts` | Search the chart of accounts by code prefix or name keyword. |
| `get_trial_balance` | Period trial balance with debit, credit, and net balance per account. |
| `get_account_ledger` | Full GL drill-down for one account with running balance, in date order. |
| `get_account_balance` | Cumulative posted balance on one account as at a specific date. |
| `get_journal_entry` | Full detail for a journal entry by reference name (e.g. `MISC/2025/00001`). |
| `get_outstanding_items` | All unreconciled posted items on a reconcilable account as at a date. |

### Extended tools

| Tool | Description |
|------|-------------|
| `get_aged_receivables` | AR aging buckets by partner (Current, 1-30, 31-60, 61-90, 91-120, 120+). Useful for collections prioritisation. |
| `get_intercompany_balance` | Net intercompany position between two entities with mismatch flag. Useful for pre-consolidation recon. |
| `get_vat_summary` | VAT control account movements for a period with net payable/refundable position. Useful for TRA filing reconciliation. |
| `get_cashflow_period` | Opening balance, inflows, outflows, and closing balance per bank/cash account for a period. |
| `get_partner_statement` | Full outstanding AR/AP statement for one partner — invoices, payments, credit notes. |

All tools accept an optional `company_id` parameter for multi-company filtering.
Run `list_companies` first to get the correct IDs.

---

## Requirements

- Python 3.10+
- Odoo 19 instance (self-hosted or Odoo.com)
- An Odoo user account with Accounting read access
- Claude Desktop or Claude Code

---

## Installation

### 1. Clone the repository

```bash
git clone https://github.com/Chezhira/odoo19-mcp-server.git
cd odoo19-mcp-server
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

`mcp[cli]` and `python-dotenv` are the only dependencies. Odoo XML-RPC uses Python's standard library `xmlrpc.client` — no additional packages needed.

### 3. Configure credentials

```bash
cp .env.example .env
```

Edit `.env`:

```env
ODOO_URL=https://your-odoo-instance.com
ODOO_DB=your_database_name
ODOO_USER=your_login@example.com
ODOO_PASSWORD=your_password
```

> **Security tip:** Create a dedicated read-only service account in Odoo rather than using your personal admin credentials. In Odoo: Settings → Users → New User → Accounting role (read only).

### 4. Test the connection

```bash
npx @modelcontextprotocol/inspector python server.py
```

Opens at `http://localhost:5173`. Click **Connect → Tools → list_companies → Run**. You should see your companies returned immediately.

---

## Connect to Claude Desktop

### Locate the config file

| OS | Path |
|----|------|
| Windows (Store app) | `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude_desktop_config.json` |
| Windows (direct install) | `%APPDATA%\Claude\claude_desktop_config.json` |
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |

You can also find it via **Claude Desktop → Settings → Developer → Edit Config**.

### Add the server

```json
{
  "mcpServers": {
    "odoo-gl": {
      "command": "python",
      "args": ["C:\\full\\path\\to\\odoo19-mcp-server\\server.py"],
      "env": {
        "ODOO_URL": "https://your-odoo-instance.com",
        "ODOO_DB": "your_database_name",
        "ODOO_USER": "your_login@example.com",
        "ODOO_PASSWORD": "your_password"
      }
    }
  }
}
```

> **Windows note:** Use the full Python executable path if `python` resolves to the Microsoft Store stub. Find it with `(Get-Command python).Source` in PowerShell.

Fully quit and restart Claude Desktop. The `odoo-gl` server will appear under **Settings → Developer → Local MCP servers** and in the **+** menu in the chat input.

---

## Connect to Claude Code

```bash
claude mcp add odoo-gl python /full/path/to/odoo19-mcp-server/server.py \
  -e ODOO_URL=https://your-odoo-instance.com \
  -e ODOO_DB=your_database_name \
  -e ODOO_USER=your_login@example.com \
  -e ODOO_PASSWORD=your_password
```

---

## Architecture

```
Claude Desktop / Claude Code
        │
        │  MCP protocol (stdio / JSON-RPC 2.0)
        ▼
  server.py  (FastMCP)
        │
        │  XML-RPC 2.0
        ▼
  Odoo 19
  (account.move.line, account.account, account.move, res.company, res.partner)
```

The server is stateless. Each tool call is an independent XML-RPC request. Authentication uses a single UID cached for the process lifetime.

---

## Extending

To add a new tool, add a `@mcp.tool()` decorated function to `server.py`. FastMCP automatically generates the JSON schema from Python type hints and the docstring.

```python
@mcp.tool()
def my_new_tool(account_code: str, company_id: Optional[int] = None) -> str:
    """
    Describe what this tool does — Claude reads this to decide when to call it.
    """
    # your XML-RPC logic here
    ...
```

---

## Troubleshooting

**Authentication failed**
- Verify the DB name exactly — on self-hosted Odoo use `POST /web/database/list` to retrieve it.
- Check that the user account is not archived in Odoo.

**`No module named 'mcp'`**
- Use `python -m pip install "mcp[cli]"` to install into the correct Python environment.
- In the Claude Desktop config, use the full path to your Python executable rather than just `"python"`.

**Server not appearing in Claude Desktop**
- The Windows Store version uses a non-standard config path — see the table above.
- After editing the config, fully quit Claude Desktop from the system tray before reopening.

---

## Security

- Never commit `.env` to version control. It is listed in `.gitignore`.
- Use a read-only Odoo service account, not your personal admin credentials.
- The server runs locally over stdio — no network port is exposed.
- Credentials in `claude_desktop_config.json` are stored in plain text on disk. Apply appropriate file system permissions.

---

## License

MIT
