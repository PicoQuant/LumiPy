"use strict";

// LumiPyMCP launcher / warm-up shim for the Claude Desktop extension.
//
// The real server is lumipy_mcp_server.py (bundled next to this file together
// with LumiPy.md), run as `uv run --with fastmcp lumipy_mcp_server.py`. The
// first start has to download a Python interpreter and fastmcp, which can take
// longer than Claude Desktop waits for a server to connect.
//
// So this launcher speaks just enough of the MCP stdio protocol to answer the
// client's `initialize` at once, starts uv in the background, and forwards
// every message once the real server is up. A `tools/list` that arrives before
// then is held (up to 40 s) and answered by the real server, because Cowork and
// Code sessions read the tool list once and ignore
// `notifications/tools/list_changed`; on a failed start or timeout the client
// gets the manifest's tools as placeholders (calls then return the reason).
//
// Each attempt first runs `uv run --offline` (the cached environment: no index
// round trip, works without network) and goes online only when that fails
// (first start, new fastmcp requirement). A missing uv or a missing server file
// never ends the launcher before the handshake: Claude would only show "Server
// disconnected". The reason is returned on every tool call instead.
//
// Built-in modules only (Node ships with Claude Desktop; nothing is vendored).

const { spawn } = require("node:child_process");
const { existsSync, mkdirSync, appendFileSync, readFileSync } = require("node:fs");
const { homedir, tmpdir } = require("node:os");
const { join, delimiter } = require("node:path");
const readline = require("node:readline");

const PYTHON_VERSION = "3.12";
// Upper bound: a new fastmcp major must not break an installed extension.
const FASTMCP_REQUIREMENT = "fastmcp>=2,<5";
const FAKE_INIT_AFTER_MS = 2500; // answer initialize ourselves if uv is slower
const RETRY_DELAY_MS = 20000; // start uv again after a failed start
const PROTOCOL_FALLBACK = "2025-06-18";
const CHILD_INIT_ID = "__lumipymcp_launcher_init__";
const UV_INSTALL_HINT =
  "Install uv (https://docs.astral.sh/uv/getting-started/installation/; on Windows: " +
  "winget install --id=astral-sh.uv -e   or   " +
  'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"), ' +
  "then restart Claude Desktop.";

// --- diagnostic log --------------------------------------------------------
const HOME = process.env.HOME || process.env.USERPROFILE || homedir();
// Next to Claude Desktop's own logs.
const logDir =
  process.platform === "win32"
    ? join(process.env.APPDATA || join(HOME, "AppData", "Roaming"), "Claude", "logs")
    : process.platform === "darwin"
      ? join(HOME, "Library", "Logs", "Claude")
      : join(process.env.XDG_CONFIG_HOME || join(HOME, ".config"), "Claude", "logs");
let logPath;
try {
  mkdirSync(logDir, { recursive: true });
  logPath = join(logDir, "lumipymcp-launcher.log");
} catch {
  logPath = join(tmpdir(), "lumipymcp-launcher.log");
}
const log = (msg) => {
  try {
    appendFileSync(logPath, `${new Date().toISOString()} ${msg}\n`);
  } catch {
    /* best effort */
  }
};

// --- child environment -----------------------------------------------------
// A GUI-launched process often has a minimal PATH. Add the usual user tool
// folders so uv can reuse an installed Python and its cache.
const extraPathDirs = (
  process.platform === "win32"
    ? [
        process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, "Microsoft", "WinGet", "Links"),
        process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, "Programs", "Python", "Python313"),
        process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, "Programs", "Python", "Python312"),
        join(HOME, ".local", "bin"),
      ]
    : ["/opt/homebrew/bin", "/usr/local/bin", join(HOME, ".local", "bin"), join(HOME, ".pyenv", "shims")]
).filter(Boolean);

const pathParts = (process.env.PATH || "").split(delimiter).filter(Boolean);
for (const dir of extraPathDirs) {
  if (existsSync(dir) && !pathParts.includes(dir)) pathParts.push(dir);
}

