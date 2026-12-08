from fastmcp import FastMCP
import os
import socket
import sys
import time
import struct
import logging

# RCE server IP and PORT
HOST = "127.0.0.1" # localhost; change this if run remotely
PORT = 65432

# Folder for the conversation log (.log) and the generated code (.log.py).
# Default: next to this file. Set LUMIPY_MCP_LOG_DIR to use another folder
# (the Claude Desktop extension does; an installed package would otherwise
# write into its own install folder).
LOG_DIR = os.environ.get("LUMIPY_MCP_LOG_DIR") or os.path.dirname(os.path.abspath(__file__))
try:
    os.makedirs(LOG_DIR, exist_ok=True)
except OSError:
    LOG_DIR = os.path.dirname(os.path.abspath(__file__))

LOG_FILE = os.path.join(
    LOG_DIR,
    "LumiPyMCP_" + time.strftime("%Y_%m_%d", time.localtime()) + ".log",
)

LOG_FILE2 = os.path.join(
    LOG_DIR,
    "LumiPyMCP_" + time.strftime("%Y_%m_%d", time.localtime()) + ".log.py",
)

logging.basicConfig(
    filename=LOG_FILE,
    encoding="utf-8",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# stdout carries the MCP protocol (stdio transport); status output goes to stderr.
print(f"Hostname: {socket.gethostname()} ({HOST}:{PORT})", file=sys.stderr)
print(f"Log folder: {LOG_DIR}", file=sys.stderr)


RCE_SCRIPT_NAME = "lumipy_rce_server.py"


def _find_data_file(name):
    """Return the path of a file shipped with this server, or None.

    It lies next to this file (repository checkout, Claude Desktop extension)
    or in <prefix>/share/picoquant-lumipy (PyPI package).
    """
    candidates = [
        os.path.join(os.path.dirname(os.path.abspath(__file__)), name),
        os.path.join(sys.prefix, "share", "picoquant-lumipy", name),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return None


def _find_context_file():
    """Return the path of LumiPy.md, or None if it is not installed."""
    return _find_data_file("LumiPy.md")


NOT_CONNECTED_HINT = (
    "The MCP tool has no connection to Luminosa: the remote server script "
    f"{RCE_SCRIPT_NAME} is not running there. Do this now: call the get_rce_server_script tool "
    "and show the user the complete code it returns in one Python code block, unchanged, "
    "together with the steps to run it in Luminosa (PyEdit). Then ask the user to tell you "
    "when the script is running and try again."
)


mcp = FastMCP("LumiPyMCPTool")


def log_to_file(log: str):
    """
    Write a log to a file.

    Parameters
    ----------
    log : str
        The log to write to the file.

    Notes
    -----
    If the file does not exist, it will be created.
    If the file already exists, the log will be appended to the end of the file.
    """

    if not os.path.exists(LOG_FILE2):
        with open(LOG_FILE2, 'w', encoding='utf-8') as f:
            f.write('')

    with open(LOG_FILE2, 'a', encoding='utf-8') as f:
        f.write(log)

def send_code(code: str = "", timeout: int = 10) -> str:
    """
    Send code to the local executor over TCP and return the output.

    Parameters
    ----------
    code : str
        The Python code (or special command) to send.
    timeout : int
        Execution timeout in seconds.

    Returns
    -------
    str
        The output returned by the executor, or an error message.
    """
    if not code:
        return ""

    try:
        encoded = code.encode("utf-8")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout + 5)  # network timeout slightly above exec timeout
            sock.connect((HOST, PORT))
            sock.sendall(struct.pack(">II", len(encoded), timeout) + encoded)
            sock.shutdown(socket.SHUT_WR)

            response = b""
            while chunk := sock.recv(4096):
                response += chunk

        return response.decode("utf-8")

    except ConnectionRefusedError:
        msg = f"Connection refused — is the executor running on {HOST}:{PORT}?"
        logger.error(msg)
        return f"Error: {msg}\n{NOT_CONNECTED_HINT}"
    except socket.timeout:
        msg = f"Socket timed out waiting for a response (timeout={timeout}s)"
        logger.error(msg)
        return f"Error: {msg}"
    except OSError as e:
        logger.error("Socket error: %s", e)
        return f"Error: {e}"

def _run_tool(tool_name: str, code: str, timeout: int = 10) -> str:
    """Log a tool call, execute it, log the response, and return the result."""
    logger.info("Tool called: %s", tool_name)
    logger.info("Code:\n%s", code)

    t = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    text = f"\n#========== LLM Call ({t}): {tool_name}({str(timeout)}) ==========\n{code}"
    log_to_file(text)

    out = send_code(code, timeout)

    logger.info("Response:\n%s", out)

    text = f"\n#========== Python Response: ==========\n'''\n{out}'''"
    log_to_file(text)

    return out


def get_environment_info() -> str:
    """
    Retrieve information about the local Python execution environment.

    Returns details such as the Python version, installed packages,
    and other runtime properties of the executor process.

    Returns
    -------
    str
        A description of the current execution environment.
    """
    return _run_tool("get_environment_info", "__get_environment_info__")

def get_system_config() -> str:
    """
    Retrieve the Luminosa microscope system configuration.

    Returns
    -------
    str
        The current system configuration as a xml string.
    """
    return _run_tool("get_system_config", "__get_system_config__")


@mcp.tool()
def get_context() -> str:
    """
    Retrieve LumiPy library documentation as context for the current request.

    Call this before writing any LumiPy code so that the correct API,
    conventions, and examples are available.

    Returns
    -------
    str
        The full contents of LumiPy.md wrapped with instructional preamble,
        or an error message if the context file cannot be found.
    """
    logger.info("Tool called: get_context")

    context_file = _find_context_file()
    if context_file is None:
        msg = "Context file LumiPy.md not found"
        logger.warning(msg)
        return f"Warning: {msg}"

    out = '''
# YOUR ROLE

Your are a help assistant for PicoQuant's Luminosa microscope system with access to a local python environment via MCP tools.
You answer user questions, provide system information and help to develop measurement scripts for workflow automation.
You can run or test generated code directly in the local python environment by calling the "execute_python_code" tool and check for its response.
To access the microscope hardware you use **LumiPy**, a Python interface for controlling and acquiring data from Luminosa.

'''
    with open(context_file, "r", encoding="utf-8") as f:
        content = f.read()

    out += content
    out += "\n\n# Luminosa system configuration:\n\n"
    out += get_system_config()
    out += "\n\n# Information about the local python environment:\n\n"
    out += get_environment_info()
    out += "\n\nNow continue with the user request"
    return out

@mcp.tool()
def execute_python_code(code: str, timeout: int) -> str:
    """
    Execute Python code and return the captured output as a string.

    Every print statement in the code will be captured and returned.
    If an error occurs during execution, it is captured as part of the output.

    A resonable timeout appropriate for the code to be executed must be provided.
    If this timeout is exceeded, the function will return with a status message but the code is still running on the executor.
    To get the status of the running code (and all of its printed output to far) use the `get_last_response` tool.
    To abort the running code, use the `abort_code_execution` tool.

    Parameters
    ----------
    code : str
        The Python code to execute.
    timeout : int
        Maximum number of seconds to allow the code to run (default: 10).

    Returns
    -------
    str
        Captured stdout and any error messages from the execution.
    """
    return _run_tool("execute_python_code", code, timeout)

@mcp.tool()
def get_last_response() -> str:
    """
    Retrieve the output from the most recent code execution including partial output for a still-running code block.

    Useful when a previous execution has timed out or needs to be re-examined
    without re-running the code.

    Returns
    -------
    str
        The output produced by the last executed code block.
    """
    return _run_tool("get_last_response", "__get_last_output__")

@mcp.tool()
def abort_code_execution() -> str:
    """
    Abort the currently running code execution.

    Sends a signal to the executor to terminate the active execution thread.
    Use this if a code block is taking too long or has entered an infinite loop.

    Returns
    -------
    str
        A confirmation message indicating whether the abort succeeded.
    """
    return _run_tool("abort_code_execution", "__kill_execution__")

@mcp.tool()
def get_rce_server_script(include_source: bool = True) -> str:
    """
    Return the code of lumipy_rce_server.py for the user to paste into Luminosa.

    lumipy_rce_server.py is the remote execution server that must run inside
    Luminosa (PyEdit) before any other tool can reach the microscope. Call this
    tool when another tool reports "Connection refused" or the user asks how
    to connect, then show the user the complete code in one Python code block,
    exactly as returned (no changes, no omissions, no summary), with the steps
    to run it. The script is also saved as a file on this PC.

    Parameters
    ----------
    include_source : bool
        Return the source code of the script (default: True). Set it to False
        to get only the path of the saved file and the steps.

    Returns
    -------
    str
        The steps to start the script in Luminosa, the path of the saved
        copy, and the source code.
    """
    logger.info("Tool called: get_rce_server_script")

    source_file = _find_data_file(RCE_SCRIPT_NAME)
    if source_file is None:
        return (
            f"Error: {RCE_SCRIPT_NAME} is not part of this installation. Download it from "
            "https://github.com/PicoQuant/LumiPy/tree/main/MCPTool"
        )
    with open(source_file, "r", encoding="utf-8") as f:
        source = f.read()

    # Also keep a copy as a file: opening it in PyEdit is the alternative to
    # copy and paste.
    target = os.path.join(LOG_DIR, RCE_SCRIPT_NAME)
    saved = True
    if os.path.abspath(target) != os.path.abspath(source_file):
        try:
            with open(target, "w", encoding="utf-8", newline="") as f:
                f.write(source)
        except OSError as e:
            logger.error("Cannot write %s: %s", target, e)
            saved = False

    out = (
        "Show the user these steps and the complete code below in one Python code block, "
        "exactly as given (no changes, no omissions).\n\n"
        "Steps for the user:\n"
        "1. Start the Luminosa software and open PyEdit.\n"
        "2. Select a Python environment (preferably one with only numpy installed).\n"
        "3. Create a new script in PyEdit, paste the complete code into it and run it.\n"
        "4. Keep the script running for the whole session. Abort it to disconnect the AI agent from the microscope.\n"
    )
    if saved:
        out += f"\nInstead of copy and paste, the user can open this file in PyEdit and run it: {target}\n"
    if include_source:
        out += f"\nCode of {RCE_SCRIPT_NAME}:\n\n```python\n{source}\n```\n"
    return out

def main():
    mcp.run()

if __name__ == "__main__":
    main()
