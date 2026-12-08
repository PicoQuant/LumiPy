"""Behaviour of the Claude Desktop extension launcher (mcpb/server/launcher.cjs).

Run with:  uv run --with pytest pytest tests
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LAUNCHER = REPO / "mcpb" / "server" / "launcher.cjs"
MANIFEST = json.loads((REPO / "mcpb" / "manifest.json").read_text(encoding="utf-8"))
MANIFEST_TOOL_NAMES = {tool["name"] for tool in MANIFEST["tools"]}


def test_manifest_lists_exactly_the_tools_of_the_server() -> None:
    """The manifest's tools are shown before the server starts and serve as placeholders; keep them in sync."""
    import re

    server = (REPO / "MCPTool" / "lumipy_mcp_server.py").read_text(encoding="utf-8")
    assert set(re.findall(r"@mcp\.tool\(\)\s+def (\w+)", server)) == MANIFEST_TOOL_NAMES


FAKE_UV = r'''#!{python}
"""Fake uv: records its arguments; acts as a minimal MCP server when 'cached' (or online)."""
import json, os, sys
with open(os.environ["FAKE_UV_LOG"], "a", encoding="utf-8") as log:
    log.write("logdir=" + os.environ.get("LUMIPY_MCP_LOG_DIR", "") + " " + " ".join(sys.argv[1:]) + "\n")
offline = "--offline" in sys.argv
if os.environ.get("FAKE_UV_FAIL") == "1":
    sys.stderr.write("error: 401 Unauthorized\n")
    sys.exit(1)
if offline and os.environ.get("FAKE_UV_CACHED") != "1":
    sys.stderr.write("error: Network connectivity is disabled, but the requested data wasn't found in the cache\n")
    sys.exit(2)
import time
time.sleep(float(os.environ.get("FAKE_UV_DELAY_S", "0")))
for line in sys.stdin:
    message = json.loads(line)
    if message.get("method") == "initialize":
        result = {{"protocolVersion": "2025-06-18", "capabilities": {{"tools": {{}}}}, "serverInfo": {{"name": "fake", "version": "1"}}}}
    elif message.get("method") == "tools/list":
        result = {{"tools": [{{"name": "fake_tool", "inputSchema": {{"type": "object"}}}}]}}
    else:
        continue
    if os.environ.get("FAKE_UV_NOISE") == "1":
        print("Hostname: somewhere", flush=True)
    print(json.dumps({{"jsonrpc": "2.0", "id": message["id"], "result": result}}), flush=True)
'''