// Folder for the server's conversation log and the generated scripts. The
// manifest passes the user's setting; an unset setting arrives empty or as the
// unreplaced "${user_config...}" text.
const configuredLogDir = (process.env.LUMIPY_MCP_LOG_DIR || "").trim();
const mcpLogDir =
  configuredLogDir && !configuredLogDir.includes("${") ? configuredLogDir : join(HOME, "Documents", "LumiPyMCP");

const childEnv = {
  ...process.env,
  PATH: pathParts.join(delimiter),
  UV_HTTP_TIMEOUT: process.env.UV_HTTP_TIMEOUT || "180",
  LUMIPY_MCP_LOG_DIR: mcpLogDir,
  PYTHONUNBUFFERED: "1",
  PYTHONIOENCODING: "utf-8",
};

// --- manifest: version (for the log) and tool placeholders -------------------
let VERSION = "unknown";
let MANIFEST_TOOLS = [];
try {
  const manifest = JSON.parse(readFileSync(join(__dirname, "..", "manifest.json"), "utf8"));
  if (typeof manifest.version === "string") VERSION = manifest.version;
  MANIFEST_TOOLS = (manifest.tools || []).map((t) => ({
    name: t.name,
    description: t.description,
    inputSchema: { type: "object", additionalProperties: true },
  }));
} catch (error) {
  log(`cannot read manifest.json: ${error.message}`);
}

// --- server script -----------------------------------------------------------
// Bundled next to this file by the release build; in a repository checkout it
// is in MCPTool/. LUMIPY_MCP_SERVER names another file.
let configError = null; // set instead of exiting: reported on tool calls
const serverCandidates = process.env.LUMIPY_MCP_SERVER
  ? [process.env.LUMIPY_MCP_SERVER]
  : [join(__dirname, "lumipy_mcp_server.py"), join(__dirname, "..", "..", "MCPTool", "lumipy_mcp_server.py")];
const serverScript = serverCandidates.find((candidate) => existsSync(candidate));
if (!serverScript) {
  configError = `The LumiPyMCP server file is missing (looked for ${serverCandidates.join(", ")}). Reinstall the extension.`;
  console.error(configError);
  log(configError);
}

// --- locate uv ---------------------------------------------------------------
const uvCandidates =
  process.platform === "win32"
    ? [
        process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, "Microsoft", "WinGet", "Links", "uv.exe"),
        join(HOME, ".local", "bin", "uv.exe"),
        join(HOME, ".cargo", "bin", "uv.exe"),
      ].filter(Boolean)
    : [join(HOME, ".local", "bin", "uv"), "/opt/homebrew/bin/uv", "/usr/local/bin/uv", join(HOME, ".cargo", "bin", "uv")];
// LUMIPY_UV names uv explicitly (uv installed somewhere unusual).
if (process.env.LUMIPY_UV) uvCandidates.splice(0, uvCandidates.length, process.env.LUMIPY_UV);
const uv = process.env.LUMIPY_UV || uvCandidates.find((candidate) => existsSync(candidate)) || "uv";
const uvArgs = [
  "run",
  "--no-project", // never pick up a pyproject.toml from the working directory
  // Pin the Python: on a bare PATH uv otherwise takes whatever system Python
  // it finds; with a version it fetches a managed one on any OS.
  "--python",
  PYTHON_VERSION,
  "--with",
  FASTMCP_REQUIREMENT,
  serverScript,
];

// --- state -------------------------------------------------------------------
let phase = configError ? "failed" : "starting"; // starting | ready | failed
let child = null;
let childInitResult = null;
let childErrTail = configError || "";
let clientInitReq = null;
let clientInitAnswered = false;
let fakeInitTimer = null;
let retryTimer = null;
// tools/list requests that arrive before the real server is up are held, not
// answered with []. Released when the server is ready, or answered with the
// manifest's tools as placeholders on timeout or failure.
const TOOLS_LIST_HOLD_MS = Number(process.env.LUMIPY_TOOLS_LIST_HOLD_MS) || 40000;
const pendingToolsList = []; // { line, id, timer }

const send = (obj) => {
  try {
    process.stdout.write(`${JSON.stringify(obj)}\n`);
  } catch {
    /* client gone */
  }
};

