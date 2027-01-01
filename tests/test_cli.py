"""Exercise the installed command using an isolated environment and a local HTTP service."""

import asyncio
import json
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.fixture
def cli():
    exe = shutil.which("odoo-gl")
    if not exe:
        pytest.skip("Install the project with pip install . to run CLI tests")
    return exe


def invoke(cli, *args):
    return subprocess.run(
        [cli, *args],
        capture_output=True,
        text=True,
        timeout=40,
        env={key: value for key, value in os.environ.items() if not key.startswith("ODOO_")},
    )


def test_offline(cli, tmp_path):
    assert "odoo-gl" in invoke(cli, "--version").stdout
    assert "serve" in invoke(cli, "--help").stdout
    assert len(invoke(cli, "tools").stdout.splitlines()) == 12
    result = invoke(cli, "--env-file", tmp_path / "absent", "check")
    assert result.returncode == 2 and "Cannot read" in result.stderr
    assert invoke(cli, "check").returncode == 1


def test_check_and_serve(cli, tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, data):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            assert self.path == "/web/version"
            self.reply({"version_info": [19, 0]})

        def do_POST(self):
            assert self.path == "/json/2/res.company/search_read"
            assert self.headers["Authorization"] == "bearer test-token"
            assert self.headers["X-Odoo-Database"] == "demo"
            self.reply([{"id": 1, "name": "Demo", "currency_id": [1, "USD"]}])

    async def connect(args):
        config = StdioServerParameters(command=cli, args=[*args, "serve"])
        async with (
            stdio_client(config) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            response = await client.call_tool("list_companies", {})
            assert not response.isError and "Demo" in response.content[0].text

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        worker = Thread(target=http.serve_forever, daemon=True)
        worker.start()
        config = tmp_path / "test.env"
        config.write_text(
            f"ODOO_URL=http://127.0.0.1:{http.server_port}\nODOO_DB=demo\nODOO_API_KEY=test-token\n"
        )
        args = ["--env-file", str(config)]
        try:
            result = invoke(cli, *args, "check")
            assert result.returncode == 0 and "accessible companies: 1" in result.stdout
            assert "test-token" not in result.stdout + result.stderr
            asyncio.run(connect(args))
        finally:
            http.shutdown()
            worker.join()
