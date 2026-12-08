# LumiPy on Windows with uv

This guide shows how to install and use LumiPy on Windows with [uv](https://docs.astral.sh/uv/) instead of `pip`. uv installs Python itself, creates the virtual environment and resolves the packages, so no separate Python installation is needed.

It covers two things:

- **Script development** on any Windows PC (with or without a Luminosa system attached)
- **LumiPyMCP**, the AI-agent tool, which runs on uv

> **On the Luminosa PC itself**, scripts that control the microscope run inside the Luminosa software (PyEdit), which brings its own Python environment and the `pq*` modules. You do not need uv for that. Use uv for developing scripts on another PC and for running the MCP server.

## 1. Install uv

Open PowerShell or CMD and run:

```powershell
winget install --id=astral-sh.uv -e
```

If winget is not available, use the install script instead:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Close and reopen the terminal, then check:

```powershell
uv --version
```

If `uv` is not recognized, add `%USERPROFILE%\.local\bin` to your user `Path` (Start menu → **Edit environment variables for your account** → **Path** → **New**) and restart the terminal.

## 2. Create a project and install LumiPy

```powershell
mkdir my-lumipy-scripts
cd my-lumipy-scripts
uv init --python 3.13
uv add PicoQuant-LumiPy
```

- `uv init` creates `pyproject.toml` and a sample `main.py`. Python 3.13 matches Luminosa's built-in environment; any version from 3.9 on works. uv downloads it if it is not installed.
- `uv add` creates the `.venv` folder, installs `PicoQuant-LumiPy` (and `numpy`) into it, and records the dependency in `pyproject.toml` and `uv.lock`.

Add further packages the same way, for example `uv add matplotlib`.

To update LumiPy later:

```powershell
uv lock --upgrade-package picoquant-lumipy
uv sync
```

## 3. Run a script

Save this as `first_test.py` in the project folder:

```python
from pqlumi import measurement
import pqtool

measurement.img_conf.stop_on_num_frames = True
measurement.img_conf.num_frames = 1

measurement.start_meas('image')
while measurement.meas_status():
    print(f"Measurement running: {measurement.get_elapsed_meas_time():.1f} s")
    pqtool.gui_sleep(500)

for name in measurement.get_analysis_names():
    print(f"Available analysis: {name}")
```

Run it with:

```powershell
uv run first_test.py
```

`uv run` uses the project's `.venv` automatically; there is nothing to activate.

### What to expect without a microscope

Outside the Luminosa software the hardware modules are not available, so LumiPy switches to a built-in fake mode and prints:

```text
Could not import delphi_pqlumi module. Using fake module instead.
```

This is normal. All functions can be called and return placeholder values (`0`, `False`, `fake_analysis_name`, ...). You get code completion, docstrings and syntax checking, but no real measurement. To control the microscope, run the same script in Luminosa's PyEdit.

### Run the demos

Download or clone the [LumiPy repository](https://github.com/PicoQuant/LumiPy) and run a demo from your project folder:

```powershell
uv run C:\path\to\LumiPy\demos\Demo_pqlumi_0_GetParam.py
```

### Use the environment in your editor

Point your editor to the interpreter uv created:

```text
<project folder>\.venv\Scripts\python.exe
```

In VS Code: **Python: Select Interpreter**, then choose the `.venv` entry of the project.

### One-off use without a project

```powershell
uv run --with PicoQuant-LumiPy python
```

This starts a Python prompt in a temporary environment that has LumiPy installed.

## 4. LumiPyMCP with uv

> Read the [Disclaimer](../MCPTool/Disclaimer.md) first. LumiPyMCP executes AI-generated code on the microscope PC.

### Claude Desktop: use the extension

For Claude Desktop, install the `LumiPyMCP-<version>.mcpb` extension. It needs only uv (section 1) and contains everything else. The step-by-step instructions are in the [MCPTool README](../MCPTool/README.md#quick-start-claude-desktop-on-the-luminosa-pc-recommended).

### Other clients: start the server with uvx

The PyPI package provides the MCP server as the command `picoquant-lumipy-mcp`. With `uvx` it starts without cloning the repository and without editing a path.

> This needs `PicoQuant-LumiPy` **1.2.0 or newer**. In 1.1.0 the `get_context` tool fails, because the package did not contain `LumiPy.md`.

```powershell
uvx --python 3.12 --from "PicoQuant-LumiPy[mcp]" picoquant-lumipy-mcp
```

The command waits for an MCP client on standard input; stop it with `Ctrl+C`. Normally you do not start it yourself but let the AI client do it. Add this block to the client's MCP configuration (LM Studio: `mcp.json`; Claude Desktop without the extension: **Settings → Developer → Edit config**):

```json
{
  "mcpServers": {
    "LumiPyMCPTool": {
      "command": "uvx",
      "args": [
        "--python", "3.12",
        "--from", "PicoQuant-LumiPy[mcp]",
        "picoquant-lumipy-mcp"
      ],
      "env": {
        "LUMIPY_MCP_LOG_DIR": "C:\\Users\\<user>\\Documents\\LumiPyMCP"
      }
    }
  }
}
```

For [Claude Code](https://claude.com/claude-code), one command does the same:

```powershell
claude mcp add lumipy -s user -e LUMIPY_MCP_LOG_DIR="$env:USERPROFILE\Documents\LumiPyMCP" -- uvx --python 3.12 --from "PicoQuant-LumiPy[mcp]" picoquant-lumipy-mcp
```

In the JSON block, replace `<user>` with your Windows user name. If the client does not find `uvx`, enter the full path that `where uvx` prints as `command`.

### Log files

The MCP server writes `LumiPyMCP_<date>.log` (conversation log) and `LumiPyMCP_<date>.log.py` (the generated code) to the folder named in `LUMIPY_MCP_LOG_DIR`. Set it as shown above: without it, a server started with `uvx` writes into its own install folder inside uv's cache, where the logs are hard to find and are deleted by `uv cache clean`.

### Start the remote server in Luminosa

The MCP tool can only reach the microscope while `lumipy_rce_server.py` is running inside Luminosa:

1. Get the script: ask the AI agent to *show the RCE server script*. The `get_rce_server_script` tool returns the code to paste into PyEdit and also writes `lumipy_rce_server.py` to the log folder. The agent does the same by itself when there is no connection to Luminosa. Alternatively, download [`MCPTool/lumipy_rce_server.py`](../MCPTool/lumipy_rce_server.py).
2. Start the Luminosa software and open PyEdit.
3. Select a Python environment. An environment with no external modules other than `numpy` is strongly recommended.
4. Paste the code into a new script (or open the saved file), run it and keep it running for the whole session. Abort the script to disconnect.

By default the MCP server and the remote server talk to each other on `127.0.0.1:65432`, so both run on the Luminosa PC. For a remote setup see the [installation guide](../MCPTool/LumiPyMCP_Installation_Guide_Troubleshooting.md#remote-setup-optional).

## Troubleshooting

| Problem | Solution |
| --- | --- |
| `uv` is not recognized | Reopen the terminal. If it still fails, add `%USERPROFILE%\.local\bin` to the user `Path`. |
| `Could not import delphi_... Using fake module instead.` | Expected outside Luminosa. The script runs in fake mode. |
| `ModuleNotFoundError: No module named 'pqlumi'` | The script was started with a different Python. Start it with `uv run` from the project folder. |
| Tool calls return `Connection refused — is the executor running on 127.0.0.1:65432?` | `lumipy_rce_server.py` is not running in Luminosa. Start it in PyEdit. |
| `get_context` answers `name 'CONTEXT_FILE' is not defined` | `PicoQuant-LumiPy` 1.1.0 is installed. Use 1.2.0 or newer, or the Claude Desktop extension. |
| Download fails behind a company proxy | Set `HTTPS_PROXY`. If the proxy replaces certificates, also set `UV_NATIVE_TLS=true`. |