const answerPendingWithStubs = () => {
  while (pendingToolsList.length) {
    const p = pendingToolsList.shift();
    clearTimeout(p.timer);
    send({ jsonrpc: "2.0", id: p.id, result: { tools: MANIFEST_TOOLS } });
  }
};
const flushPendingToChild = () => {
  while (pendingToolsList.length) {
    const p = pendingToolsList.shift();
    clearTimeout(p.timer);
    child.stdin.write(`${p.line}\n`);
  }
};

const staticInitializeResult = (protocolVersion) => ({
  protocolVersion: protocolVersion || PROTOCOL_FALLBACK,
  serverInfo: { name: "LumiPyMCPTool", version: "starting" },
  capabilities: {
    tools: { listChanged: true },
    resources: { listChanged: false, subscribe: false },
    prompts: { listChanged: false },
    experimental: {},
  },
});

const answerClientInit = (result) => {
  if (clientInitAnswered || !clientInitReq) return;
  send({ jsonrpc: "2.0", id: clientInitReq.id, result });
  clientInitAnswered = true;
};

// --- client -> launcher ------------------------------------------------------
const clientInput = readline.createInterface({ input: process.stdin });
// The client closed stdin: it is gone, so stop the child and exit instead of
// retrying in the background with nobody listening.
clientInput.on("close", () => {
  log("client closed stdin; exiting");
  if (retryTimer) clearTimeout(retryTimer);
  if (child) child.kill();
  process.exit(0);
});
clientInput.on("line", (line) => {
  if (!line.trim()) return;

  if (phase === "ready" && child && child.stdin.writable) {
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
      child.stdin.write(`${line}\n`);
      return;
    }
    // The launcher already initialized the child; never forward a second
    // initialize / initialized to it.
    if (msg.method === "initialize") {
      send({ jsonrpc: "2.0", id: msg.id, result: childInitResult });
    } else if (msg.method === "notifications/initialized") {
      /* swallow */
    } else {
      child.stdin.write(`${line}\n`);
    }
    return;
  }

  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    log(`unparseable client line: ${line.slice(0, 200)}`);
    return;
  }
  const { id, method } = msg;

  if (method === "initialize") {
    clientInitReq = msg;
    const pv = msg.params && msg.params.protocolVersion;
    if (configError || phase === "failed") {
      answerClientInit(staticInitializeResult(pv)); // nothing to wait for
      return;
    }
    if (!fakeInitTimer && !clientInitAnswered) {
      fakeInitTimer = setTimeout(() => {
        if (phase !== "ready") {
          answerClientInit(staticInitializeResult(pv));
          log("answered initialize from launcher (server still starting)");
        }
      }, FAKE_INIT_AFTER_MS);
    }
    return;
  }
  if (id === undefined) return; // client notification before ready: ignore
  if (method === "tools/list") {
    if (phase === "failed" || !MANIFEST_TOOLS.length)
      return send({ jsonrpc: "2.0", id, result: { tools: MANIFEST_TOOLS } });
    const timer = setTimeout(() => {
      const i = pendingToolsList.findIndex((p) => p.id === id);
      if (i >= 0) pendingToolsList.splice(i, 1);
      log("tools/list held too long; answering with manifest placeholders");
      send({ jsonrpc: "2.0", id, result: { tools: MANIFEST_TOOLS } });
    }, TOOLS_LIST_HOLD_MS);
    pendingToolsList.push({ line, id, timer });
    return;
  }
  if (method === "resources/list") return send({ jsonrpc: "2.0", id, result: { resources: [] } });
  if (method === "resources/templates/list")
    return send({ jsonrpc: "2.0", id, result: { resourceTemplates: [] } });
  if (method === "prompts/list") return send({ jsonrpc: "2.0", id, result: { prompts: [] } });
  if (method === "ping") return send({ jsonrpc: "2.0", id, result: {} });

  const message =
    phase === "failed"
      ? `LumiPyMCP failed to start. ${childErrTail.trim().slice(-600) || `See ${logPath}`}`
      : "LumiPyMCP is still installing Python and fastmcp (first start only). Retry shortly.";
  send({ jsonrpc: "2.0", id, error: { code: -32002, message } });
});

