"""Command line entry point for the installed package."""

import argparse
import asyncio
from importlib.metadata import version
from pathlib import Path
import sys

from dotenv import load_dotenv


def main(argv=None):
    parser = argparse.ArgumentParser(prog="odoo-gl", description=__doc__)
    parser.add_argument(
        "--version", action="version", version="%(prog)s " + version("odoo19-gl-mcp")
    )
    parser.add_argument("--env-file", type=Path, help="Explicit path to a local .env file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tools", help="List available tools without contacting Odoo")
    commands.add_parser("check", help="Verify Odoo 19 and read company access")
    commands.add_parser("serve", help="Run the MCP server over stdio")
    args = parser.parse_args(argv)
    if args.env_file is not None:
        try:
            with args.env_file.open(encoding="utf-8-sig") as stream:
                load_dotenv(stream=stream, interpolate=False, override=False)
        except (OSError, UnicodeError):
            parser.error("Cannot read the specified environment file")

    from . import server

    if args.command == "tools":
        for tool in asyncio.run(server.mcp.list_tools()):
            print(tool.name)
        return 0

    try:
        server._validate_config()
        if args.command == "serve":
            server.mcp.run()
        else:
            if server.odoo_major_version() != 19:
                raise ValueError("Expected Odoo 19")
            companies = server._call("res.company", "search_read", [], {"fields": ["id"]})
            if not companies:
                raise ValueError("No readable companies")
            print(f"Odoo 19 OK | {server.ODOO_API} | accessible companies: {len(companies)}")
        return 0
    except (ValueError, RuntimeError) as exc:
        print(f"odoo-gl: {exc}", file=sys.stderr)
    except Exception:
        print("odoo-gl: Check Odoo connectivity and server version.", file=sys.stderr)
    return 1