def _start_launcher(tmp_path: Path, uv: Path, cached: bool, **extra_env: str) -> tuple[subprocess.Popen, Path]:
    """Start the launcher with a fake (or missing) uv; return the process and the uv call log."""
    calls = tmp_path / "uv-calls.txt"
    env = {
        **os.environ, "HOME": str(tmp_path), "LUMIPY_UV": str(uv), "FAKE_UV_LOG": str(calls),
        "USERPROFILE": str(tmp_path), "APPDATA": str(tmp_path / "AppData"),
        "FAKE_UV_CACHED": "1" if cached else "0",
        **extra_env,
    }
    process = subprocess.Popen(
        ["node", str(LAUNCHER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env=env,
    )
    return process, calls


def _send(process: subprocess.Popen, message: dict) -> None:
    process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()


def _reader(process: subprocess.Popen):
    """Return a queue fed with the launcher's stdout JSON lines by a background thread."""
    import queue
    import threading

    lines: queue.Queue = queue.Queue()

    def pump() -> None:
        for line in process.stdout:
            lines.put(json.loads(line))

    threading.Thread(target=pump, daemon=True).start()
    return lines


def _read_until(lines, predicate, timeout: float = 20.0) -> list[dict]:
    """Collect launcher messages until predicate(message) is true."""
    import queue
    import time

    seen, deadline = [], time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            message = lines.get(timeout=0.2)
        except queue.Empty:
            continue
        seen.append(message)
        if predicate(message):
            return seen
    raise AssertionError(f"launcher did not answer in time; got {seen}")


def _fake_uv(tmp_path: Path) -> Path:
    import sys

    path = tmp_path / "fake-uv"
    path.write_text(FAKE_UV.format(python=sys.executable), encoding="utf-8")
    path.chmod(0o755)
    return path


POSIX_NODE = pytest.mark.skipif(shutil.which("node") is None or os.name == "nt", reason="needs node and a POSIX fake uv")
INIT = {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}


@POSIX_NODE
@pytest.mark.parametrize("cached", [True, False])
def test_launcher_starts_offline_first_and_goes_online_only_when_needed(tmp_path: Path, cached: bool) -> None:
    """A cached install starts with `uv run --offline` only (no index round trip, works with a broken token);
    otherwise the online start follows at once, without the 20 s retry delay."""
    process, calls = _start_launcher(tmp_path, _fake_uv(tmp_path), cached)
    lines = _reader(process)
    try:
        _send(process, INIT)
        _read_until(lines, lambda m: m.get("method") == "notifications/tools/list_changed")
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        replies = _read_until(lines, lambda m: m.get("id") == 1)
        assert replies[-1]["result"]["tools"][0]["name"] == "fake_tool"
    finally:
        process.kill()
    invocations = calls.read_text(encoding="utf-8").splitlines()
    assert " run --offline --no-project --python 3.12 --with fastmcp" in invocations[0]
    assert invocations[0].endswith("lumipy_mcp_server.py")
    if cached:
        assert len(invocations) == 1
    else:
        assert len(invocations) == 2 and "--offline" not in invocations[1]


@POSIX_NODE
def test_missing_uv_is_reported_with_install_hint_instead_of_exiting(tmp_path: Path) -> None:
    """A missing uv must not end the launcher: Claude would only show "Server disconnected"."""
    process, _ = _start_launcher(tmp_path, tmp_path / "no-such-uv", cached=False)
    lines = _reader(process)
    try:
        _send(process, INIT)
        _read_until(lines, lambda m: m.get("id") == 0)
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = _read_until(lines, lambda m: m.get("id") == 1)[-1]["result"]["tools"]
        assert {tool["name"] for tool in tools} == MANIFEST_TOOL_NAMES
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_context", "arguments": {}}})
        message = _read_until(lines, lambda m: m.get("id") == 2)[-1]["error"]["message"]
        assert "uv was not found" in message
        assert "winget install" in message
        assert process.poll() is None  # still running, retries later
    finally:
        process.kill()


@POSIX_NODE
def test_missing_server_file_is_reported_instead_of_exiting(tmp_path: Path) -> None:
    process, calls = _start_launcher(
        tmp_path, _fake_uv(tmp_path), cached=True, LUMIPY_MCP_SERVER=str(tmp_path / "missing.py")
    )
    lines = _reader(process)
    try:
        _send(process, INIT)
        _read_until(lines, lambda m: m.get("id") == 0)
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_context", "arguments": {}}})
        message = _read_until(lines, lambda m: m.get("id") == 2)[-1]["error"]["message"]
        assert "server file is missing" in message
        assert not calls.exists()  # uv was never started
    finally:
        process.kill()


@POSIX_NODE
@pytest.mark.parametrize("configured", ["", "${user_config.log_dir}", "custom"])
def test_log_folder_is_passed_to_the_server(tmp_path: Path, configured: str) -> None:
    """The server gets the configured log folder; an unset setting falls back to Documents/LumiPyMCP."""
    value = str(tmp_path / "custom") if configured == "custom" else configured
    process, calls = _start_launcher(tmp_path, _fake_uv(tmp_path), cached=True, LUMIPY_MCP_LOG_DIR=value)
    lines = _reader(process)
    try:
        _send(process, INIT)
        _read_until(lines, lambda m: m.get("method") == "notifications/tools/list_changed")
    finally:
        process.kill()
    expected = tmp_path / "custom" if configured == "custom" else tmp_path / "Documents" / "LumiPyMCP"
    assert calls.read_text(encoding="utf-8").splitlines()[0].startswith(f"logdir={expected} ")


@POSIX_NODE
def test_stray_server_stdout_is_not_forwarded_to_the_client(tmp_path: Path) -> None:
    """A print() in the server must not corrupt the protocol stream."""
    process, _ = _start_launcher(tmp_path, _fake_uv(tmp_path), cached=True, FAKE_UV_NOISE="1")
    lines = _reader(process)  # the reader fails on a non-JSON line
    try:
        _send(process, INIT)
        _read_until(lines, lambda m: m.get("method") == "notifications/tools/list_changed")
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert _read_until(lines, lambda m: m.get("id") == 1)[-1]["result"]["tools"][0]["name"] == "fake_tool"
    finally:
        process.kill()


@POSIX_NODE
def test_launcher_exits_and_stops_the_child_when_the_client_closes_stdin(tmp_path: Path) -> None:
    """A closed stdin means the client is gone: no background retries, no orphaned uv."""
    process, calls = _start_launcher(tmp_path, _fake_uv(tmp_path), cached=True)
    lines = _reader(process)
    _send(process, INIT)
    _read_until(lines, lambda m: m.get("id") == 0)
    process.stdin.close()
    assert process.wait(timeout=10) == 0


@POSIX_NODE
def test_tools_list_before_ready_is_held_and_answered_by_the_real_server(tmp_path: Path) -> None:
    """Cowork/Code sessions read the tool list once and ignore list_changed, so it must not be answered empty."""
    process, _ = _start_launcher(tmp_path, _fake_uv(tmp_path), cached=True, FAKE_UV_DELAY_S="1.0")
    lines = _reader(process)
    try:
        _send(process, INIT)
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        replies = _read_until(lines, lambda m: m.get("id") == 1)
        assert [tool["name"] for tool in replies[-1]["result"]["tools"]] == ["fake_tool"]
    finally:
        process.kill()


@POSIX_NODE
def test_failed_start_answers_tools_list_with_manifest_placeholders(tmp_path: Path) -> None:
    """When the server cannot start, the client still sees the tools (from the manifest); calls give the reason."""
    process, _ = _start_launcher(tmp_path, _fake_uv(tmp_path), cached=False, FAKE_UV_FAIL="1")
    lines = _reader(process)
    try:
        _send(process, INIT)
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = _read_until(lines, lambda m: m.get("id") == 1)[-1]["result"]["tools"]
        assert {tool["name"] for tool in tools} == MANIFEST_TOOL_NAMES
        assert all(tool["description"] and tool["inputSchema"]["type"] == "object" for tool in tools)
        _send(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_context", "arguments": {}}})
        message = _read_until(lines, lambda m: m.get("id") == 2)[-1]["error"]["message"]
        assert "401 Unauthorized" in message
    finally:
        process.kill()


@POSIX_NODE
def test_tools_list_held_too_long_falls_back_to_placeholders_then_server_takes_over(tmp_path: Path) -> None:
    """A slow first install answers the held tools/list with placeholders; calls work once the server is up."""
    process, _ = _start_launcher(
        tmp_path, _fake_uv(tmp_path), cached=True, FAKE_UV_DELAY_S="2.0", LUMIPY_TOOLS_LIST_HOLD_MS="300"
    )
    lines = _reader(process)
    try:
        _send(process, INIT)
        _send(process, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = _read_until(lines, lambda m: m.get("id") == 1)[-1]["result"]["tools"]
        assert {tool["name"] for tool in tools} == MANIFEST_TOOL_NAMES
        _read_until(lines, lambda m: m.get("method") == "notifications/tools/list_changed")
        _send(process, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        assert [tool["name"] for tool in _read_until(lines, lambda m: m.get("id") == 3)[-1]["result"]["tools"]] == ["fake_tool"]
    finally:
        process.kill()