// --- background: run uv ------------------------------------------------------
function startChild(online = false) {
  retryTimer = null;
  childInitResult = null;
  phase = "starting";
  const args = online ? uvArgs : [uvArgs[0], "--offline", ...uvArgs.slice(1)];
  log(
    `launch (${online ? "online" : "offline"}): version=${VERSION} uv=${uv} server=${serverScript} ` +
      `fastmcp="${FASTMCP_REQUIREMENT}" python=${PYTHON_VERSION} logdir=${mcpLogDir} home=${HOME} path=${childEnv.PATH}`,
  );

  let gone = false; // "error" and "exit" can both fire for one child
  const current = spawn(uv, args, {
    env: childEnv,
    stdio: ["pipe", "pipe", "pipe"],
    windowsHide: true,
  });
  child = current;
  current.stdin.on("error", () => {}); // child died while we wrote: "exit" handles it

  current.stderr.on("data", (buf) => {
    const text = buf.toString();
    childErrTail = (childErrTail + text).slice(-4000);
    log(`uv: ${text.replace(/\n+$/, "")}`);
  });

  readline.createInterface({ input: current.stdout }).on("line", (line) => {
    if (!line.trim()) return;

    if (phase !== "ready") {
      let msg;
      try {
        msg = JSON.parse(line);
      } catch {
        return; // noise before the handshake
      }
      if (msg.id === CHILD_INIT_ID && (msg.result || msg.error)) {
        current.stdin.write(`${JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" })}\n`);
        childInitResult = msg.result || staticInitializeResult();
        phase = "ready";
        if (fakeInitTimer) {
          clearTimeout(fakeInitTimer);
          fakeInitTimer = null;
        }
        answerClientInit(childInitResult);
        flushPendingToChild();
        // The client may have received placeholders while the server started.
        send({ jsonrpc: "2.0", method: "notifications/tools/list_changed" });
        log("LumiPyMCP server ready");
      }
      return;
    }

    // ready: child -> client. Only protocol messages; a stray print() in the
    // server must not corrupt the stream.
    if (line.startsWith("{")) process.stdout.write(`${line}\n`);
    else log(`server stdout (dropped): ${line.slice(0, 200)}`);
  });

  current.on("error", (error) => {
    if (gone) return;
    gone = true;
    log(`spawn error: ${error.message}`);
    if (error.code === "ENOENT") {
      childErrTail = `uv was not found: looked in ${uvCandidates.join(", ")} and on PATH. ${UV_INSTALL_HINT}`;
      handleChildGone(1, "uv not found");
      return;
    }
    handleChildGone(1, error.message);
  });
  current.on("exit", (code, signal) => {
    if (gone) return;
    gone = true;
    log(`uv exited code=${code} signal=${signal}`);
    if (!online && phase !== "ready") {
      // Nothing cached yet (first start) or a new requirement: go online now.
      log("offline start failed (not cached yet); trying online");
      child = null;
      childErrTail = "";
      startChild(true);
      return;
    }
    handleChildGone(code ?? 1, `uv exited (code ${code}${signal ? `, ${signal}` : ""})`);
  });

  // Drive the child's handshake ourselves so it is ready to serve the moment
  // the client's first real request arrives.
  const initParams = (clientInitReq && clientInitReq.params) || {
    protocolVersion: PROTOCOL_FALLBACK,
    capabilities: {},
    clientInfo: { name: "lumipymcp-launcher", version: "1" },
  };
  current.stdin.write(
    `${JSON.stringify({ jsonrpc: "2.0", id: CHILD_INIT_ID, method: "initialize", params: initParams })}\n`,
  );
}

function handleChildGone(code, reason) {
  const wasReady = phase === "ready";
  child = null;

  if (wasReady) {
    log("server exited after it was ready; launcher exiting so Claude restarts it");
    process.exit(code && code !== 0 ? code : 0);
  }

  phase = "failed";
  answerPendingWithStubs();
  // Never exit here: the client gets the reason on its tool calls.
  answerClientInit(
    staticInitializeResult(clientInitReq && clientInitReq.params && clientInitReq.params.protocolVersion),
  );
  log(`start failed: ${reason}; retrying in ${RETRY_DELAY_MS} ms`);
  if (!retryTimer) retryTimer = setTimeout(startChild, RETRY_DELAY_MS);
}

if (configError) {
  log(`not starting LumiPyMCP: ${configError}`);
} else {
  startChild();
}
