# odoo19-mcp-server

A Model Context Protocol (MCP) server that connects Claude Desktop and Claude Code directly to an Odoo 19 general ledger. Ask Claude natural language questions about your chart of accounts, trial balance, journal entries, and outstanding items — across multiple companies in a single Odoo database.

Built with [FastMCP](https://github.com/jlowin/fastmcp) and Odoo's XML-RPC API.

---

## What it does

Instead of logging into Odoo and navigating reports manually, you can ask Claude:

> *"Show me the trial balance for company_id=1 for Q1 2025"*
> *"What is the balance on account 12700001 as at 31 December 2025?"*
> *"Give me the full ledger for account 13300001 from January to March 2025"*
> *"Show all unreconciled items on our AR account as at today"*
> *"Pull the full detail for journal entry MISC/2025/00001"*

Claude calls the MCP tools, queries Odoo live via XML-RPC, and returns formatted results in the chat.

---

## Tools

| Tool | Description |
|------|-------------|
| `list_companies` | List all companies in the database with their IDs and currencies. Start here. |
| `search_accounts` | Search the chart of accounts by code prefix or name keyword. |
| `get_trial_balance` | Period trial balance with debit, credit, and net balance per account. |
| `get_account_ledger` | Full GL drill-down for one account with running balance, in date order. |
| `get_account_balance` | Cumulative posted balance on one account as at a specific date. |
| `get_journal_entry` | Full detail for a journal entry by reference name (e.g. `MISC/2025/00001`). |
| `get_outstanding_items` | All unreconciled posted items on a reconcilable account as at a date. |

All tools accept an optional `company_id` parameter for multi-company filtering. Run `list_companies` first to get the correct IDs.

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

`mcp[cli]` and `python-dotenv` are the only dependencies. Odoo XML-RPC uses Python's standard library `xmlrpc.client`.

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

Opens at `http://localhost:5173`. Click **Connect → Tools → list_companies → Run**. You should see your companies returned.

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
  (account.move.line, account.account, account.move, res.company)
```

The server is stateless. Each tool call is an independent XML-RPC request. Authentication uses a single UID cached for the process lifetime.

---

## Extending

To add a new tool, add a `@mcp.tool()` decorated function to `server.py`. FastMCP automatically generates the JSON schema from Python type hints and the docstring — no manual schema definition needed.

```python
@mcp.tool()
def my_new_tool(account_code: str, company_id: Optional[int] = None) -> str:
    """
    Describe what this tool does here — Claude reads this description
    to decide when to call the tool.
    """
    # your XML-RPC logic here
    ...
```

### Suggested next tools

| Tool | Use case |
|------|----------|
| `get_aged_receivables` | AR aging buckets by partner — collections prioritisation |
| `get_intercompany_balance` | Balance between two entities — intercompany recon |
| `get_vat_summary` | VAT control account vs filing — tax reconciliation |
| `get_cashflow_period` | Operating cash movements — liquidity monitoring |
| `get_partner_statement` | Full AR/AP statement for one partner |

---

## Troubleshooting

**Authentication failed**
- Verify credentials with: `curl -X POST https://your-odoo.com/xmlrpc/2/common ...`
- Check the DB name exactly — on self-hosted Odoo it is often not what you expect. Use `POST /web/database/list` to retrieve it.

**`No module named 'mcp'`**
- Use `python -m pip install "mcp[cli]"` rather than `pip install` to ensure you install into the correct Python environment.
- In the Claude Desktop config, use the full path to your Python executable rather than just `"python"`.

**Server not appearing in Claude Desktop**
- The Windows Store version of Claude Desktop uses a non-standard config path — see the table above.
- After editing the config, fully quit Claude Desktop from the system tray before reopening.

**`<boolean>0</boolean>` from XML-RPC authenticate**
- Wrong password, or the user account is archived in Odoo.
- Some self-hosted instances require the login field rather than email — check Settings → Users.

---

## Security

- Never commit `.env` to version control. It is listed in `.gitignore`.
- Use a read-only Odoo service account, not your personal admin credentials.
- The server runs locally over stdio — no network port is exposed.
- Credentials in `claude_desktop_config.json` are stored in plain text on disk. Apply appropriate file system permissions.

---

## License

MIT
